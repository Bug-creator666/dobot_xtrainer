#!/usr/bin/env python3
"""校验 Xtrainer LeRobot v3 数据集，并启动本项目的 LeRobot ACT 训练。"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEROBOT_SOURCE = PROJECT_ROOT / "ModelTrain" / "lerobot-main" / "src"
DEFAULT_TORCH_HOME = PROJECT_ROOT / "ckpt"
DEFAULT_DATASET = PROJECT_ROOT.parent / "datasets" / "xtrainer_lerobot_test"
DEFAULT_OUTPUT = PROJECT_ROOT / "outputs" / "train" / "act_xtrainer_test"
DEFAULT_BATCH_SIZE = 16
DEFAULT_STEPS = 50000
DEFAULT_CHUNK_SIZE = 50


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-root", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--job-name", default="act_xtrainer")
    parser.add_argument("--repo-id", default="local/xtrainer", help="本地数据集标识；数据从 dataset-root 加载")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--device", choices=("cuda", "cpu", "mps"), default="cuda")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS)
    parser.add_argument("--num-workers", type=int, default=8)
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    parser.add_argument("--n-action-steps", type=int, default=None, help="默认等于 chunk-size")
    parser.add_argument("--lr", type=float, default=1e-5)
    parser.add_argument("--lr-backbone", type=float, default=1e-5)
    parser.add_argument("--save-freq", type=int, default=10000)
    parser.add_argument("--log-freq", type=int, default=10)
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--video-backend", choices=("pyav", "torchcodec"), default="pyav")
    parser.add_argument("--torch-home", type=Path, default=DEFAULT_TORCH_HOME,
                        help="本地预训练权重缓存根目录，默认项目目录下的 ckpt")
    parser.add_argument("--no-pretrained-backbone", action="store_true",
                        help="不加载 ImageNet ResNet18 预训练权重")
    parser.add_argument("--dry-run", action="store_true", help="只检查数据文件并打印训练命令，不启动训练")
    args = parser.parse_args()
    if args.n_action_steps is None:
        args.n_action_steps = args.chunk_size
    if min(args.batch_size, args.steps, args.chunk_size, args.n_action_steps, args.save_freq, args.log_freq) <= 0:
        parser.error("batch-size/steps/chunk-size/n-action-steps/save-freq/log-freq 必须为正数")
    if args.num_workers < 0 or args.n_action_steps > args.chunk_size:
        parser.error("num-workers 不能为负数，n-action-steps 不能大于 chunk-size")
    if args.lr <= 0 or args.lr_backbone <= 0:
        parser.error("学习率必须为正数")
    args.dataset_root = args.dataset_root.expanduser().resolve()
    args.output_dir = args.output_dir.expanduser().resolve()
    args.torch_home = args.torch_home.expanduser().resolve()
    return args


def check_dataset(root: Path) -> dict:
    """确认转换完成且状态和动作维度与 Xtrainer 推理一致。"""
    required = (
        "meta/info.json", "meta/stats.json", "meta/tasks.parquet",
        "meta/episodes/chunk-000/file-000.parquet", "data/chunk-000/file-000.parquet",
    )
    for relative in required:
        path = root / relative
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"数据转换未完成或路径错误，缺少文件：{path}")
    info = json.loads((root / "meta/info.json").read_text(encoding="utf-8"))
    features = info["features"]
    for key in ("observation.state", "action"):
        if features.get(key, {}).get("shape") != [14]:
            raise ValueError(f"{key} 应为 14 维，当前配置：{features.get(key)}")
    episode_count = int(info.get("total_episodes", 0))
    if episode_count <= 0 or int(info.get("total_frames", 0)) <= 0:
        raise ValueError("数据集为空")
    for key in ("observation.images.top", "observation.images.left_wrist", "observation.images.right_wrist"):
        if features.get(key, {}).get("dtype") != "video":
            raise ValueError(f"缺少视频特征：{key}")
        for episode in range(episode_count):
            path = root / info["video_path"].format(video_key=key, chunk_index=0, file_index=episode)
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f"缺少或尚未编码完成的视频：{path}")
    return info


def training_command(args: argparse.Namespace) -> list[str]:
    command = [
        sys.executable, "-m", "lerobot.scripts.lerobot_train",
        "--policy.type=act",
        f"--dataset.repo_id={args.repo_id}",
        f"--dataset.root={args.dataset_root}",
        f"--dataset.video_backend={args.video_backend}",
        "--dataset.use_imagenet_stats=true",
        f"--output_dir={args.output_dir}",
        f"--job_name={args.job_name}",
        f"--policy.device={args.device}",
        "--policy.push_to_hub=false",
        f"--policy.chunk_size={args.chunk_size}",
        f"--policy.n_action_steps={args.n_action_steps}",
        f"--policy.optimizer_lr={args.lr}",
        f"--policy.optimizer_lr_backbone={args.lr_backbone}",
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
    if args.no_pretrained_backbone:
        command.append("--policy.pretrained_backbone_weights=null")
    return command


def main() -> None:
    args = parse_args()
    source = LEROBOT_SOURCE
    if not (source / "lerobot/scripts/lerobot_train.py").is_file():
        raise ValueError(f"本地 LeRobot 训练入口不存在：{source}")
    if args.output_dir.exists():
        raise ValueError(f"训练输出目录已存在，请用 --output-dir 指定新目录：{args.output_dir}")
    if not args.no_pretrained_backbone:
        weights = args.torch_home / "hub/checkpoints/resnet18-f37072fd.pth"
        if not weights.is_file() or not weights.stat().st_size:
            raise ValueError(f"本地 ResNet18 权重不存在或为空：{weights}")
        print(f"使用本地 ResNet18 预训练权重：{weights}", flush=True)
    info = check_dataset(args.dataset_root)
    command = training_command(args)
    print(f"数据集：{args.dataset_root}\n轨迹：{info['total_episodes']}，帧数：{info['total_frames']}，FPS：{info['fps']}")
    print(f"训练输出：{args.output_dir}\n训练命令：\n{shlex.join(command)}", flush=True)
    if args.dry_run:
        print("检查通过；未启动训练。")
        return
    env = os.environ.copy()
    env["TORCH_HOME"] = str(args.torch_home)
    # 使用当前 checkout，并让 DataLoader 的子进程也导入同一版本。
    env["PYTHONPATH"] = str(source) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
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
    except (OSError, ValueError, KeyError) as exc:
        print(f"无法启动训练：{exc}", file=sys.stderr)
        sys.exit(1)
