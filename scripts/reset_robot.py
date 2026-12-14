#!/usr/bin/env python3
"""独立使能双臂，经过采集程序的过渡点，恢复初始化位姿并将夹爪归零。

运行前先停止 launch_nodes、采集和推理控制进程，避免同时向机械臂发送命令。
仅需机械臂和夹爪，不启动相机、主手或 ZMQ 服务。

    python scripts/reset_robot.py
    python scripts/reset_robot.py --dry-run
    python scripts/reset_robot.py --clear-error --skip-grippers
"""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import re
import signal
import sys
import threading
import time

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--left-ip", default="192.168.5.1")
    parser.add_argument("--right-ip", default="192.168.5.2")
    parser.add_argument("--speed", type=int, default=100, help="全局速度百分比")
    parser.add_argument("--timeout", type=float, default=30.0, help="单臂每段运动的等待超时，单位秒")
    parser.add_argument("--clear-error", action="store_true", help="使能前调用 ClearError 清除可恢复报警")
    parser.add_argument("--skip-grippers", action="store_true", help="只恢复双臂，不连接或操作夹爪")
    parser.add_argument("--dry-run", action="store_true", help="仅打印流程和目标，不连接任何硬件")
    args = parser.parse_args()
    if not 1 <= args.speed <= 100:
        parser.error("speed 必须为 1~100")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout 必须为有限正数")
    if not args.left_ip.strip() or not args.right_ip.strip() or args.left_ip == args.right_ip:
        parser.error("左右臂 IP 必须非空且不同")
    return args


def checked_reply(reply: str, operation: str) -> str:
    """SDK 可能将收包超时转换为空响应，不能把它视为指令成功。"""
    if not isinstance(reply, str) or not re.match(r"^\s*0\s*,\s*\{", reply):
        raise RuntimeError(f"{operation} 失败，控制器返回：{reply!r}")
    return reply


def robot_mode(dashboard, name: str) -> int:
    reply = checked_reply(dashboard.RobotMode(), f"{name} RobotMode")
    payload = re.search(r"\{\s*(\d+)\s*\}", reply)
    if payload is None:
        raise RuntimeError(f"{name} RobotMode 返回格式错误：{reply!r}")
    return int(payload.group(1))


def wait_robot_mode(dashboard, name: str, expected: set[int], timeout: float) -> int:
    deadline = time.monotonic() + timeout
    while True:
        mode = robot_mode(dashboard, name)
        if mode in expected:
            return mode
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{name} 状态切换超时：RobotMode={mode}，期望 {sorted(expected)}")
        time.sleep(0.05)


def prepare_robot(dashboard, name: str, args: argparse.Namespace) -> None:
    # Dobot V3：4=未使能，5=已使能空闲，6=拖拽，9=报警。
    # 状态定义：https://github.com/Dobot-Arm/TCP-IP-Python-V3/blob/main/ui.py
    if args.clear_error:
        checked_reply(dashboard.ClearError(), f"{name} ClearError")
        mode = wait_robot_mode(dashboard, name, {4, 5, 6}, args.timeout)
    else:
        mode = robot_mode(dashboard, name)
    if mode == 6:
        checked_reply(dashboard.StopDrag(), f"{name} StopDrag")
        mode = wait_robot_mode(dashboard, name, {4, 5}, args.timeout)
    if mode == 4:
        checked_reply(dashboard.EnableRobot(), f"{name} EnableRobot")
        mode = wait_robot_mode(dashboard, name, {5}, args.timeout)
    if mode != 5:
        hint = "；排除报警原因后可加 --clear-error 重试" if mode == 9 else ""
        raise RuntimeError(f"{name} 当前不可复位：RobotMode={mode}{hint}")
    checked_reply(dashboard.SpeedFactor(args.speed), f"{name} SpeedFactor")
    checked_reply(dashboard.AccJ(20), f"{name} AccJ")
    checked_reply(dashboard.SpeedJ(20), f"{name} SpeedJ")
    print(f"{name} 已使能且空闲，可以复位。")


def verify_angles(reply: str, target: tuple, name: str) -> list[float]:
    checked_reply(reply, f"{name} GetAngle")
    payload = re.search(r"\{([^{}]*)\}", reply)
    try:
        angles = [float(value) for value in payload.group(1).split(",")] if payload else []
    except ValueError as exc:
        raise RuntimeError(f"{name} 关节反馈格式错误：{reply!r}") from exc
    if len(angles) != 6 or not all(math.isfinite(value) for value in angles):
        raise RuntimeError(f"{name} 关节反馈不是有限的 6 维角度：{reply!r}")
    error = max(abs(actual - goal) for actual, goal in zip(angles, target))
    if error > 0.5:
        raise RuntimeError(f"{name} 未到达目标，最大关节误差 {error:.2f}°")
    return angles


def report_reset(phase, stage=0, joints=None):
    if os.environ.get('XTRAINER_UI_TASK'):
        data = {'phase': phase, 'stage': stage, 'total_stages': 2}
        if joints is not None:
            data['joints_deg'] = joints
        print('@xtrainer:' + json.dumps({'event': 'reset', 'data': data}), flush=True)


def main(args: argparse.Namespace) -> None:
    from scripts.manipulate_utils import ROBOT_INIT_WAYPOINTS_DEG, load_ini_data_gripper

    for index, waypoint in enumerate(ROBOT_INIT_WAYPOINTS_DEG, 1):
        print(f"位姿 {index}（度）：左臂 {waypoint[:6]}，右臂 {waypoint[7:13]}")
    print(f"速度：{args.speed}%；夹爪：{'保持原状' if args.skip_grippers else '归零'}")
    if args.dry_run:
        print("dry-run：未连接硬件。")
        return
    report_reset('preparing')

    from dobot_control.robots.dobot_api import DobotApiDashboard, DobotApiMove

    with ExitStack() as stack:
        arms = []
        for name, ip, offset in (("左臂", args.left_ip, 0), ("右臂", args.right_ip, 7)):
            dashboard = DobotApiDashboard(ip, 29999)
            stack.callback(dashboard.close)
            move = DobotApiMove(ip, 30003)
            stack.callback(move.close)
            # Sync 等待运动完成；SDK 默认的 50ms 运动端口超时不适用于它。
            move.socket_dobot.settimeout(args.timeout)
            arms.append((name, dashboard, move, offset))

        grippers = []
        if not args.skip_grippers:
            from dobot_control.gripper.dobot_gripper import DobotGripper

            _, configs = load_ini_data_gripper()
            for key, offset in (("GRIPPER_LEFT", 6), ("GRIPPER_RIGHT", 13)):
                config = configs[key]
                gripper = DobotGripper(port=config.port, servo_pos=config.pos, id_name=config.id_name)
                stack.callback(gripper.disconnect)
                grippers.append((key, gripper, offset))

        motion_started = False
        try:
            for name, dashboard, _, _ in arms:
                prepare_robot(dashboard, name, args)

            for index, waypoint in enumerate(ROBOT_INIT_WAYPOINTS_DEG, 1):
                print(f"正在恢复位姿 {index}...")
                report_reset('moving', index)
                motion_started = True
                for name, _, move, offset in arms:
                    checked_reply(move.JointMovJ(*waypoint[offset:offset + 6]), f"{name} JointMovJ")
                # 两臂都完成并核对实际角度后，才进入下一段。
                joints = []
                for name, dashboard, move, offset in arms:
                    checked_reply(move.Sync(), f"{name} Sync")
                    joints.extend(verify_angles(dashboard.GetAngle(), waypoint[offset:offset + 6], name))
                report_reset('reached', index, joints)

            for name, gripper, offset in grippers:
                target = int(ROBOT_INIT_WAYPOINTS_DEG[-1][offset] * 255)
                result, error = gripper.move(target, 100, 1)
                if result != 0 or error != 0:
                    raise RuntimeError(f"{name} 归零指令失败：result={result}, error={error}")
        except BaseException:
            if motion_started:
                for name, dashboard, _, _ in arms:
                    try:
                        checked_reply(dashboard.ResetRobot(), f"{name} ResetRobot")
                    except Exception as exc:
                        print(f"停止 {name} 失败：{exc}", file=sys.stderr)
            raise

    print("双臂已恢复初始化位姿，保持使能。")
    report_reset('complete', 2)


if __name__ == "__main__":
    def interrupted(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    parent = os.environ.get('XTRAINER_UI_PARENT')
    if parent:
        def watch_parent():
            while True:
                time.sleep(.5)
                if os.getppid() != int(parent):
                    os.kill(os.getpid(), signal.SIGINT)
                    return
        threading.Thread(target=watch_parent, daemon=True).start()
    try:
        main(parse_args())
    except KeyboardInterrupt:
        print("已中断初始化。", file=sys.stderr)
        sys.exit(130)
    except (OSError, RuntimeError, ValueError, KeyError, AssertionError) as exc:
        print(f"初始化失败：{exc}", file=sys.stderr)
        sys.exit(1)
