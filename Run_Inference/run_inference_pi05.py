from __future__ import annotations

import argparse
from collections import deque
import configparser
from importlib.util import find_spec
import json
import math
from multiprocessing.connection import Connection
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from urllib.error import URLError
from urllib.request import urlopen

import numpy as np

PROJECT_ROOT = Path('/home/dobot/robot_ws/dobot_xtrainer')
LEROBOT_SOURCE = PROJECT_ROOT / 'ModelTrain/lerobot-main/src'
sys.path[:0] = [str(PROJECT_ROOT), str(LEROBOT_SOURCE)]
from Run_Inference.run_inference_act import (
    ActionChunk, CameraReader, InferenceStopped, ModelStateInput,
    ObservationSnapshot, run_control_loop,
)
from Run_Inference.start_pose import ARM_INDICES, GRIPPER_INDICES, load_start_pose, reset_to_start, state14

# ==================== 推理配置区：直接修改这里即可 ====================
INFERENCE_CONFIG = {
    # 必须使用本项目微调后的 14 维权重，不能直接使用 ckpt/pi05_base。
    'checkpoint': '/home/dobot/robot_ws/dobot_xtrainer/outputs/train/pi05_xtrainer_test/checkpoints/last/pretrained_model',
    'model_python': '/home/dobot/miniconda3/envs/lerobot/bin/python',
    'task': '',                 # 填训练时的任务提示词；空值只会自动选唯一任务，多任务须明确指定。
    'dataset_root': None,      # 优先读取权重 train_config.json；迁移目录后可在这里填写绝对路径。
    'device': 'cuda',
    'dtype': None,             # 默认 CUDA=bfloat16、CPU=float32，可明确指定。
    'tokenizer_path': None,    # 分词器迁移后可指定本地目录，不修改 checkpoint 文件。
    'fps': 25.,
    'steps': 0,                # 0 持续推理；正整数限制总执行步数，不表示任务完成。
    'show_img': False,         # 默认适合无桌面终端，避免 Qt/xcb 错误。
    'dry_run': False,
    'hostname': '127.0.0.1',
    'robot_port': 6001,
    'camera_config': '/home/dobot/robot_ws/dobot_xtrainer/dobot_config/dobot_settings.ini',
    'flip_top': True, 'flip_left': False, 'flip_right': True,
    'camera_timeout': 2.,
    'reset_to_start': True,
    'state_center': None,      # 自动读取训练数据集的 doc/state_center.json，也可指定绝对路径。
    'reset_only': False,
    'reset_via_waypoint': False,
    'reset_max_speed_deg': 20.,
    'fix_constant_state': True,
    'use_commanded_grippers': True,
    'initial_grippers': None,
    'action_horizon': None,    # 默认遵从权重 n_action_steps；可取 1..chunk_size。
    'num_inference_steps': None,
    'async_inference': False,  # 先使用顺序动作块；可启用本项目普通异步预取（不是 guided RTC）。
    'prefetch_steps': 12,
    'blend_steps': 8,
    'prediction_timeout': 30.,
    'model_load_timeout': 300.,
    'preview_fps': 10.,
    'log_every': 25,
    'diagnostic_dir': None,
    'action_mode': 'absolute',
    'policy_name': 'pi05',
    'window_title': 'PI0.5: left | top | right (q to stop)',
}
# ==================== 配置区结束 ====================
CAMERAS = {'observation.images.top': 'top', 'observation.images.left_wrist': 'left',
           'observation.images.right_wrist': 'right'}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ('checkpoint', 'model_python', 'dataset_root', 'state_center', 'camera_config', 'tokenizer_path', 'diagnostic_dir'):
        parser.add_argument('--' + name.replace('_', '-'), type=Path)
    parser.add_argument('--task')
    parser.add_argument('--device', choices=['cuda', 'cpu'])
    parser.add_argument('--dtype', choices=['bfloat16', 'float32'])
    parser.add_argument('--hostname')
    for name in ('steps', 'robot_port', 'action_horizon', 'num_inference_steps', 'prefetch_steps', 'blend_steps', 'log_every'):
        parser.add_argument('--' + name.replace('_', '-'), type=int)
    for name in ('fps', 'camera_timeout', 'reset_max_speed_deg', 'prediction_timeout', 'model_load_timeout', 'preview_fps'):
        parser.add_argument('--' + name.replace('_', '-'), type=float)
    for name in ('show_img', 'dry_run', 'reset_to_start', 'reset_only', 'reset_via_waypoint', 'fix_constant_state',
                 'use_commanded_grippers', 'async_inference', 'flip_top', 'flip_left', 'flip_right'):
        parser.add_argument('--' + name.replace('_', '-'), action=argparse.BooleanOptionalAction)
    parser.add_argument('--initial-grippers', nargs=2, type=float)
    parser.add_argument('--check-only', action='store_true', help='只校验本地 checkpoint、任务和起始位姿，不加载模型或连接硬件')
    parser.add_argument('--_worker-fd', type=int, help=argparse.SUPPRESS)
    parser.set_defaults(**INFERENCE_CONFIG)
    args = parser.parse_args(argv)
    if args._worker_fd is not None:
        return args
    for name in ('checkpoint', 'model_python', 'dataset_root', 'state_center', 'camera_config', 'tokenizer_path', 'diagnostic_dir'):
        value = getattr(args, name)
        if value is not None:
            setattr(args, name, Path(value).expanduser().resolve())
    for name in ('fps', 'camera_timeout', 'reset_max_speed_deg', 'prediction_timeout', 'model_load_timeout', 'preview_fps'):
        if not math.isfinite(getattr(args, name)) or getattr(args, name) <= 0:
            parser.error(name + ' 必须为有限正数')
    if args.fps > 60 or args.steps < 0 or not 1 <= args.robot_port <= 65535:
        parser.error('要求 fps<=60、steps>=0，端口范围为 1..65535')
    if args.log_every <= 0 or args.prefetch_steps < 0 or not 0 <= args.blend_steps <= args.prefetch_steps:
        parser.error('log-every 必须为正，且 0<=blend-steps<=prefetch-steps')
    if args.action_horizon is not None and args.action_horizon <= 0:
        parser.error('action-horizon 必须为正')
    if args.num_inference_steps is not None and args.num_inference_steps <= 0:
        parser.error('num-inference-steps 必须为正')
    if args.reset_only and not args.reset_to_start:
        parser.error('reset-only 需要 reset-to-start')
    if args.dtype is None:
        args.dtype = 'bfloat16' if args.device == 'cuda' else 'float32'
    if args.initial_grippers is not None:
        if not all(math.isfinite(x) and 0 <= x <= 1 for x in args.initial_grippers):
            parser.error('initial-grippers 必须为 [0,1] 内的两个值')
    return args


def read_json(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError(f'JSON 必须为对象：{path}')
    return value


def processor_stats(checkpoint, pipeline, registry):
    from safetensors.numpy import load_file
    matches = [step for step in pipeline['steps'] if step.get('registry_name') == registry]
    if len(matches) != 1 or not matches[0].get('state_file'):
        raise ValueError(f'缺少训练保存的 {registry} 统计，不能使用未微调的基座')
    path = (checkpoint / matches[0]['state_file']).resolve()
    if not path.is_relative_to(checkpoint) or not path.is_file():
        raise ValueError(f'处理器状态文件不存在或越出权重目录：{path}')
    return load_file(path)


def validate_checkpoint(args):
    checkpoint = args.checkpoint
    for name in ('config.json', 'model.safetensors', 'policy_preprocessor.json', 'policy_postprocessor.json'):
        path = checkpoint / name
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f'请指定完整的微调权重目录，缺少文件：{path}')
    if (checkpoint / 'adapter_config.json').is_file():
        raise ValueError('当前入口需要合并后的完整权重，不接收单独 adapter')
    config = read_json(checkpoint / 'config.json')
    if config.get('type') != 'pi05':
        raise ValueError('checkpoint 的 type 必须为 pi05')
    inputs, outputs = config.get('input_features') or {}, config.get('output_features') or {}
    if outputs.get('action', {}).get('shape') != [14]:
        raise ValueError('必须使用 Xtrainer 微调后的 14 维 action 权重；pi05_base 的 32 维输出不能直接控制机器人')
    if inputs.get('observation.state', {}).get('shape') not in ([14], [config.get('max_state_dim', 32)]):
        raise ValueError('checkpoint observation.state 维度不兼容')
    if set(inputs) != {'observation.state', *CAMERAS}:
        raise ValueError(f'权重输入必须为本项目三路相机与状态：{list(CAMERAS)}')
    for key in CAMERAS:
        shape = inputs[key].get('shape', [])
        if len(shape) != 3 or shape[0] != 3 or any(not isinstance(x, int) or x <= 0 for x in shape):
            raise ValueError(f'无效相机特征：{key}={shape}')
    if config.get('use_visual_memory') or config.get('use_proprioceptive_memory'):
        raise ValueError('当前入口面向本项目单帧 π0.5 训练，不启用 MEM 历史观测模式')
    if (config.get('rtc_config') or {}).get('enabled'):
        raise ValueError('此入口使用普通动作块，不接收已启用 guided/trained RTC 的配置')
    if config.get('use_relative_actions', False):
        raise ValueError('请使用 train_pi0.5.py 训练的绝对动作 checkpoint')
    chunk_size = config.get('chunk_size', 50)
    horizon = args.action_horizon if args.action_horizon is not None else config.get('n_action_steps', chunk_size)
    if type(chunk_size) is not int or type(horizon) is not int or not 0 < horizon <= chunk_size:
        raise ValueError('要求 1<=action_horizon<=checkpoint chunk_size')
    pre = read_json(checkpoint / 'policy_preprocessor.json')
    post = read_json(checkpoint / 'policy_postprocessor.json')
    for pipeline in (pre, post):
        if not isinstance(pipeline.get('steps'), list):
            raise ValueError('无效的 policy processor 配置')
        for step in pipeline['steps']:
            if step.get('registry_name') in {'relative_actions_processor', 'absolute_actions_processor'} and step.get('config', {}).get('enabled'):
                raise ValueError('当前入口不接受额外的相对动作转换，请与绝对动作训练入口保持一致')
    registries = {step.get('registry_name') for step in pre['steps']}
    if not {'tokenizer_processor', 'pi05_prepare_state_tokenizer_processor_step'} <= registries:
        raise ValueError('checkpoint 缺少 π0.5 状态/任务分词处理器')
    for pipeline, registry, feature in ((pre, 'normalizer_processor', 'STATE'), (post, 'unnormalizer_processor', 'ACTION')):
        normalizer = next((step for step in pipeline['steps'] if step.get('registry_name') == registry), {})
        if normalizer.get('config', {}).get('norm_map', {}).get(feature) != 'QUANTILES':
            raise ValueError(f'{feature} 必须使用本项目 π0.5 训练保存的 QUANTILES 处理器')
    stats = processor_stats(checkpoint, pre, 'normalizer_processor')
    action_stats = processor_stats(checkpoint, post, 'unnormalizer_processor')
    for values, key in ((stats, 'observation.state'), (action_stats, 'action')):
        for field in ('q01', 'q99', 'mean', 'std'):
            vector = np.asarray(values.get(key + '.' + field), dtype=np.float32)
            if vector.shape != (14,) or not np.isfinite(vector).all():
                raise ValueError(f'缺少有效的 14 维 {key}.{field} 训练统计')
        if np.any(values[key + '.q01'] > values[key + '.q99']) or np.any(values[key + '.std'] < 0):
            raise ValueError(f'{key} 统计范围无效')
    if args.tokenizer_path is not None and not args.tokenizer_path.is_dir():
        raise ValueError(f'tokenizer-path 不存在：{args.tokenizer_path}')
    return SimpleNamespace(config=config, pre=pre, post=post, stats=stats, horizon=horizon, chunk_size=chunk_size)


def resolve_dataset(args):
    if args.dataset_root is not None:
        return args.dataset_root
    train = args.checkpoint / 'train_config.json'
    if train.is_file():
        root = read_json(train).get('dataset', {}).get('root')
        if root and Path(root).expanduser().is_dir():
            return Path(root).expanduser().resolve()
    return Path('/home/dobot/robot_ws/datasets/xtrainer_lerobot_test')


def resolve_task(args, dataset):
    if isinstance(args.task, str) and args.task.strip():
        return args.task.strip()
    tasks_file = dataset / 'meta/tasks.parquet'
    if not tasks_file.is_file():
        raise ValueError('无法读取训练任务，请在配置区填写 task 或传入 --task')
    import pandas as pd
    labels = list(pd.read_parquet(tasks_file).index)
    if len(labels) != 1 or not isinstance(labels[0], str) or not labels[0].strip():
        raise ValueError(f'多任务数据必须明确指定 --task（使用训练时提示词），可选任务：{labels}')
    return labels[0].strip()


def resolve_goal(args, dataset, spec):
    if not args.reset_to_start:
        return None
    if args.state_center is None:
        args.state_center = dataset / 'doc/state_center.json'
    goal, _ = load_start_pose(args.state_center, args.checkpoint)
    # PI0.5 also depends on quantiles; mean/std alone do not verify those scales.
    pose_dataset = args.state_center.parent.parent
    if args.state_center.name == 'state_center.json' and args.state_center.parent.name == 'doc':
        stats = read_json(pose_dataset / 'meta/stats.json')['observation.state']
        for field in ('q01', 'q99'):
            actual = np.asarray(stats[field], dtype=np.float32)
            expected = np.asarray(spec.stats['observation.state.' + field], dtype=np.float32)
            if actual.shape != (14,) or not np.isfinite(actual).all() or not np.allclose(actual, expected, rtol=0, atol=1e-5):
                raise ValueError(f'起始位姿所属数据集与权重的状态 {field} 不匹配')
    return goal


def make_batch(state, frames, task):
    """Raw RGB → CHW float32 [0,1]; saved processor/model own all further transforms."""
    import torch
    state = state14(state)
    if not isinstance(task, str) or not task.strip():
        raise ValueError('π0.5 需要非空任务提示词')
    batch = {'observation.state': torch.from_numpy(state), 'task': task}
    for key, name in CAMERAS.items():
        frame = np.asarray(frames[name])
        if frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3 or min(frame.shape[:2]) < 1:
            raise ValueError(f'{name} 必须为非空 HWC uint8 RGB 图像')
        batch[key] = torch.from_numpy(np.ascontiguousarray(frame)).permute(2, 0, 1).float().div(255)
    return batch


def predict_chunk(policy, preprocessor, postprocessor, payload, horizon):
    import torch
    started = time.monotonic()
    with torch.inference_mode():
        actions = policy.predict_action_chunk(preprocessor(make_batch(payload['state'], payload['frames'], payload['task'])))
        actions = postprocessor(actions)
        values = actions.detach().float().cpu().numpy()
    if values.ndim != 3 or values.shape[0] != 1 or values.shape[2] != 14 or values.shape[1] < horizon:
        raise ValueError(f'π0.5 动作输出形状错误：{values.shape}')
    if not np.isfinite(values).all():
        raise ValueError('π0.5 输出包含 NaN/Inf，取消执行')
    return values[0, :horizon].copy(), 1000 * (time.monotonic() - started)


def load_policy(options):
    import torch
    from lerobot.policies.factory import make_pre_post_processors
    from lerobot.policies.pi05.configuration_pi05 import PI05Config
    from lerobot.policies.pi05.modeling_pi05 import PI05Policy

    class StrictPI05Policy(PI05Policy):
        # Native fine-tuned checkpoints must fail on missing/mismatched weights.
        # The base-conversion loader can swallow load exceptions and return random parameters.
        use_native_pretrained_loader = True

    if options['device'] == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('模型环境 CUDA 不可用')
    path = Path(options['checkpoint'])
    config = PI05Config.from_pretrained(path, local_files_only=True)
    config.device = options['device']
    config.dtype = getattr(torch, options['dtype'])
    config.compile_model = False
    config.n_action_steps = options['horizon']
    if options.get('num_inference_steps') is not None:
        config.num_inference_steps = options['num_inference_steps']
    overrides = {'device_processor': {'device': options['device']}}
    if options.get('tokenizer_path'):
        overrides['tokenizer_processor'] = {'tokenizer_name': options['tokenizer_path']}
    # Construct processors first so a missing tokenizer fails before allocating model weights.
    pre, post = make_pre_post_processors(policy_cfg=config, pretrained_path=path,
                                        preprocessor_overrides=overrides,
                                        postprocessor_overrides={'device_processor': {'device': 'cpu'}})
    policy = StrictPI05Policy.from_pretrained(path, config=config, strict=True, local_files_only=True).eval()
    policy.reset()
    return policy, pre, post


def policy_worker(fd):
    """Private inherited Unix socket, no public listener, cameras or robot connections."""
    connection = Connection(fd)
    policy = pre = post = None
    horizon = None
    try:
        while True:
            request = connection.recv()
            try:
                operation = request['op']
                if operation == 'close':
                    return
                if operation == 'load':
                    options = request['options']
                    policy, pre, post = load_policy(options)
                    horizon = options['horizon']
                    connection.send({'ok': True})
                elif operation == 'reset':
                    if policy is None:
                        raise RuntimeError('模型尚未加载')
                    policy.reset()
                    for processor in (pre, post):
                        reset = getattr(processor, 'reset', None)
                        if callable(reset):
                            reset()
                    connection.send({'ok': True})
                elif operation == 'predict':
                    if policy is None:
                        raise RuntimeError('模型尚未加载')
                    actions, latency = predict_chunk(policy, pre, post, request, horizon)
                    connection.send({'ok': True, 'actions': actions, 'prediction_ms': latency})
                else:
                    raise ValueError(f'未知模型操作：{operation}')
            except Exception as exc:
                connection.send({'ok': False, 'error': f'{type(exc).__name__}: {exc}'})
                return
    except (EOFError, BrokenPipeError, ConnectionResetError):
        pass
    finally:
        connection.close()


class LocalPolicyProcess:
    def __init__(self, args, spec, stop):
        self.args, self.stop = args, stop
        self.process = self.connection = None
        self.lock = threading.Lock()
        parent, child = socket.socketpair()
        try:
            self.process = subprocess.Popen([str(args.model_python), '-u', str(Path(__file__).resolve()), '--_worker-fd', str(child.fileno())],
                                            pass_fds=(child.fileno(),), cwd=PROJECT_ROOT,
                                            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
            self.connection = Connection(parent.detach())
            options = {key: str(getattr(args, key)) if isinstance(getattr(args, key), Path) else getattr(args, key)
                       for key in ('checkpoint', 'device', 'dtype', 'tokenizer_path', 'num_inference_steps')}
            options['horizon'] = spec.horizon
            self.request({'op': 'load', 'options': options}, args.model_load_timeout)
        except BaseException:
            self.close()
            raise
        finally:
            parent.close()
            child.close()

    def request(self, payload, timeout=None):
        with self.lock:
            if self.stop.is_set():
                raise InferenceStopped()
            deadline = time.monotonic() + (timeout or self.args.prediction_timeout)
            self.connection.send(payload)
            while not self.connection.poll(.05):
                if self.stop.is_set():
                    raise InferenceStopped()
                if self.process.poll() is not None:
                    raise RuntimeError(f'模型进程已退出，退出码 {self.process.returncode}，请查看上方日志')
                if time.monotonic() >= deadline:
                    raise TimeoutError('π0.5 模型加载或推理超时')
            result = self.connection.recv()
            if not result.get('ok'):
                raise RuntimeError('π0.5 模型进程：' + result.get('error', '未知错误'))
            return result

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        if self.process is not None:
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process = None


class PI05Predictor:
    def __init__(self, model, task):
        self.model, self.task = model, task
        self.policy = self
        self._action_queue = deque()
        self.last_prediction_ms = 0.

    def __call__(self, snapshot):
        response = self.model.request({'op': 'predict', 'state': snapshot.state,
                                       'frames': snapshot.frames, 'task': self.task})
        actions = np.asarray(response['actions'], dtype=np.float32)
        if actions.ndim != 2 or actions.shape[1] != 14 or len(actions) < 1 or not np.isfinite(actions).all():
            raise ValueError('模型进程返回了无效动作块')
        self.last_prediction_ms = float(response['prediction_ms'])
        return ActionChunk(snapshot.source_step, snapshot.captured_at, actions.copy(), self.last_prediction_ms)

    def select_action(self, snapshot):
        if not self._action_queue:
            if snapshot is None:
                raise ValueError('新动作块必须使用最新观测')
            self._action_queue.extend(self(snapshot).actions)
        return self._action_queue.popleft().copy()

    def reset(self):
        self._action_queue.clear()
        self.model.request({'op': 'reset'})


def check_dependencies(args):
    missing = [name for name in ('pyrealsense2', 'zmq', 'cv2') if find_spec(name) is None]
    if missing:
        raise ImportError(f'当前环境缺少硬件依赖 {missing}，请使用 dobot_xtrainer 环境运行入口')
    if not args.model_python.is_file() or not os.access(args.model_python, os.X_OK):
        raise ValueError(f'model-python 不是可执行的 Python：{args.model_python}')


def ensure_hardware_available(args):
    from scripts.replay_trajectory import assert_ui_idle
    assert_ui_idle()
    if not os.environ.get('XTRAINER_UI_TASK') and not args.reset_only:
        try:
            with urlopen('http://127.0.0.1:4173/api/status', timeout=2) as response:
                if response.headers.get('X-Xtrainer-Service') == '1':
                    status = json.load(response)
                    if status.get('tasks', {}).get('cameras', {}).get('state') in {'starting', 'running', 'stopping'}:
                        raise RuntimeError('独立脚本需要使用三路相机，请先关闭上位机的相机预览')
        except (URLError, TimeoutError, ConnectionError):
            pass
    try:
        with socket.create_connection((args.hostname, args.robot_port), timeout=2):
            pass
    except OSError as exc:
        raise RuntimeError('请先在另一终端用 dobot_xtrainer 环境启动 Run_Inference/launch_nodes_inference.py') from exc


def run(args):
    spec = validate_checkpoint(args)
    dataset = resolve_dataset(args)
    args.task = resolve_task(args, dataset)
    goal = resolve_goal(args, dataset, spec)
    print(f'π0.5 权重：{args.checkpoint}\n任务：{args.task}\n模型环境：{args.model_python}')
    print(f'控制：{args.fps:g} Hz，绝对动作；chunk_size={spec.chunk_size}，执行段={spec.horizon}')
    print(f'相机方向：top={args.flip_top}, left={args.flip_left}, right={args.flip_right}（True=旋转180°）；不裁剪')
    if args.state_center and args.reset_to_start:
        print(f'起始位姿：{args.state_center}')
    if args.check_only:
        print('本地文件检查通过；未加载模型、未检查 tokenizer 缓存、未连接设备。')
        return
    check_dependencies(args)
    ensure_hardware_available(args)
    if args.reset_only:
        from Run_Inference.start_pose import run_reset_only
        run_reset_only(args, goal)
        return
    import cv2
    import zmq
    from dobot_control.env import RobotEnv
    from dobot_control.robots.robot_node import ZMQClientRobot
    from dobot_control.cameras.realsense_camera import RealSenseCamera

    stop = threading.Event()
    previous = {}
    model = client = None
    motion_started = False
    cameras, readers = [], {}
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, lambda *_: stop.set())
        # Load weights/tokenizer successfully before opening hardware.
        model = LocalPolicyProcess(args, spec, stop)
        predictor = PI05Predictor(model, args.task)
        state_input = ModelStateInput(spec.stats['observation.state.mean'], spec.stats['observation.state.std'],
                                      fix_constant_state=args.fix_constant_state,
                                      use_commanded_grippers=args.use_commanded_grippers,
                                      initial_grippers=args.initial_grippers)
        config = configparser.ConfigParser()
        if not config.read(args.camera_config):
            raise ValueError(f'相机配置不存在：{args.camera_config}')
        serials = [config.get('CAMERA', name).strip() for name in ('top', 'left', 'right')]
        if len(set(serials)) != 3 or not all(serials):
            raise ValueError('三路相机序列号必须非空且不同')
        for name, serial in zip(('top', 'left', 'right'), serials):
            camera = RealSenseCamera(device_id=serial, flip=getattr(args, 'flip_' + name))
            cameras.append(camera)
            readers[name] = CameraReader(camera, stop)
        deadline = time.monotonic() + args.camera_timeout
        while any(reader.frame is None for reader in readers.values()):
            if stop.wait(.01):
                return
            if time.monotonic() >= deadline:
                raise RuntimeError('等待相机首帧超时')
        client = ZMQClientRobot(port=args.robot_port, host=args.hostname)
        client._socket.setsockopt(zmq.RCVTIMEO, 5000)
        client._socket.setsockopt(zmq.SNDTIMEO, 5000)
        client._socket.setsockopt(zmq.LINGER, 0)
        if client.num_dofs() != 14:
            raise ValueError('机器人服务必须提供双臂 14 维接口')
        env = RobotEnv(client)
        measured = state14(env.get_obs()['joint_positions'])
        if stop.is_set():
            return
        motion_started = not args.dry_run
        if goal is not None and not args.dry_run:
            measured = reset_to_start(env, goal, state_input, measured, stop, args)
            if measured is None:
                return
        predictor.reset()
        loop_config = SimpleNamespace(temporal_ensemble_coeff=None, chunk_size=spec.chunk_size,
                                      n_action_steps=spec.horizon)
        run_control_loop(args, loop_config, predictor, env, readers, state_input, measured, stop)
    except InferenceStopped:
        pass
    finally:
        stop.set()
        if motion_started:
            from scripts.replay_trajectory import request_stop
            request_stop()
        if model is not None:
            model.close()
        for camera in cameras:
            try:
                camera._pipeline.stop()
            except Exception:
                pass
        for reader in readers.values():
            reader.thread.join(timeout=2)
        if client is not None:
            client.close()
            client._context.term()
        if args.show_img:
            cv2.destroyAllWindows()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        print('π0.5 推理已停止。')


if __name__ == '__main__':
    try:
        options = parse_args()
        if options._worker_fd is not None:
            policy_worker(options._worker_fd)
        else:
            run(options)
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        print(f'π0.5 推理失败：{type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
