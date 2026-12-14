#!/usr/bin/env python3
"""使用本项目的 LeRobot 源码微调 π0.5，支持单任务和多任务 Xtrainer 数据。

数据须由 convert_xtrainer_lerobot_v3.py 按 --action-mode abs 转换，任务提示词
从数据集自动读取。预训练目录须为完整的 LeRobot π0.5 checkpoint，包含
config.json、model.safetensors 和两份 policy processor 配置及其状态文件。
分词器使用 checkpoint 中的配置，需要已缓存相应资源或能够访问模型源。

    python ModelTrain/train_pi0.5.py --pretrained-path /path/to/pi05_base --dry-run
    python ModelTrain/train_pi0.5.py --pretrained-path /path/to/pi05_base

常用配置在下方 DEFAULT_* 中；命令行参数可覆盖。不会自动上传模型或数据。
"""

from __future__ import annotations

import argparse
from importlib.metadata import PackageNotFoundError, version
import json
import math
import os
from pathlib import Path
import shlex
import sys
import tomllib

TRAINING_DIR = Path(os.environ.get("XTRAINER_PROJECT_ROOT", "/home/dobot/robot_ws/dobot_xtrainer")) / "ModelTrain"
PROJECT_ROOT = Path(os.environ.get("XTRAINER_PROJECT_ROOT", "/home/dobot/robot_ws/dobot_xtrainer"))
LEROBOT_SOURCE = PROJECT_ROOT / "ModelTrain/lerobot-main/src"
DEFAULT_PRETRAINED = Path("/home/dobot/robot_ws/dobot_xtrainer/ckpt/pi05_base")
DEFAULT_DATASET = Path("/home/dobot/robot_ws/datasets/xtrainer_lerobot_test")
DEFAULT_OUTPUT = Path("/home/dobot/robot_ws/dobot_xtrainer/outputs/train/pi05_xtrainer_test")
DEFAULT_DTYPE = "bfloat16"
DEFAULT_BATCH_SIZE = 16
DEFAULT_STEPS = 30000
DEFAULT_CHUNK_SIZE = 50
DEFAULT_NUM_WORKERS = 16
DEFAULT_SAVE_FREQ = 5000
DEFAULT_LOG_FREQ = 200

# 复用 ACT 入口中与算法无关的 Xtrainer v3 文件、14 维特征及视频完整性检查。
sys.path.insert(0, str(TRAINING_DIR))
from train_act import check_dataset as check_xtrainer_dataset


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pretrained-path", type=Path, default=DEFAULT_PRETRAINED,
                        help="本地 LeRobot π0.5 checkpoint，默认项目下 ckpt/pi05_base")
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--job-name", default="pi05_xtrainer")
    parser.add_argument("--repo-id", default="local/xtrainer")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--dtype", choices=("bfloat16", "float32"),
                        help="默认 CUDA 使用 bfloat16，CPU 使用 float32")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS)
    parser.add_argument("--num-workers", type=int, default=DEFAULT_NUM_WORKERS)
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    parser.add_argument("--n-action-steps", type=int, help="默认等于 chunk-size")
    parser.add_argument("--lr", type=float, default=2.5e-5)
    parser.add_argument("--save-freq", type=int, default=DEFAULT_SAVE_FREQ)
    parser.add_argument("--log-freq", type=int, default=DEFAULT_LOG_FREQ)
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--video-backend", choices=("pyav", "torchcodec"), default="pyav")
    parser.add_argument("--gradient-checkpointing", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--freeze-vision-encoder", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--train-expert-only", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--dry-run", action="store_true", help="检查本地文件并打印命令，不加载模型或启动训练")
    args = parser.parse_args(argv)
    args.n_action_steps = args.chunk_size if args.n_action_steps is None else args.n_action_steps
    if min(args.batch_size, args.steps, args.chunk_size, args.n_action_steps, args.save_freq, args.log_freq) <= 0:
        parser.error("batch-size/steps/chunk-size/n-action-steps/save-freq/log-freq 必须为正数")
    if args.num_workers < 0 or args.n_action_steps > args.chunk_size:
        parser.error("num-workers 不能为负数，n-action-steps 不能大于 chunk-size")
    if not math.isfinite(args.lr) or args.lr <= 0:
        parser.error("lr 必须为有限正数")
    if args.dtype is None:
        args.dtype = DEFAULT_DTYPE if args.device == "cuda" else "float32"
    for key in ("pretrained_path", "dataset_root", "output_dir"):
        setattr(args, key, getattr(args, key).expanduser().resolve())
    return args


def require_file(path: Path) -> None:
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"缺少文件或文件为空：{path}")


def check_pretrained(args: argparse.Namespace) -> None:
    root = args.pretrained_path
    for name in ("config.json", "model.safetensors", "policy_preprocessor.json", "policy_postprocessor.json"):
        require_file(root / name)
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    if config.get("type") != "pi05":
        raise ValueError(f"预训练模型必须是 pi05，当前 type={config.get('type')!r}")
    for key in ("max_state_dim", "max_action_dim"):
        if int(config.get(key, 32)) < 14:
            raise ValueError(f"预训练模型 {key} 小于 Xtrainer 的 14 维")
    pipelines = {}
    for name in ("policy_preprocessor.json", "policy_postprocessor.json"):
        pipeline = json.loads((root / name).read_text(encoding="utf-8"))
        steps = pipeline.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"{name} 不是有效的 processor 配置")
        pipelines[name] = {step.get("registry_name"): step for step in steps}
        for step in steps:
            if step.get("state_file"):
                require_file(root / step["state_file"])
    relative = pipelines["policy_preprocessor.json"].get("relative_actions_processor")
    absolute = pipelines["policy_postprocessor.json"].get("absolute_actions_processor")
    if (
        config.get("use_relative_actions", False)
        or (relative and relative.get("config", {}).get("enabled", False))
        or (absolute and absolute.get("config", {}).get("enabled", False))
    ):
        raise ValueError("当前入口使用绝对动作，请使用未启用相对动作预处理的 π0.5 checkpoint")


def check_dataset(root: Path) -> tuple[dict, list[str]]:
    import pandas as pd

    info = check_xtrainer_dataset(root)
    stats = json.loads((root / "meta/stats.json").read_text(encoding="utf-8"))
    for key in ("observation.state", "action"):
        for quantile in ("q01", "q99"):
            values = stats.get(key, {}).get(quantile)
            if not isinstance(values, list) or len(values) != 14 or not all(math.isfinite(x) for x in values):
                raise ValueError(f"{key}.{quantile} 必须为有限的 14 维统计量，请重新转换数据")
        if any(low > high for low, high in zip(stats[key]["q01"], stats[key]["q99"])):
            raise ValueError(f"{key} 的 q01 不能大于 q99")
    tasks = pd.read_parquet(root / "meta/tasks.parquet")
    if "task_index" not in tasks or tasks.empty or list(tasks["task_index"]) != list(range(len(tasks))):
        raise ValueError("meta/tasks.parquet 的 task_index 必须从 0 连续编号")
    if not all(isinstance(task, str) and task.strip() for task in tasks.index):
        raise ValueError("数据集中缺少有效任务提示词，请用 --prompt 或 --tasks-jsonl 重新转换")
    labels = pd.read_parquet(root / "data/chunk-000/file-000.parquet", columns=["task_index"])["task_index"]
    used = set(labels)
    if len(labels) != info["total_frames"] or not used or not used.issubset(set(tasks["task_index"])):
        raise ValueError("数据帧数或 task_index 与元数据不一致")
    return info, [tasks.iloc[index].name for index in sorted(used)]


def training_command(args: argparse.Namespace) -> list[str]:
    command = [
        sys.executable, "-m", "lerobot.scripts.lerobot_train",
        f"--policy.path={args.pretrained_path}",
        # null 才会替换 checkpoint 中的特征；{} 会被 draccus 当成字典合并。
        # 由 factory 重新解析当前数据集的三路相机和 14 维状态。
        "--policy.input_features=null",
        f"--dataset.repo_id={args.repo_id}",
        f"--dataset.root={args.dataset_root}",
        f"--dataset.video_backend={args.video_backend}",
        "--dataset.use_imagenet_stats=false",
        f"--output_dir={args.output_dir}",
        f"--job_name={args.job_name}",
        f"--policy.device={args.device}",
        f"--policy.dtype={args.dtype}",
        "--policy.push_to_hub=false",
        f"--policy.chunk_size={args.chunk_size}",
        f"--policy.n_action_steps={args.n_action_steps}",
        f"--policy.optimizer_lr={args.lr}",
        f"--policy.gradient_checkpointing={str(args.gradient_checkpointing).lower()}",
        f"--policy.freeze_vision_encoder={str(args.freeze_vision_encoder).lower()}",
        f"--policy.train_expert_only={str(args.train_expert_only).lower()}",
        "--policy.use_relative_actions=false",
        f"--batch_size={args.batch_size}",
        f"--steps={args.steps}",
        f"--num_workers={args.num_workers}",
        f"--save_freq={args.save_freq}",
        f"--log_freq={args.log_freq}",
        f"--seed={args.seed}",
        "--save_checkpoint=true",
        "--env_eval_freq=0",
        "--trackio.enable=false",
    ]
    return command


def missing_dependencies() -> list[str]:
    from packaging.requirements import Requirement

    project = tomllib.loads((LEROBOT_SOURCE.parent / "pyproject.toml").read_text(encoding="utf-8"))
    extras = project["project"]["optional-dependencies"]
    missing = []
    for group in ("transformers-dep", "scipy-dep", "sentencepiece-dep"):
        for text in extras[group]:
            requirement = Requirement(text)
            try:
                installed = version(requirement.name)
            except PackageNotFoundError:
                missing.append(f"{requirement}（未安装）")
            else:
                if installed not in requirement.specifier:
                    missing.append(f"{requirement}（当前 {installed}）")
    return missing


def main() -> None:
    args = parse_args()
    require_file(LEROBOT_SOURCE / "lerobot/scripts/lerobot_train.py")
    if args.output_dir.exists():
        raise ValueError(f"输出目录已存在，请用 --output-dir 指定新目录：{args.output_dir}")
    check_pretrained(args)
    info, tasks = check_dataset(args.dataset_root)
    command = training_command(args)
    missing = missing_dependencies()
    print(f"预训练模型：{args.pretrained_path}\n数据集：{args.dataset_root}")
    print(f"轨迹：{info['total_episodes']}，帧数：{info['total_frames']}，FPS：{info['fps']}，任务数：{len(tasks)}")
    for task in tasks:
        print(f"  任务：{task}")
    print("动作：绝对关节目标与绝对夹爪目标，与转换脚本 --action-mode abs 一致。")
    print(f"训练输出：{args.output_dir}\n训练命令：\n{shlex.join(command)}", flush=True)
    if missing:
        print("π0.5 依赖尚未就绪：\n  " + "\n  ".join(missing), file=sys.stderr)
        install = [sys.executable, "-m", "pip", "install", "-e", str(LEROBOT_SOURCE.parent) + "[pi]"]
        print(f"可在当前 Python 环境中安装：\n{shlex.join(install)}", file=sys.stderr)
    if args.dry_run:
        print("本地文件检查通过；未加载权重、未检查分词器缓存、未启动训练。")
        return
    if missing:
        raise ValueError("请先补齐上述 π0.5 依赖")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(LEROBOT_SOURCE) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONUNBUFFERED"] = "1"
    if os.environ.get("XTRAINER_UI_TASK") and sys.platform == "linux":
        if os.getppid() != int(os.environ.get("XTRAINER_UI_PARENT", os.getppid())):
            raise RuntimeError("上位机进程已退出，取消启动训练")
        # A backend crash must not leave a detached or paused GPU training job.
        import ctypes
        import signal
        if ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
            raise OSError("无法绑定训练任务到上位机进程生命周期")
    os.execvpe(command[0], command, env)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, ImportError, TypeError) as exc:
        print(f"无法启动 π0.5 训练：{exc}", file=sys.stderr)
        sys.exit(1)
