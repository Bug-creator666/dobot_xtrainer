from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import pickle
import re
import shutil
import signal
import sys
import threading
import time

import numpy as np

ARM_INDICES = np.array([0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12])
GRIPPER_INDICES = [6, 13]
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CENTER = PROJECT_ROOT / "Run_Inference/act_start_pose.json"


def state14(values) -> np.ndarray:
    state = np.asarray(values, dtype=np.float32)
    if state.shape != (14,) or not np.isfinite(state).all():
        raise ValueError("起始位姿必须为有限的 14 维状态")
    if np.any((state[GRIPPER_INDICES] < 0) | (state[GRIPPER_INDICES] > 1)):
        raise ValueError("起始夹爪目标必须位于 [0, 1]")
    return state.copy()


def normalizer_file(checkpoint: Path) -> Path:
    checkpoint = checkpoint.resolve()
    config = json.loads((checkpoint / "policy_preprocessor.json").read_text(encoding="utf-8"))
    for step in config["steps"]:
        if step.get("registry_name") == "normalizer_processor" and step.get("state_file"):
            path = (checkpoint / step["state_file"]).resolve()
            if path.is_relative_to(checkpoint) and path.is_file():
                return path
    raise ValueError(f"未找到 checkpoint 的归一化统计文件：{checkpoint}")


def load_start_pose(path: Path, checkpoint: Path) -> tuple[np.ndarray, dict]:
    record = json.loads(path.read_text(encoding="utf-8"))
    goal = state14(record["state"])
    expected = record.get("normalizer_sha256")
    if expected and hashlib.sha256(normalizer_file(checkpoint).read_bytes()).hexdigest() != expected:
        raise ValueError("起始位姿与当前权重的训练统计不匹配，请重新生成 act_start_pose.json")
    if not expected and (record.get("data_parquet") or (path.name == "state_center.json" and path.parent.name == "doc")):
        validate_dataset_pose(path, record, checkpoint)
    return goal, record


def validate_dataset_pose(path: Path, record: dict, checkpoint: Path) -> None:
    """Converted pose files must match the model's state statistics before any motion."""
    from safetensors.numpy import load_file

    dataset = path.resolve().parent.parent
    if not (dataset / "meta/stats.json").is_file() and record.get("data_parquet"):
        dataset = Path(record["data_parquet"]).resolve().parents[2]
    try:
        source = json.loads((dataset / "meta/stats.json").read_text(encoding="utf-8"))["observation.state"]
        trained = load_file(normalizer_file(checkpoint))
        for field in ("mean", "std"):
            actual = np.asarray(source[field], dtype=np.float64)
            expected = np.asarray(trained[f"observation.state.{field}"], dtype=np.float64)
            if actual.shape != (14,) or expected.shape != (14,) or not np.isfinite(actual).all() or not np.isfinite(expected).all():
                raise ValueError(f"{field} 必须为有限的 14 维统计")
            if float(np.abs(actual - expected).max()) > 1e-5:
                raise ValueError(f"状态 {field} 不一致")
        count = float(np.asarray(source["count"]).reshape(-1)[0])
        trained_count = float(np.asarray(trained["observation.state.count"]).reshape(-1)[0])
        if not np.isfinite(count) or not np.isfinite(trained_count) or count <= 0 or count != trained_count:
            raise ValueError(f"帧数不一致：{count}/{trained_count}")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"数据集起始位姿与当前权重不匹配或无法校验，请选择训练该权重的数据集文件：{exc}") from exc


def build_start_pose(collect_data: Path, checkpoint: Path, output: Path) -> dict:
    """选取三视角首帧的视觉 medoid；目标始终为某条真实演示的首帧。"""
    from PIL import Image
    from safetensors.numpy import load_file

    collect_data, checkpoint = collect_data.resolve(), checkpoint.resolve()
    if not collect_data.is_dir():
        raise ValueError(f"原始 collect_data 目录不存在：{collect_data}")
    episodes = sorted(p for p in collect_data.iterdir() if p.is_dir())
    if not episodes:
        raise ValueError("原始目录中没有演示轨迹")
    views = ("topImg", "leftImg", "rightImg")
    vectors, first_states, states = [], [], []
    for episode in episodes:
        files = sorted((episode / "observation").glob("*.pkl"), key=lambda p: int(p.stem))
        if not files or files[0].stem != "0":
            raise ValueError(f"轨迹缺少 observation/0.pkl：{episode}")
        for index, path in enumerate(files):
            with path.open("rb") as handle:
                payload = pickle.load(handle)
            state = state14(payload["joint_positions"])
            states.append(state)
            if index == 0:
                first_states.append(state)
        chunks = []
        for view in views:
            with Image.open(episode / view / "0.jpg") as image:
                chunks.append(np.asarray(image.convert("RGB").resize((96, 72), Image.Resampling.BILINEAR),
                                         dtype=np.float64).reshape(-1) / 255)
        vectors.append(np.concatenate(chunks))

    # 防止把其他任务/少量试转数据的起始位姿绑定到当前权重。
    stats_path = normalizer_file(checkpoint)
    stats = load_file(stats_path)
    values = np.asarray(states, dtype=np.float64)
    mean_error = float(np.abs(values.mean(0) - stats["observation.state.mean"]).max())
    std_error = float(np.abs(values.std(0) - stats["observation.state.std"]).max())
    expected_count = int(np.asarray(stats["observation.state.count"]).reshape(-1)[0])
    if len(values) != expected_count or mean_error > 1e-5 or std_error > 1e-5:
        raise ValueError(f"原始数据与权重统计不一致：帧数 {len(values)}/{expected_count}，"
                         f"均值最大差 {mean_error:.6g}，标准差最大差 {std_error:.6g}")

    matrix = np.stack(vectors)
    scores = [float(np.linalg.norm(matrix - vector, axis=1).sum()) for vector in matrix]
    chosen = int(np.argmin(scores))
    record = {
        "method": "euclidean_medoid_first_rgb_three_views",
        "description": "选取三路首帧画面最具代表性的真实演示首帧，不是轨迹中的抓取点。",
        "collect_data": str(collect_data), "checkpoint": str(checkpoint),
        "episode": episodes[chosen].name, "episode_index": chosen, "frame_index": 0,
        "num_episodes": len(episodes), "total_frames": len(values),
        "normalizer_sha256": hashlib.sha256(stats_path.read_bytes()).hexdigest(),
        "training_stats_check": {"max_mean_error": mean_error, "max_std_error": std_error},
        "state": first_states[chosen].tolist(), "visual_distance_sum": scores[chosen],
        "reference_images": {},
    }
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    preview = output.parent / (output.stem + "_images")
    preview.mkdir(exist_ok=True)
    for name, view in zip(("top", "left", "right"), views):
        target = preview / f"{name}.jpg"
        shutil.copy2(episodes[chosen] / view / "0.jpg", target)
        record["reference_images"][name] = str(target)
    output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record


def reset_to_start(env, goal, model_state_input, measured, stop, args):
    """回到演示起点；仅显式启用时经过初始化过渡点，到位后才允许开始推理。

    只校验 12 个机械臂关节反馈；当前驱动的夹爪反馈是占位值，不能用于到位判断。
    """
    goal = state14(goal)
    measured = state14(measured)
    waypoints = []
    if args.reset_via_waypoint:
        from scripts.manipulate_utils import ROBOT_INIT_WAYPOINTS_DEG

        waypoint = np.deg2rad(np.asarray(ROBOT_INIT_WAYPOINTS_DEG[0], dtype=np.float32))
        waypoint[GRIPPER_INDICES] = goal[GRIPPER_INDICES]
        waypoints.append(waypoint)
    waypoints.append(goal)
    # 内部到位精度；要求连续三次反馈满足，不依赖固定等待时长。
    tolerance = np.deg2rad(1.0)
    max_speed = np.deg2rad(args.reset_max_speed_deg)
    for stage, target in enumerate(waypoints, 1):
        start = measured.copy()
        delta = float(np.abs(target[ARM_INDICES] - start[ARM_INDICES]).max())
        # 只按角度差和速度上限规划平滑过渡，不设置固定最短时长。
        # smoothstep 的最大导数为 1.5；完成过渡后仍须通过关节反馈确认到位。
        duration = 1.5 * delta / max_speed
        count = max(1, int(np.ceil(duration * args.fps)))
        print(f"Reset stage={stage}/{len(waypoints)} duration={duration:.2f}s "
              f"target_deg={np.round(np.rad2deg(target[ARM_INDICES]), 2)} "
              f"grippers={np.round(goal[GRIPPER_INDICES], 4)}")
        for index in range(1, count + 1):
            if stop.is_set():
                return None
            tick = time.monotonic()
            fraction = index / count
            weight = fraction * fraction * (3 - 2 * fraction)
            command = start + (target - start) * weight
            command[GRIPPER_INDICES] = goal[GRIPPER_INDICES]
            observation = env.step(command, np.array([1, 1]))
            if model_state_input is not None:
                model_state_input.command_sent(command)
            measured = state14(observation["joint_positions"])
            stop.wait(max(0, 1 / args.fps - (time.monotonic() - tick)))
        stable = 0
        while stable < 3:
            if stop.is_set():
                return None
            tick = time.monotonic()
            observation = env.step(target, np.array([1, 1]))
            if model_state_input is not None:
                model_state_input.command_sent(target)
            measured = state14(observation["joint_positions"])
            error = float(np.abs(target[ARM_INDICES] - measured[ARM_INDICES]).max())
            stable = stable + 1 if error <= tolerance else 0
            stop.wait(max(0, 1 / args.fps - (time.monotonic() - tick)))
        print(f"Reset stage={stage} reached, max_error_deg={np.rad2deg(error):.3f}")
    return measured


def run_reset_only(args, goal) -> None:
    """通过已有 ZMQ 服务只复位；不启动服务、相机或加载模型权重。"""
    import zmq
    from dobot_control.env import RobotEnv
    from dobot_control.robots.robot_node import ZMQClientRobot

    stop = threading.Event()
    handlers = {}
    client = None
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            handlers[sig] = signal.signal(sig, lambda *_: stop.set())
        client = ZMQClientRobot(port=args.robot_port, host=args.hostname)
        client._socket.setsockopt(zmq.RCVTIMEO, 5000)
        client._socket.setsockopt(zmq.SNDTIMEO, 5000)
        client._socket.setsockopt(zmq.LINGER, 0)
        env = RobotEnv(client)
        measured = state14(env.get_obs()["joint_positions"])
        print(f"Reset-only current_deg={np.round(np.rad2deg(measured[ARM_INDICES]), 3)}")
        print(f"Reset-only target_deg={np.round(np.rad2deg(goal[ARM_INDICES]), 3)}")
        if args.dry_run:
            print("Reset-only dry-run: 未发送运动指令。")
            return
        result = reset_to_start(env, goal, None, measured, stop, args)
        if result is None:
            print("复位已中断，未执行模型推理。")
        else:
            print("只复位已完成，程序退出；未执行模型推理。")
    finally:
        if client is not None:
            client.close()
            client._context.term()
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def preview_start_pose(path: Path, checkpoint: Path, left_ip: str, right_ip: str) -> None:
    """只发送 GetAngle 查询，不使能、复位、操作夹爪或执行模型推理。"""
    goal, record = load_start_pose(path, checkpoint)
    sys.path.insert(0, str(PROJECT_ROOT))
    from dobot_control.robots.dobot_api import DobotApiDashboard

    print(f"只读预览，代表轨迹：{record.get('episode', 'explicit')}，目标夹爪：{goal[GRIPPER_INDICES]}")
    with ExitStack() as stack:
        for name, ip, offset in (("左臂", left_ip, 0), ("右臂", right_ip, 7)):
            dashboard = DobotApiDashboard(ip, 29999)
            stack.callback(dashboard.close)
            reply = dashboard.GetAngle()
            if not isinstance(reply, str) or not re.match(r"^\s*0\s*,\s*\{", reply):
                raise RuntimeError(f"{name} GetAngle 查询失败：{reply!r}")
            payload = re.search(r"\{([^{}]*)\}", reply)
            angles = np.asarray([float(value) for value in payload.group(1).split(",")]
                                if payload else [], dtype=np.float64)
            if angles.shape != (6,) or not np.isfinite(angles).all():
                raise RuntimeError(f"{name} 返回了无效关节角度：{reply!r}")
            target = np.rad2deg(goal[offset:offset + 6])
            print(f"{name} 当前角度（度）：{np.round(angles, 3)}")
            print(f"{name} 目标角度（度）：{np.round(target, 3)}")
            print(f"{name} 角度差值（度）：{np.round(target - angles, 3)}")
    print("预览结束，未发送运动指令；此输出不代表当前姿态到目标的路径已验证。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect-data", type=Path, default=Path("/home/dobot/datasets/dataset_test/collect_data"))
    parser.add_argument("--checkpoint", type=Path, default=Path("/home/dobot/dobot_xtrainer/outpus/last/pretrained_model"))
    parser.add_argument("--output", type=Path, default=DEFAULT_CENTER)
    parser.add_argument("--preview", action="store_true", help="只查询双臂角度并与现有复位目标对比，不执行动作")
    parser.add_argument("--left-ip", default="192.168.5.1")
    parser.add_argument("--right-ip", default="192.168.5.2")
    args = parser.parse_args()
    if args.preview:
        preview_start_pose(args.output, args.checkpoint, args.left_ip, args.right_ip)
    else:
        record = build_start_pose(args.collect_data, args.checkpoint, args.output)
        print(f"已生成 {args.output}\n代表轨迹：{record['episode']}，首帧 0；"
              f"训练统计已匹配：{record['num_episodes']} 条轨迹，{record['total_frames']} 帧。")
