from __future__ import annotations

import argparse
import os
import configparser
import json
import signal
import sys
import threading
import time
import tempfile
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from itertools import count as count_steps
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# ==================== 推理配置区 ====================
# 修改这里后可直接运行：python Run_Inference/run_inference_act.py
# 命令行参数会覆盖这里的配置。
INFERENCE_CONFIG = {
    "checkpoint": str("/home/dobot/dobot_xtrainer/outpus/last/pretrained_model"),  
    "device": "cuda",
    "fps": 25.0,
    "steps": 0,             # 0：持续推理；正整数：执行指定步数后退出
    "show_img": True,       # True：显示三路相机画面
    "dry_run": False,        # True：只推理；False：向机械臂发送动作

    # 衔接优化；不改变关节限幅（仍然无限幅）和图像/状态输入语义
    "async_inference": True, # 后台预测，主线程继续发送已有动作
    "prefetch_steps": 12,    # 剩余 12 步时开始预测；25 Hz 下约提前 480 ms
    "blend_steps": 8,        # 最多 8 步关节过渡（约 320 ms）；夹爪不参与平均
    "preview_fps": 10.0,     # 仅降低显示刷新率，不降低相机采集频率
    "prediction_timeout": 5.0,
    "log_every": 25,

    # 机器人服务与相机配置
    "hostname": "127.0.0.1",
    "robot_port": 6001,
    "camera_config": str(PROJECT_ROOT / "dobot_config/dobot_settings.ini"),
    "camera_timeout": 2.0,

    # 模型状态输入修正；不会修改发送给机械臂的动作
    "fix_constant_state": True,       # 训练 std=0 的状态维度使用训练均值
    "use_commanded_grippers": True,   # 夹爪观测使用上一条成功发送的目标
    "initial_grippers": None,         # 可填写 (左, 右) 初始夹爪值；None 使用训练均值

    # 图像预处理和动作模式需与训练数据一致
    "top_key": "observation.images.top",
    "left_key": "observation.images.left_wrist",
    "right_key": "observation.images.right_wrist",
    "color_order": "rgb",            # 采集 JPEG / LeRobot PyAV 正常解码为 RGB
    "top_crop": (125, 485, 130, 610),  # Y0, Y1, X0, X1
    "no_top_crop": True,              # 采集原图未裁剪；若训练转换做过裁剪需改回 False
    "action_mode": "absolute",       # absolute 或 delta

    # 每次启动先复位到与权重训练数据匹配的代表性首帧，再开始模型推理。
    "reset_to_start": True,
    "reset_only": False,             # 可先只复位并退出，独立确认回位效果
    "state_center": str(PROJECT_ROOT / "Run_Inference/act_start_pose.json"),
    "reset_via_waypoint": False,      # 默认不插入额外抬臂过渡点；直接以演示首帧为目标
    "reset_max_speed_deg": 20.0,      # 复位指令的峰值关节速度上限，度/秒
    "diagnostic_dir": None,          # 可指定目录，保存首帧输入及逐步反馈
}
# ==================== 配置区结束 ====================

sys.path.insert(0, str(PROJECT_ROOT))
# Use the ACT implementation in this checkout, independently of the shell cwd.
sys.path.insert(0, str(PROJECT_ROOT / "ModelTrain" / "lerobot-main" / "src"))
ARM_INDICES = np.array([0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12])
GRIPPER_INDICES = [6, 13]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--checkpoint", type=Path, help="ACT pretrained_model directory")
    parser.add_argument("--device", choices=["cuda", "cpu", "mps"])
    parser.add_argument("--hostname")
    parser.add_argument("--robot-port", type=int)
    parser.add_argument("--fps", type=float, help="Match the training dataset FPS")
    parser.add_argument("--steps", type=int, help="0: run continuously; positive: execution step limit")
    parser.add_argument("--camera-config", type=Path)
    parser.add_argument("--top-key")
    parser.add_argument("--left-key")
    parser.add_argument("--right-key")
    parser.add_argument("--color-order", choices=["rgb", "bgr"])
    parser.add_argument("--top-crop", nargs=4, type=int,
                        metavar=("Y0", "Y1", "X0", "X1"))
    parser.add_argument("--no-top-crop", action="store_true")
    parser.add_argument("--use-top-crop", dest="no_top_crop", action="store_false")
    parser.add_argument("--show-img", action=argparse.BooleanOptionalAction)
    parser.add_argument("--dry-run", action=argparse.BooleanOptionalAction,
                        help="Read hardware and infer without sending commands")
    parser.add_argument("--action-mode", choices=["absolute", "delta"],
                        help="Explicit training action convention; grippers remain absolute")
    parser.add_argument("--state-center", type=Path, help="Optional JSON with a 14-value 'state' for reset")
    parser.add_argument("--reset-to-start", action=argparse.BooleanOptionalAction,
                        help="启动时先恢复演示代表性首帧位姿；默认启用")
    parser.add_argument("--reset-only", action="store_true", help="只复位并退出，不加载模型或启动相机")
    parser.add_argument("--reset-via-waypoint", action=argparse.BooleanOptionalAction)
    parser.add_argument("--reset-max-speed-deg", type=float)
    parser.add_argument("--diagnostic-dir", type=Path, help="保存首帧图像和逐步反馈日志，会产生额外 I/O")
    parser.add_argument("--camera-timeout", type=float)
    parser.add_argument("--fix-constant-state", action=argparse.BooleanOptionalAction)
    parser.add_argument("--use-commanded-grippers", action=argparse.BooleanOptionalAction)
    parser.add_argument("--initial-grippers", nargs=2, type=float, metavar=("LEFT", "RIGHT"))
    parser.add_argument("--async-inference", action=argparse.BooleanOptionalAction)
    parser.add_argument("--prefetch-steps", type=int)
    parser.add_argument("--blend-steps", type=int)
    parser.add_argument("--preview-fps", type=float)
    parser.add_argument("--prediction-timeout", type=float)
    parser.add_argument("--log-every", type=int)
    parser.set_defaults(**INFERENCE_CONFIG)
    args = parser.parse_args()
    if args.steps < 0:
        parser.error("steps must be nonnegative; 0 means continuous inference")
    for name in ("fps", "reset_max_speed_deg",
                 "camera_timeout", "preview_fps", "prediction_timeout", "log_every"):
        value = getattr(args, name)
        if not np.isfinite(value) or value <= 0:
            parser.error(f"{name.replace('_', '-')} must be finite and positive")
    if args.prefetch_steps < 0 or not 0 <= args.blend_steps <= args.prefetch_steps:
        parser.error("Require 0 <= blend-steps <= prefetch-steps")
    if not args.checkpoint.is_dir():
        parser.error(f"Checkpoint directory does not exist: {args.checkpoint}")
    if args.reset_to_start and (not args.state_center or not args.state_center.is_file()):
        parser.error("Start pose JSON is missing; run Run_Inference/start_pose.py first, "
                     "or explicitly pass --no-reset-to-start")
    if args.reset_only and not args.reset_to_start:
        parser.error("--reset-only requires --reset-to-start")
    return args


def state14(values: np.ndarray) -> np.ndarray:
    state = np.asarray(values, dtype=np.float32)
    if state.shape != (14,) or not np.isfinite(state).all():
        raise ValueError(f"Expected a finite state/action of shape (14,), got {state}")
    return state.copy()


def control_target(action: np.ndarray, measured: np.ndarray, mode: str) -> np.ndarray:
    """Convert action convention without clipping or imposing joint bounds."""
    target = state14(action)
    measured = state14(measured)
    if mode == "delta":
        target[ARM_INDICES] += measured[ARM_INDICES]
    target[GRIPPER_INDICES] = np.clip(target[GRIPPER_INDICES], 0.0, 1.0)
    return state14(target)


class ModelStateInput:
    """Match training state semantics without changing joint targets or raw feedback."""

    def __init__(self, mean, std, *, fix_constant_state=True,
                 use_commanded_grippers=True, initial_grippers=None):
        self.mean = state14(mean)
        self.std = state14(std)
        if np.any(self.std < 0):
            raise ValueError("Training state standard deviation must be nonnegative")
        self.constant_mask = self.std == 0
        self.fix_constant_state = fix_constant_state
        self.use_commanded_grippers = use_commanded_grippers
        # Before the first command there is no command history. This is an
        # estimate, not physical feedback; an explicit initial value can override it.
        initial = self.mean[GRIPPER_INDICES] if initial_grippers is None else initial_grippers
        self.grippers = np.asarray(initial, dtype=np.float32).copy()
        if self.grippers.shape != (2,) or not np.isfinite(self.grippers).all():
            raise ValueError("Initial grippers must contain two finite values")

    @classmethod
    def from_preprocessor(cls, preprocessor, **options):
        from lerobot.processor import NormalizerProcessorStep

        for step in preprocessor.steps:
            if isinstance(step, NormalizerProcessorStep):
                stats = step.stats.get("observation.state", {})
                if "mean" in stats and "std" in stats:
                    return cls(stats["mean"], stats["std"], **options)
        raise ValueError("Checkpoint preprocessor has no observation.state mean/std statistics")

    def prepare(self, measured):
        model_state = state14(measured)
        if self.use_commanded_grippers:
            model_state[GRIPPER_INDICES] = self.grippers
        if self.fix_constant_state:
            model_state[self.constant_mask] = self.mean[self.constant_mask]
        return model_state

    def command_sent(self, target):
        """Update only after env.step returns successfully, including reset steps."""
        self.grippers = state14(target)[GRIPPER_INDICES].copy()


class CameraReader:
    """Keep a fresh frame per camera; propagate capture failures to the control loop."""

    def __init__(self, camera: object, stop: threading.Event):
        self.camera = camera
        self.stop = stop
        self.lock = threading.Lock()
        self.frame = None
        self.timestamp = 0.0
        self.error = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self) -> None:
        try:
            while not self.stop.is_set():
                image, _ = self.camera.read()  # RealSenseCamera already returns RGB.
                with self.lock:
                    self.frame = image.copy()
                    self.timestamp = time.monotonic()
        except Exception as exc:
            self.error = exc

    def read(self, timeout: float) -> np.ndarray:
        self.check_fresh(timeout)
        with self.lock:
            return self.frame.copy()

    def check_fresh(self, timeout: float) -> None:
        """Check every control step without copying full images each time."""
        if self.error is not None:
            raise RuntimeError("Camera capture failed") from self.error
        with self.lock:
            if self.frame is None or time.monotonic() - self.timestamp > timeout:
                raise RuntimeError("Camera has no fresh frame")


def image_tensor(image: np.ndarray, shape: tuple, crop: tuple | None, color: str):
    import cv2
    import torch

    if crop is not None:
        y0, y1, x0, x1 = crop
        if not (0 <= y0 < min(y1, image.shape[0]) and 0 <= x0 < min(x1, image.shape[1])):
            raise ValueError(f"Invalid crop {crop} for image {image.shape}")
        image = image[y0:y1, x0:x1]
    if color == "bgr":
        image = image[:, :, ::-1]
    channels, height, width = shape
    if channels != 3:
        raise ValueError(f"Expected CHW image feature with 3 channels, got {shape}")
    if image.shape[:2] != (height, width):
        image = cv2.resize(image, (width, height))
    return torch.from_numpy(np.ascontiguousarray(image)).permute(2, 0, 1).float().div(255).unsqueeze(0)


@dataclass
class ObservationSnapshot:
    source_step: int
    captured_at: float
    state: np.ndarray
    frames: dict[str, np.ndarray]


@dataclass
class ActionChunk:
    source_step: int
    captured_at: float
    actions: np.ndarray
    prediction_ms: float

    def remaining(self, step: int) -> int:
        return max(0, self.source_step + len(self.actions) - step)

    def action_at(self, step: int) -> np.ndarray:
        index = step - self.source_step
        if not 0 <= index < len(self.actions):
            raise ValueError(f"No action aligned to step {step} in chunk from {self.source_step}")
        return self.actions[index].copy()


class InferenceDiagnostics:
    """可选诊断记录；夹爪原始反馈为驱动占位值，不将它当作真实位置。"""

    def __init__(self, directory, args, model_state_input):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.directory = Path(tempfile.mkdtemp(prefix=getattr(args, 'policy_name', 'act').lower() + '_', dir=directory))
        self.trace = (self.directory / "steps.jsonl").open("w", encoding="utf-8", buffering=65536)
        self.saved = False
        metadata = {"python": sys.executable, "script": str(Path(__file__).resolve()),
                    "arguments": vars(args), "state_mean": model_state_input.mean.tolist(),
                    "state_std": model_state_input.std.tolist(),
                    "feedback_note": "raw_state 的夹爪维度由驱动返回占位值；模型夹爪来自成功发送的目标。"}
        (self.directory / "run.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        print(f"Diagnostics: {self.directory}")

    def capture(self, snapshot, raw_state):
        if self.saved:
            return
        import cv2

        np.savez(self.directory / "first_input.npz", raw_state=raw_state, model_state=snapshot.state,
                 source_step=snapshot.source_step, captured_at=snapshot.captured_at,
                 **{f"{name}_rgb": frame for name, frame in snapshot.frames.items()})
        for name, frame in snapshot.frames.items():
            if not cv2.imwrite(str(self.directory / f"first_{name}.png"), frame[:, :, ::-1]):
                raise RuntimeError(f"Cannot save diagnostic image: {name}")
        self.saved = True

    def record(self, step, before, model_state, target, after, sent, elapsed, rpc_ms, prediction_ms):
        error = np.rad2deg(target[ARM_INDICES] - after[ARM_INDICES]).tolist() if sent else None
        record = {"step": step, "raw_state_before": before.tolist(), "model_state": model_state.tolist(),
                  "target": target.tolist(), "raw_state_after": after.tolist(), "command_sent": sent,
                  "arm_error_deg_after_rpc": error, "control_ms": elapsed * 1000,
                  "rpc_ms": rpc_ms, "predict_ms": prediction_ms}
        self.trace.write(json.dumps(record) + "\n")

    def close(self):
        self.trace.close()


class ChunkPredictor:
    """Only the prediction worker accesses torch policy/processors in async mode."""

    def __init__(self, policy, preprocessor, postprocessor, config, mapping, args):
        self.policy = policy
        self.preprocessor = preprocessor
        self.postprocessor = postprocessor
        self.config = config
        self.mapping = mapping
        self.args = args
        self.last_prediction_ms = 0.0

    def batch(self, snapshot: ObservationSnapshot):
        import torch

        batch = {"observation.state": torch.from_numpy(snapshot.state).unsqueeze(0)}
        for key, feature in self.config.image_features.items():
            name = self.mapping[key]
            crop = self.args.top_crop if name == "top" and not self.args.no_top_crop else None
            batch[key] = image_tensor(snapshot.frames[name], feature.shape, crop, self.args.color_order)
        return batch

    def __call__(self, snapshot: ObservationSnapshot) -> ActionChunk:
        import torch

        started = time.monotonic()
        with torch.inference_mode():
            actions = self.policy.predict_action_chunk(self.preprocessor(self.batch(snapshot)))
            # Respect the same execution horizon as select_action's original queue.
            actions = self.postprocessor(actions[:, :self.config.n_action_steps])
            values = actions.detach().float().cpu().numpy()[0].copy()
        if (tuple(actions.shape) != (1, self.config.n_action_steps, 14)
                or not np.isfinite(values).all()):
            raise ValueError(f"Expected finite ACT chunk (1, {self.config.n_action_steps}, 14), "
                             f"got {actions.shape}")
        return ActionChunk(snapshot.source_step, snapshot.captured_at, values,
                           1000 * (time.monotonic() - started))

    def select_action(self, snapshot: ObservationSnapshot | None) -> np.ndarray:
        """Synchronous comparison mode retains ACT's queue/temporal ensemble logic."""
        import torch

        started = time.monotonic()
        with torch.inference_mode():
            # select_action does not inspect the batch while its queue has actions.
            batch = {} if snapshot is None else self.preprocessor(self.batch(snapshot))
            action = self.postprocessor(self.policy.select_action(batch))
        if tuple(action.shape) != (1, 14):
            raise ValueError(f"Expected ACT output shape (1, 14), got {action.shape}")
        values = state14(action.detach().float().cpu().numpy()[0])
        self.last_prediction_ms = 1000 * (time.monotonic() - started) if snapshot is not None else 0.0
        return values


class InferenceStopped(Exception):
    pass


class ChunkScheduler:
    """Prefetch one chunk, align by executed steps, blend overlapping joint targets.

    Control/RPCs and camera snapshots stay in the main thread. A source step is
    the next action at snapshot time. If five actions have since been executed,
    start the new chunk at index five, rather than replaying index zero.
    Overruns never cause bursts of skipped robot commands based on wall time.
    """

    def __init__(self, predict, stop, *, horizon, prefetch_steps, blend_steps, timeout):
        if horizon <= 0 or timeout <= 0 or not 0 <= blend_steps <= prefetch_steps:
            raise ValueError("Invalid chunk scheduling parameters")
        self.predict = predict
        self.stop = stop
        self.prefetch_steps = min(prefetch_steps, horizon - 1)
        self.blend_steps = min(blend_steps, self.prefetch_steps)
        self.timeout = timeout
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="act-predict")
        self.future: Future | None = None
        self.submitted_at = 0.0
        self.active: ActionChunk | None = None
        self.ready: ActionChunk | None = None
        self.swaps = 0
        self.underruns = 0
        self.stale_chunks = 0
        self.last_prediction_ms = 0.0
        self.last_wait_ms = 0.0

    def _submit(self, snapshot: ObservationSnapshot) -> None:
        if self.future is not None or self.ready is not None:
            raise RuntimeError("Only one pending prediction is allowed")
        self.submitted_at = time.monotonic()
        self.future = self.executor.submit(self.predict, snapshot)

    def _collect(self, *, wait=False) -> None:
        if self.future is None:
            return
        while not self.future.done():
            if self.stop.is_set():
                raise InferenceStopped()
            if time.monotonic() - self.submitted_at >= self.timeout:
                raise TimeoutError(f"ACT prediction exceeded {self.timeout:.1f}s")
            if not wait:
                return
            # A short interruptible wait also avoids busy polling.
            self.stop.wait(min(0.01, max(0, self.timeout -
                                       (time.monotonic() - self.submitted_at))))
        self.ready = self.future.result()  # Propagate failures even while old actions remain.
        self.future = None
        if time.monotonic() - self.submitted_at >= self.timeout:
            raise TimeoutError(f"ACT prediction exceeded {self.timeout:.1f}s")

    def _activate(self, step: int) -> None:
        new = self.ready
        if new is None or new.source_step > step:
            raise ValueError("Missing or future-dated prediction")
        skipped = step - new.source_step
        overlap = 0 if self.active is None else min(
            self.blend_steps, self.active.remaining(step), new.remaining(step))
        new.actions = new.actions.copy()
        for index in range(overlap):
            fraction = (index + 1) / overlap
            weight = fraction * fraction * (3 - 2 * fraction)  # smoothstep
            old_action = self.active.action_at(step + index)
            new_action = new.actions[skipped + index]
            new_action[ARM_INDICES] = (
                (1 - weight) * old_action[ARM_INDICES] + weight * new_action[ARM_INDICES])
            # Preserve old gripper commands until the end of the transition,
            # then use the new prediction directly. Never average gripper targets.
            if index < overlap - 1:
                new_action[GRIPPER_INDICES] = old_action[GRIPPER_INDICES]
        self.active, self.ready = new, None
        self.swaps += 1
        self.last_prediction_ms = new.prediction_ms
        print(f"chunk={self.swaps} step={step} source={new.source_step} "
              f"aligned_skip={skipped} blend={overlap} predict={new.prediction_ms:.1f}ms "
              f"snapshot_age={1000 * (time.monotonic() - new.captured_at):.1f}ms")

    def action(self, step: int, capture) -> np.ndarray:
        self.last_wait_ms = 0.0
        if self.stop.is_set():
            raise InferenceStopped()
        self._collect()
        if self.ready is not None and self.ready.remaining(step) == 0:
            self.stale_chunks += 1
            print(f"Discarded exhausted chunk: source={self.ready.source_step}, step={step}")
            self.ready = None
        remaining = 0 if self.active is None else self.active.remaining(step)
        if self.future is None and self.ready is None and remaining <= self.prefetch_steps:
            self._submit(capture())
        if self.ready is not None and remaining <= self.blend_steps:
            self._activate(step)
        elif remaining == 0:
            # No repeat/extrapolation of old targets when prediction misses its deadline.
            if self.active is not None and not self.future.done():
                self.underruns += 1
                print(f"Prediction underrun at step={step}; waiting for a valid chunk")
            waited = time.monotonic()
            self._collect(wait=True)
            self.last_wait_ms = 1000 * (time.monotonic() - waited)
            if self.stop.is_set():
                raise InferenceStopped()
            self._activate(step)
        return state14(self.active.action_at(step))

    def close(self) -> None:
        # Snapshots own their arrays; no worker ever holds a camera or ZMQ socket.
        if self.future is not None:
            self.future.cancel()
        self.executor.shutdown(wait=True, cancel_futures=True)


def run_control_loop(args, config, predictor, env, readers, model_state_input, measured, stop):
    """Separated from hardware setup so scheduling can be verified with offline mocks."""
    import cv2

    scheduler = None
    if args.async_inference:
        scheduler = ChunkScheduler(
            predictor, stop, horizon=config.n_action_steps,
            prefetch_steps=args.prefetch_steps, blend_steps=args.blend_steps,
            timeout=args.prediction_timeout)
        print(f"Async: prefetch={scheduler.prefetch_steps}, blend={scheduler.blend_steps}, "
              f"preview={min(args.preview_fps, args.fps):g}Hz")
    diagnostics = None
    next_preview = 0.0
    overruns = 0
    completed = 0
    loop_started = time.monotonic()
    try:
        if getattr(args, "diagnostic_dir", None):
            diagnostics = InferenceDiagnostics(args.diagnostic_dir, args, model_state_input)
        for step in (count_steps() if args.steps == 0 else range(args.steps)):
            if stop.is_set():
                break
            control_file = Path(os.environ["XTRAINER_UI_TASK"]) / "control.json" if os.environ.get("XTRAINER_UI_TASK") else None
            paused = False
            while control_file is not None and control_file.is_file() and not stop.is_set():
                try:
                    pause_requested = json.loads(control_file.read_text()).get("op") == "pause"
                except (OSError, ValueError):
                    pause_requested = False
                if not pause_requested:
                    break
                paused = True
                stop.wait(0.05)
            if stop.is_set():
                break
            if paused:
                if scheduler is not None:
                    raise RuntimeError("UI pause requires synchronous inference")
                predictor.policy.reset()
                measured = state14(env.get_obs()["joint_positions"])
            tick = time.monotonic()
            rpc_ms = 0.0
            if args.dry_run:
                measured = state14(env.get_obs()["joint_positions"])
                rpc_ms = 1000 * (time.monotonic() - tick)
            # Real mode reuses the observation returned by the last env.step,
            # avoiding another identical feedback RPC before the next command.
            measured_before = measured.copy()
            model_state = model_state_input.prepare(measured)
            for reader in readers.values():
                reader.check_fresh(args.camera_timeout)
            frames = None

            def capture():
                nonlocal frames
                captured_at = time.monotonic()
                if frames is None:
                    frames = {name: reader.read(args.camera_timeout)
                              for name, reader in readers.items()}
                snapshot = ObservationSnapshot(step, captured_at, model_state.copy(), frames)
                if diagnostics is not None:
                    diagnostics.capture(snapshot, measured_before)
                return snapshot

            if args.show_img and tick >= next_preview:
                capture()
                preview = []
                for name in ("left", "top", "right"):
                    image = frames[name][:, :, ::-1]
                    if image.shape[:2] != (480, 640):
                        image = cv2.resize(image, (640, 480))
                    preview.append(image)
                cv2.imshow(getattr(args, 'window_title', "ACT test: left | top | right (q to stop)"), np.hstack(preview))
                next_preview = tick + 1 / min(args.preview_fps, args.fps)
            if args.show_img and cv2.waitKey(1) & 0xFF == ord("q"):
                break
            if scheduler is not None:
                action = scheduler.action(step, capture)
            else:
                needs_batch = (config.temporal_ensemble_coeff is not None
                               or not predictor.policy._action_queue)
                action = predictor.select_action(capture() if needs_batch else None)
            target = control_target(action, measured, args.action_mode)
            if stop.is_set():
                break
            # Prediction waits must not mask a camera capture failure.
            for reader in readers.values():
                reader.check_fresh(args.camera_timeout)
            if not args.dry_run:
                rpc_started = time.monotonic()
                observation = env.step(target, np.array([1, 1]))
                model_state_input.command_sent(target)
                measured = state14(observation["joint_positions"])
                rpc_ms = 1000 * (time.monotonic() - rpc_started)
            completed += 1
            elapsed = time.monotonic() - tick
            overruns += elapsed > 1 / args.fps
            prediction_ms = (predictor.last_prediction_ms if scheduler is None
                             else scheduler.last_prediction_ms)
            if diagnostics is not None:
                diagnostics.record(step, measured_before, model_state, target, measured,
                                   not args.dry_run, elapsed, rpc_ms, prediction_ms)
            if step % args.log_every == 0:
                if os.environ.get("XTRAINER_UI_TASK"):
                    print("@xtrainer:" + json.dumps({"event":"inference","data":{
                        "step":completed,"predict_ms":prediction_ms,"rpc_ms":rpc_ms,
                        "joints_deg":np.rad2deg(measured[ARM_INDICES]).tolist(),
                        "max_error_deg":float(np.abs(np.rad2deg(target[ARM_INDICES]-measured[ARM_INDICES])).max()),
                        "chunk":config.chunk_size}}),flush=True)
                wait_ms = 0.0 if scheduler is None else scheduler.last_wait_ms
                print(f"step={step} control={elapsed * 1000:.1f}ms rpc={rpc_ms:.1f}ms "
                      f"predict={prediction_ms:.1f}ms wait={wait_ms:.1f}ms overruns={overruns} "
                      f"input_grippers={np.round(model_state[GRIPPER_INDICES], 3)} "
                      f"target={np.round(target, 3)}")
                error = np.rad2deg(target[ARM_INDICES] - measured[ARM_INDICES])
                print(f"feedback step={step} command_sent={not args.dry_run} "
                      f"actual_right_deg={np.round(np.rad2deg(measured[7:13]), 2)} "
                      f"arm_max_error_deg={None if args.dry_run else np.round(np.abs(error).max(), 3)}")
                if diagnostics is not None:
                    diagnostics.trace.flush()
            stop.wait(max(0, 1 / args.fps - (time.monotonic() - tick)))
    except InferenceStopped:
        pass
    finally:
        if diagnostics is not None:
            diagnostics.close()
        if scheduler is not None:
            scheduler.close()
        elapsed = time.monotonic() - loop_started
        print(f"Control summary: commands={completed}, average={completed / max(elapsed, 1e-9):.2f}Hz, "
              f"overruns={overruns}, underruns={0 if scheduler is None else scheduler.underruns}, "
              f"stale_chunks={0 if scheduler is None else scheduler.stale_chunks}")


def main(args: argparse.Namespace) -> None:
    import cv2
    import torch
    import zmq
    from lerobot.policies.act.configuration_act import ACTConfig
    from lerobot.policies.act.modeling_act import ACTPolicy
    from lerobot.policies.factory import make_pre_post_processors
    from dobot_control.cameras.realsense_camera import RealSenseCamera
    from dobot_control.env import RobotEnv
    from dobot_control.robots.robot_node import ZMQClientRobot
    from Run_Inference.start_pose import load_start_pose, reset_to_start, run_reset_only

    goal = None
    if args.reset_to_start:
        goal, start_record = load_start_pose(args.state_center, args.checkpoint)
        print(f"Start pose: {args.state_center}, episode={start_record.get('episode', 'explicit')}, "
              f"frame={start_record.get('frame_index', 'explicit')}")
        print(f"Start target_deg={np.round(np.rad2deg(goal[ARM_INDICES]), 2)} "
              f"grippers={np.round(goal[GRIPPER_INDICES], 4)}")
        if args.dry_run:
            print("dry-run: will not reset or send robot commands")
    if args.reset_only:
        run_reset_only(args, goal)
        return

    config = ACTConfig.from_pretrained(args.checkpoint)
    config.device = args.device
    if args.async_inference and config.temporal_ensemble_coeff is not None:
        raise ValueError("Async chunk scheduling requires temporal_ensemble_coeff=None; "
                         "use --no-async-inference for this checkpoint")
    if tuple(config.input_features["observation.state"].shape) != (14,):
        raise ValueError("ACT checkpoint observation.state must have shape (14,)")
    if tuple(config.output_features["action"].shape) != (14,):
        raise ValueError("ACT checkpoint action must have shape (14,)")
    mapping = {args.top_key: "top", args.left_key: "left", args.right_key: "right"}
    if len(mapping) != 3 or set(config.image_features) - mapping.keys():
        raise ValueError(f"Set --top-key/--left-key/--right-key to match {list(config.image_features)}")
    supported = {"observation.state", *config.image_features}
    if set(config.input_features) - supported:
        raise ValueError(f"Unsupported ACT inputs: {set(config.input_features) - supported}")
    policy = ACTPolicy.from_pretrained(args.checkpoint, config=config, strict=True)
    policy.eval()
    policy.reset()
    preprocessor, postprocessor = make_pre_post_processors(
        policy_cfg=config, pretrained_path=args.checkpoint,
        preprocessor_overrides={"device_processor": {"device": args.device}},
    )
    model_state_input = ModelStateInput.from_preprocessor(
        preprocessor, fix_constant_state=args.fix_constant_state,
        use_commanded_grippers=args.use_commanded_grippers,
        initial_grippers=args.initial_grippers,
    )
    predictor = ChunkPredictor(policy, preprocessor, postprocessor, config, mapping, args)
    print(f"ACT loaded: device={args.device}, chunk_size={config.chunk_size}, "
          f"n_action_steps={config.n_action_steps}, temporal_ensemble={config.temporal_ensemble_coeff}")
    print(f"Images: {args.color_order}, top_crop={None if args.no_top_crop else args.top_crop}; "
          f"actions={args.action_mode}; dry_run={args.dry_run}")
    print(f"State input: fix_constant_state={args.fix_constant_state}, "
          f"constant_indices={np.flatnonzero(model_state_input.constant_mask).tolist()}, "
          f"use_commanded_grippers={args.use_commanded_grippers}, "
          f"initial_grippers={model_state_input.grippers.tolist()} "
          f"({'training mean estimate' if args.initial_grippers is None else 'configured estimate'})")

    camera_config = configparser.ConfigParser()
    if not camera_config.read(args.camera_config):
        raise FileNotFoundError(args.camera_config)
    stop = threading.Event()
    previous_handlers = {}
    cameras = []
    readers = {}
    client = None
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[sig] = signal.signal(sig, lambda *_: stop.set())
        for name, flip in (("top", True), ("left", False), ("right", True)):
            serial = camera_config.get("CAMERA", name).strip()
            if not serial:
                raise ValueError(f"Empty {name} camera serial in {args.camera_config}")
            cam = RealSenseCamera(device_id=serial, flip=flip)
            cameras.append(cam)
            readers[name] = CameraReader(cam, stop)
        deadline = time.monotonic() + args.camera_timeout
        while any(reader.frame is None for reader in readers.values()):
            if stop.is_set():
                return
            if time.monotonic() > deadline:
                raise RuntimeError("Timed out waiting for camera first frames")
            time.sleep(0.01)

        client = ZMQClientRobot(port=args.robot_port, host=args.hostname)
        # Bound RPC waits so a missing robot service does not hang indefinitely.
        client._socket.setsockopt(zmq.RCVTIMEO, 5000)
        client._socket.setsockopt(zmq.SNDTIMEO, 5000)
        client._socket.setsockopt(zmq.LINGER, 0)
        env = RobotEnv(client)
        measured = state14(env.get_obs()["joint_positions"])
        if not args.dry_run:
            for pin in (1, 2, 3):
                env.set_do_status([pin, 0])
        if goal is not None and not args.dry_run:
            measured = reset_to_start(env, goal, model_state_input, measured, stop, args)
            if measured is None:
                return
            policy.reset()
        print(f"Inference initial raw_state={np.round(measured, 5)}")
        print(f"Inference initial model_state={np.round(model_state_input.prepare(measured), 5)}")

        run_control_loop(args, config, predictor, env, readers,
                         model_state_input, measured, stop)
    finally:
        stop.set()
        for cam in cameras:
            try:
                cam._pipeline.stop()
            except Exception as exc:
                print(f"Camera cleanup: {exc}", file=sys.stderr)
        for reader in readers.values():
            reader.thread.join(timeout=2)
        if client is not None:
            client.close()
            client._context.term()
        if args.show_img:
            cv2.destroyAllWindows()
        for sig, handler in previous_handlers.items():
            signal.signal(sig, handler)
        print("ACT inference stopped.")


if __name__ == "__main__":
    main(parse_args())
