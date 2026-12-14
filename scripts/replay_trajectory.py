from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import math
import os
from pathlib import Path
import pickle
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import URLError
from urllib.request import urlopen

import numpy as np

# ==================== 轨迹路径配置 ====================
EPISODE_PATH = Path('/home/dobot/datasets/dataset_test/collect_data/20261120153649')
# =====================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
from Run_Inference.start_pose import ARM_INDICES, GRIPPER_INDICES, reset_to_start, state14
from scripts.episode_guard import finalized_episode


@dataclass(frozen=True)
class Trajectory:
    path: Path
    targets: np.ndarray
    fps: float
    source: str
    fps_source: str


def positive_fps(value):
    value = float(value)
    if not math.isfinite(value) or not 1 <= value <= 60:
        raise ValueError('回放频率必须为 1 到 60 Hz')
    return value


def load_trajectory(path: Path, source='state', fps=None) -> Trajectory:
    """Load and validate every frame before connecting to any hardware."""
    path = Path(path).expanduser().resolve()
    observation = path / 'observation'
    if not observation.is_dir():
        raise ValueError(f'缺少 observation 目录：{observation}')
    files = list(observation.glob('*.pkl'))
    if not files:
        raise ValueError(f'轨迹中没有 observation/*.pkl：{path}')
    if any(not file.stem.isdecimal() for file in files):
        raise ValueError('observation 中的 pkl 文件必须按数字帧号命名')
    files.sort(key=lambda file: int(file.stem))
    if [int(file.stem) for file in files] != list(range(len(files))):
        raise ValueError('帧号必须从 0 连续递增；缺失帧不能直接按连续轨迹回放')
    key = {'state': 'joint_positions', 'control': 'control'}[source]
    targets = []
    with finalized_episode(path):
        for file in files:
            try:
                with file.open('rb') as handle:
                    record = pickle.load(handle)
                if not isinstance(record, dict) or key not in record:
                    raise ValueError(f'缺少 {key}')
                targets.append(state14(record[key]))
            except (OSError, ValueError, TypeError, KeyError, EOFError, pickle.UnpicklingError) as exc:
                raise ValueError(f'{file.name} 数据无效：{exc}') from exc
    fps_source = '命令行指定'
    if fps is None:
        meta = path / 'episode.json'
        metadata = json.loads(meta.read_text(encoding='utf-8')) if meta.is_file() else {}
        fps = metadata.get('fps', 25)
        fps_source = 'episode.json' if 'fps' in metadata else '项目默认（旧轨迹无 FPS 元信息）'
    return Trajectory(path, np.stack(targets), positive_fps(fps), key, fps_source)


def print_summary(trajectory):
    targets = trajectory.targets
    print(f'原始轨迹：{trajectory.path}')
    print(f'回放字段：{trajectory.source}；帧数：{len(targets)}')
    print(f'频率：{trajectory.fps:g} Hz，来源：{trajectory.fps_source}')
    print(f'名义回放时长：{len(targets) / trajectory.fps:.2f} 秒（不含首帧过渡和末帧到位等待）')
    for name, state in [('首帧', targets[0]), ('末帧', targets[-1])]:
        print(f'{name}左臂（度）：{np.round(np.rad2deg(state[:6]), 3)}')
        print(f'{name}右臂（度）：{np.round(np.rad2deg(state[7:13]), 3)}')
        print(f'{name}夹爪：{np.round(state[GRIPPER_INDICES], 4)}')


def report_replay(phase, total, completed=0, measured=None):
    if not os.environ.get('XTRAINER_UI_TASK'):
        return
    data = {'phase': phase, 'total_frames': total, 'completed_frames': completed}
    if measured is not None:
        data['joints_deg'] = np.rad2deg(measured[ARM_INDICES]).tolist()
    print('@xtrainer:' + json.dumps({'event': 'replay', 'data': data}), flush=True)


def play_trajectory(env, trajectory, measured, stop, *, start_speed_deg=20., clock=time.monotonic):
    """Shared RobotEnv interface; offline tests supply simulated feedback and time."""
    args = argparse.Namespace(reset_via_waypoint=False, reset_max_speed_deg=start_speed_deg,
                              fps=trajectory.fps)
    print('正在移动到该轨迹首帧，反馈确认到位后开始回放…', flush=True)
    report_replay('aligning', len(trajectory.targets), measured=measured)
    measured = reset_to_start(env, trajectory.targets[0], None, measured, stop, args)
    if measured is None or stop.is_set():
        return False
    print('首帧已到位，开始回放。', flush=True)
    overruns = 0
    started = clock()
    for index, target in enumerate(trajectory.targets):
        if stop.is_set():
            return False
        tick = clock()
        measured = state14(env.step(target.copy(), np.array([1, 1]))['joint_positions'])
        if index % max(1, round(trajectory.fps / 5)) == 0 or index + 1 == len(trajectory.targets):
            report_replay('playing', len(trajectory.targets), index + 1, measured)
        elapsed = clock() - tick
        overruns += elapsed > 1 / trajectory.fps
        if index == 0 or (index + 1) % max(1, round(trajectory.fps)) == 0 or index + 1 == len(trajectory.targets):
            error = np.abs(np.rad2deg(target[ARM_INDICES] - measured[ARM_INDICES])).max()
            print(f'回放 {index + 1}/{len(trajectory.targets)}，关节最大跟随误差 {error:.3f}°', flush=True)
        # No frame skipping or catch-up bursts if an RPC takes too long.
        stop.wait(max(0., 1 / trajectory.fps - elapsed))
    print(f'逐帧指令发送完成，用时 {clock() - started:.2f}s，超周期帧数 {overruns}；等待末帧到位…', flush=True)
    report_replay('waiting', len(trajectory.targets), len(trajectory.targets), measured)
    stable = 0
    while not stop.is_set():
        tick = clock()
        target = trajectory.targets[-1]
        measured = state14(env.step(target.copy(), np.array([1, 1]))['joint_positions'])
        error = np.abs(np.rad2deg(target[ARM_INDICES] - measured[ARM_INDICES])).max()
        stable = stable + 1 if error <= 1. else 0
        if stable >= 3:
            print('轨迹回放完成，双臂已到达末帧。', flush=True)
            report_replay('complete', len(trajectory.targets), len(trajectory.targets), measured)
            return True
        stop.wait(max(0., 1 / trajectory.fps - (clock() - tick)))
    return False


def assert_ui_idle(port=4173):
    try:
        with urlopen(f'http://127.0.0.1:{port}/api/status', timeout=2) as response:
            if response.headers.get('X-Xtrainer-Service') != '1':
                return
            status = json.load(response)
    except (URLError, TimeoutError, ConnectionError):
        return  # The operator UI need not be running.
    active = {'starting', 'running', 'paused', 'stopping'}
    own_task = os.environ.get('XTRAINER_UI_TASK')
    busy = [name for name, task in status['tasks'].items()
            if name in {'collection', 'inference', 'pose', 'preflight', 'scan', 'debug', 'calibration', 'reset', 'replay'}
            and task['state'] in active
            and not (own_task and task.get('directory') and Path(own_task).resolve() == Path(task['directory']).resolve())]
    if busy:
        raise RuntimeError('请先结束上位机正在使用机器人的任务：' + ', '.join(busy))


@contextmanager
def replay_lock(port):
    file = Path(tempfile.gettempdir()) / f'xtrainer-replay-{os.getuid()}-{port}.lock'
    with file.open('a+b') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('已有轨迹复现脚本正在运行') from exc
        yield


def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=.25):
            return True
    except OSError:
        return False


def request_stop():
    """Independent Dashboard sockets still work after a failed ZMQ RPC."""
    for ip in ('192.168.5.1', '192.168.5.2'):
        try:
            with socket.create_connection((ip, 29999), timeout=2) as channel:
                channel.settimeout(2)
                channel.sendall(b'ResetRobot()')
                reply = b''
                while b';' not in reply and len(reply) < 65536:
                    data = channel.recv(4096)
                    if not data:
                        break
                    reply += data
                if not reply.lstrip().startswith(b'0,'):
                    raise RuntimeError(reply.decode(errors='replace'))
        except Exception as exc:
            print(f'{ip} 停止请求未确认：{exc}', file=sys.stderr)


def run_hardware(args, trajectory):
    import zmq
    from dobot_control.env import RobotEnv
    from dobot_control.robots.robot_node import ZMQClientRobot

    stop = threading.Event()
    handlers = {}
    server = None
    client = None
    motion_started = False
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            handlers[sig] = signal.signal(sig, lambda *_: stop.set())
        parent = os.environ.get('XTRAINER_UI_PARENT')
        if parent:
            def watch_parent():
                while not stop.wait(.5):
                    if os.getppid() != int(parent):
                        stop.set()
                        return
            threading.Thread(target=watch_parent, daemon=True).start()
        assert_ui_idle(args.ui_port)
        if args.connect_existing:
            if not port_open(args.robot_port):
                raise RuntimeError(f'端口 {args.robot_port} 没有已启动的机器人服务')
            print('连接现有机器人服务（不会关闭该服务）。', flush=True)
        else:
            if port_open(args.robot_port):
                raise RuntimeError(f'机器人端口 {args.robot_port} 已占用；确认该服务没有其他控制客户端后可用 --connect-existing')
            launcher = PROJECT_ROOT / 'Run_Inference/launch_nodes_inference.py'
            server = subprocess.Popen([sys.executable, '-u', str(launcher), '--robot-port', str(args.robot_port)],
                                      cwd=PROJECT_ROOT, start_new_session=not bool(os.environ.get('XTRAINER_UI_TASK')))
            print(f'正在启动机器人服务 PID={server.pid}…', flush=True)
            deadline = time.monotonic() + 35
            while not port_open(args.robot_port):
                if stop.wait(.1):
                    return False
                if server.poll() is not None:
                    raise RuntimeError(f'机器人服务启动失败，退出码 {server.returncode}，请查看上方日志')
                if time.monotonic() >= deadline:
                    raise RuntimeError('机器人服务启动超时')
        if stop.is_set():
            return False
        assert_ui_idle(args.ui_port)
        client = ZMQClientRobot(port=args.robot_port, host='127.0.0.1')
        client._socket.setsockopt(zmq.RCVTIMEO, 5000)
        client._socket.setsockopt(zmq.SNDTIMEO, 5000)
        client._socket.setsockopt(zmq.LINGER, 0)
        if client.num_dofs() != 14:
            raise ValueError('机器人服务必须提供双臂 14 维控制接口')
        env = RobotEnv(client)
        measured = state14(env.get_obs()['joint_positions'])
        if stop.is_set():
            return False
        motion_started = True
        return play_trajectory(env, trajectory, measured, stop, start_speed_deg=args.start_speed_deg)
    finally:
        if motion_started or server is not None:
            request_stop()
        if client is not None:
            client.close()
            client._context.term()
        if server is not None:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('episode', type=Path, nargs='?', default=EPISODE_PATH,
                        help='单条原始轨迹目录，里面应有 observation/*.pkl；省略时使用顶部 EPISODE_PATH')
    parser.add_argument('--source', choices=['state', 'control'], default='state')
    parser.add_argument('--fps', type=float, help='覆盖回放频率；默认读取 episode.json，旧数据使用 25 Hz')
    parser.add_argument('--preview', '--dry-run', action='store_true', dest='preview', help='仅离线读取并校验数据，不连接硬件')
    parser.add_argument('--connect-existing', action='store_true', help='连接已启动且没有其他控制客户端的机器人服务')
    parser.add_argument('--robot-port', type=int, default=6001)
    parser.add_argument('--ui-port', type=int, default=4173, help='用于检查上位机是否存在活动控制任务')
    parser.add_argument('--start-speed-deg', type=float, default=20., help='移动到首帧时的关节速度上限，默认 20°/秒')
    args = parser.parse_args()
    if not math.isfinite(args.start_speed_deg) or args.start_speed_deg <= 0:
        parser.error('start-speed-deg 必须为有限正数')
    if not all(1 <= port <= 65535 for port in (args.robot_port, args.ui_port)):
        parser.error('端口必须在 1 到 65535 之间')
    return args


def main():
    args = parse_args()
    trajectory = load_trajectory(args.episode, args.source, args.fps)
    print_summary(trajectory)
    if args.preview:
        print('离线预览结束，未连接硬件或发送运动指令。')
        return 0
    with replay_lock(args.robot_port):
        completed = run_hardware(args, trajectory)
    if not completed:
        print('回放已停止，未继续执行剩余轨迹。')
    return 0 if completed else 130


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        print(f'轨迹复现失败：{exc}', file=sys.stderr)
        sys.exit(1)
