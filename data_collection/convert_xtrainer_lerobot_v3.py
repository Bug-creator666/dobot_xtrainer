from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import pickle
import re
import shutil
import subprocess
import sys
import tempfile

VIEWS = {
    "leftImg": "observation.images.left_wrist",
    "rightImg": "observation.images.right_wrist",
    "topImg": "observation.images.top",
}
VIDEO_KEYS = ("observation.images.top", "observation.images.left_wrist", "observation.images.right_wrist")


class ConversionProgress:
    """A trajectory is complete only after all three validated videos finish."""
    def __init__(self, episodes):
        self.episodes = episodes
        self.finished_views = [set() for _ in episodes]
        self.read_episodes = 0

    def emit(self, phase, episode=None):
        data = {
            "phase": phase,
            "total_episodes": len(self.episodes),
            "completed_episodes": sum(len(views) == len(VIDEO_KEYS) for views in self.finished_views),
            "read_episodes": self.read_episodes,
            "encoded_videos": sum(map(len, self.finished_views)),
            "total_videos": len(self.episodes) * len(VIDEO_KEYS),
        }
        if episode is not None:
            data["current_episode"] = self.episodes[episode].name
        if os.environ.get("XTRAINER_UI_TASK"):
            print("@xtrainer:" + json.dumps({"event": "conversion", "data": data}), flush=True)
        return data

    def read(self, episode):
        self.read_episodes = episode + 1
        return self.emit("reading", episode)

    def video_done(self, episode, key):
        if key not in VIDEO_KEYS:
            raise ValueError(f"未知相机视角：{key}")
        self.finished_views[episode].add(key)
        return self.emit("encoding", episode)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, default=Path("/root/workspace/datasets/dataset_test/collect_data/"),
                        help="包含各 episode 子目录的原始采集目录")
    parser.add_argument("--output", type=Path, default=Path("/root/workspace/datasets/xtrainer_lerobot_test"),
                        help="新数据集根目录，无需遵循特定父目录命名")
    parser.add_argument("--fps", type=int, default=25, help="实际采集 FPS")
    tasks = parser.add_mutually_exclusive_group(required=False)
    tasks.add_argument("--prompt", default="Pick up the test tube on the table and put it in the box.",
                       help="单任务提示词，自动写入 doc/tasks.jsonl")
    tasks.add_argument("--tasks-jsonl", type=Path, help="多任务")
    parser.add_argument("--action-mode", choices=("abs", "delta"), default="abs")
    parser.add_argument("--gripper-indices", default="", help="delta 时保留绝对值的维度，例如 6,13；默认与原脚本一样为空")
    parser.add_argument("--workers", type=int, default=2, help="并发视频编码数，不是训练 num_workers")
    parser.add_argument("--max-episodes", type=int, default=None,
                        help="只转换按目录名排序的前 N 条轨迹；默认全部，试转可填 3")
    parser.add_argument("--ffmpeg", help="ffmpeg 可执行文件路径")
    parser.add_argument("--ffprobe", help="ffprobe 可执行文件路径")
    parser.add_argument("--encoder", choices=("libx264", "libsvtav1", "libaom-av1"), default="libx264")
    parser.add_argument("--crf", type=int, default=18)
    parser.add_argument("--gop", type=int, default=10, help="H.264 最大关键帧间隔，按帧计；1 表示全 I 帧")
    parser.add_argument("--preset", default="fast", choices=("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"),
                        help="仅 H.264 编码速度预设")
    parser.add_argument("--encode-threads", type=int, default=2, help="每个编码进程的线程数")
    parser.add_argument("--with-state-center", action=argparse.BooleanOptionalAction, default=True,
                        help="默认输出 doc/state_center.json（三路首帧视觉 medoid 代表性起始位姿）")
    parser.add_argument("--with-replay", action=argparse.BooleanOptionalAction, default=True,
                        help="默认输出 doc/replay.jsonl（全部轨迹逐帧状态）")
    args = parser.parse_args()
    if args.tasks_jsonl is not None:
        args.prompt = None  # 显式指定多任务文件时，不使用默认提示词。
    if args.fps <= 0 or args.workers <= 0 or not 0 <= args.crf <= 63:
        parser.error("fps/workers 必须为正数；crf 必须为 0~63")
    if args.encoder == "libx264" and args.crf > 51:
        parser.error("H.264 的 crf 必须为 0~51")
    if args.gop <= 0 or args.encode_threads <= 0 or (args.max_episodes is not None and args.max_episodes <= 0):
        parser.error("gop、encode-threads、max-episodes 必须为正数")
    if args.prompt is not None and not args.prompt.strip():
        parser.error("提示词不能为空")
    try:
        args.gripper_indices = [int(x) for x in args.gripper_indices.split(",") if x.strip()]
    except ValueError:
        parser.error("gripper-indices 格式应为 6,13")
    if any(x < 0 or x >= 14 for x in args.gripper_indices):
        parser.error("gripper-indices 必须在 0~13 内")
    return args


def executable(name, explicit=None):
    if explicit:
        result = shutil.which(str(explicit))
    else:
        bundled = Path(__file__).resolve().parent / "tools/ffmpeg-btbn/bin" / name
        result = str(bundled) if bundled.is_file() and os.access(bundled, os.X_OK) else shutil.which(name)
    if not result:
        raise ValueError(f"找不到 {name}，请安装 ffmpeg 或通过 --{name} 指定路径")
    return result


def inspect_episodes(root, max_episodes=None):
    if not root.is_dir():
        raise ValueError(f"原始目录不存在：{root}")
    episodes = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and not p.is_symlink() and (p / "observation").is_dir())
    if max_episodes is not None:
        episodes = episodes[:max_episodes]
    if not episodes:
        raise ValueError("原始目录下没有 episode 子目录")
    counts = []
    for episode in episodes:
        pkls = list((episode / "observation").glob("*.pkl"))
        expected = {str(i) for i in range(len(pkls))}
        if not expected or {p.stem for p in pkls} != expected:
            raise ValueError(f"{episode}/observation 必须从 0.pkl 开始连续编号")
        for view in VIEWS:
            images = {p.stem for p in (episode / view).glob("*.jpg")}
            if images != expected:
                raise ValueError(f"{episode}/{view} 的 JPG 帧号必须与 observation 的 PKL 一致")
        counts.append(len(pkls))
    if not any(n > 1 for n in counts):
        raise ValueError("至少需要一条包含两帧的轨迹，以匹配原流程的 FPS 推导")
    return episodes, counts


def task_labels(args, episode_count):
    if args.prompt is not None:
        text = json.dumps({"task_index": 0, "task": args.prompt}, ensure_ascii=False) + "\n"
        return {0: args.prompt}, [0] * episode_count, text
    text = args.tasks_jsonl.read_text(encoding="utf-8")
    tasks, specification = {}, None
    for line in text.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if "episode_task_index" in item:
            specification = item["episode_task_index"]
        else:
            tasks[int(item["task_index"])] = str(item["task"])
    if not tasks or sorted(tasks) != list(range(len(tasks))):
        raise ValueError("task_index 必须从 0 开始连续编号")
    if len(tasks) == 1:
        return tasks, [0] * episode_count, text
    if not isinstance(specification, str):
        raise ValueError("多任务 JSONL 必须包含 episode_task_index 区间串")
    labels = {}
    for segment in specification.split(","):
        match = re.fullmatch(r"\s*(\d+)\s*~\s*(\d+)\s*-\s*(\d+)(?:\s*/\s*(\d+))?\s*", segment)
        if not match:
            raise ValueError(f"错误的 episode_task_index 片段：{segment}")
        start, end, even = map(int, match.group(1, 2, 3))
        odd = int(match.group(4)) if match.group(4) is not None else even
        if end < start:
            raise ValueError(f"区间起点大于终点：{segment}")
        for ep in range(start, end + 1):
            if ep in labels:
                raise ValueError(f"episode {ep} 重复分配任务")
            labels[ep] = even if ep % 2 == 0 else odd
    if sorted(labels) != list(range(episode_count)) or set(labels.values()) - tasks.keys():
        raise ValueError("任务区间必须完整覆盖所有 episode，且只能引用已定义的 task_index")
    return tasks, [labels[i] for i in range(episode_count)], text


def make_data(episodes, counts, labels, fps, mode, grippers, progress=None):
    import numpy as np
    import pandas as pd

    records = []
    for eid, (episode, count) in enumerate(zip(episodes, counts)):
        states = []
        for i in range(count):
            with (episode / "observation" / f"{i}.pkl").open("rb") as handle:
                payload = pickle.load(handle)
            state = np.asarray(payload["joint_positions"] if isinstance(payload, dict) else payload,
                               dtype=np.float32).reshape(-1)
            if state.shape != (14,) or not np.isfinite(state).all():
                raise ValueError(f"{episode}/observation/{i}.pkl：需要有限的 14 维 joint_positions")
            states.append(state)
        previous = None
        for i, state in enumerate(states):
            last = i == count - 1
            if mode == "abs":
                action = states[i if last else i + 1].copy()
            elif last:
                action = np.zeros(14, dtype=np.float32)
                if previous is not None:
                    action[grippers] = previous[grippers]
            else:
                action = states[i + 1] - state
                action[grippers] = states[i + 1][grippers]
            previous = action
            records.append({"action": action, "observation.state": state,
                            "timestamp": np.float32(i / fps), "frame_index": i,
                            "episode_index": eid, "index": len(records), "task_index": labels[eid]})
        print(f"读取 episode {eid}: {episode.name}, {count} 帧", flush=True)
        if progress is not None:
            progress.read(eid)
    return pd.DataFrame(records).astype({"timestamp": "float32", "frame_index": "int64",
                                        "episode_index": "int64", "index": "int64", "task_index": "int64"})


def dump_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")


def make_stats(df):
    import numpy as np

    result = {}
    for column in ("action", "observation.state", "index", "timestamp", "episode_index", "task_index", "frame_index"):
        array = np.asarray(df[column].tolist(), dtype=np.float64)
        if column not in ("action", "observation.state"):
            array = array[:, None]
        stats = {"min": array.min(0).tolist(), "max": array.max(0).tolist(),
                 "mean": array.mean(0).tolist(), "std": array.std(0).tolist(), "count": [len(df)]}
        for key, q in (("q01", .01), ("q10", .1), ("q50", .5), ("q90", .9), ("q99", .99)):
            stats[key] = np.quantile(array, q, axis=0).tolist()
        result[column] = stats
    return result


def encode_video(job):
    episode, count, output, args = job
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="xtrainer_encode_") as directory:
        for i in range(count):
            (Path(directory) / f"frame_{i:06d}.jpg").symlink_to(episode / f"{i}.jpg")
        command = [args.ffmpeg, "-y", "-framerate", str(args.fps), "-i", str(Path(directory) / "frame_%06d.jpg"),
                   "-c:v", args.encoder, "-crf", str(args.crf)]
        if args.encoder == "libx264":
            command += ["-preset", args.preset, "-g", str(args.gop), "-keyint_min", str(args.gop),
                        "-sc_threshold", "0", "-bf", "0", "-threads", str(args.encode_threads)]
        elif args.encoder == "libsvtav1":
            command += ["-preset", "8", "-threads", str(args.encode_threads)]
        else:
            command += ["-cpu-used", "8", "-row-mt", "1", "-tiles", "2x2", "-threads", str(args.encode_threads)]
        command += ["-pix_fmt", "yuv420p", str(output)]
        process = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if process.returncode:
            raise RuntimeError(f"视频编码失败 {output}:\n{process.stderr[-6000:]}")
    # Check frame count and dimensions rather than silently accepting partial output.
    process = subprocess.run([args.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=codec_name,width,height,nb_frames", "-of", "json", str(output)],
                             check=True, capture_output=True, text=True)
    stream = json.loads(process.stdout)["streams"][0]
    if stream.get("nb_frames") not in (None, "N/A") and int(stream["nb_frames"]) != count:
        raise ValueError(f"视频帧数不匹配：{output}")
    return stream


def inferred_fps(df):
    # Keep the original float32 timestamp / mean-of-frame-rates convention.
    timestamps, frames = df["timestamp"].values, df["frame_index"].values
    rates = []
    for i in range(1, len(df)):
        if frames[i] > frames[i - 1]:
            rates.append((frames[i] - frames[i - 1]) / (timestamps[i] - timestamps[i - 1]))
    return sum(rates) / len(rates)


def make_episodes(counts, labels, tasks, fps):
    import pandas as pd

    rows, start = [], 0
    for eid, count in enumerate(counts):
        row = {"episode_index": eid, "tasks": [tasks[labels[eid]]], "length": count,
               "data/chunk_index": 0, "data/file_index": 0,
               "dataset_from_index": start, "dataset_to_index": start + count}
        for key in VIDEO_KEYS:
            row.update({f"videos/{key}/chunk_index": 0, f"videos/{key}/file_index": eid,
                        f"videos/{key}/from_timestamp": 0.0, f"videos/{key}/to_timestamp": float(count / fps)})
        row.update({"meta/episodes/chunk_index": 0, "meta/episodes/file_index": 0})
        rows.append(row)
        start += count
    return pd.DataFrame(rows)


def make_info(output, df, counts, tasks, streams, fps):
    names = [f"J{i}.pos" for i in range(1, 15)]
    features = {key: {"dtype": "float32", "shape": [14], "names": names}
                for key in ("action", "observation.state")}
    for key in VIDEO_KEYS:
        stream = streams[key]
        height, width = int(stream["height"]), int(stream["width"])
        video = {"video.height": height, "video.width": width, "video.codec": stream["codec_name"],
                 "video.pix_fmt": "yuv420p", "video.is_depth_map": False, "video.fps": fps,
                 "video.channels": 3, "has_audio": False}
        features[key] = {"dtype": "video", "shape": [height, width, 3], "names": ["height", "width", "channels"],
                         "video_info": dict(video), "info": dict(video)}
    for key in ("timestamp", "frame_index", "episode_index", "index", "task_index"):
        features[key] = {"dtype": "float32" if key == "timestamp" else "int64", "shape": [1], "names": None}
    return {"codebase_version": "v3.0", "robot_type": "x_trainer", "total_episodes": len(counts),
            "total_frames": len(df), "total_tasks": len(set(df["task_index"])), "chunks_size": 1000,
            # LeRobot 要求这两个整数字段为正；小数据集不能四舍五入为 0。
            "data_files_size_in_mb": max(1, round(sum(p.stat().st_size for p in (output / "data").rglob("*.parquet")) / 1024**2)),
            "video_files_size_in_mb": max(1, round(sum(p.stat().st_size for p in (output / "videos").rglob("*.mp4")) / 1024**2)),
            "fps": fps, "splits": {"train": f"0:{len(counts)}"},
            "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
            "video_path": "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4", "features": features}


def write_center(output, root, episodes, df):
    import numpy as np
    from PIL import Image

    vectors = []
    for episode in episodes:
        chunks = []
        for view in ("topImg", "leftImg", "rightImg"):
            with Image.open(episode / view / "0.jpg") as image:
                chunks.append(np.asarray(image.convert("RGB").resize((96, 72), Image.BILINEAR),
                                         dtype=np.float64).reshape(-1) / 255)
        vectors.append(np.concatenate(chunks))
    matrix = np.stack(vectors)
    sums = [float(np.linalg.norm(matrix - vector, axis=1).sum()) for vector in matrix]
    chosen = int(np.argmin(sums))
    row = df.groupby("episode_index", sort=False).nth(0).iloc[chosen]
    record = {"method": "euclidean_medoid_first_rgb_three_views",
              "description": ("每个 episode 取三路首帧 JPG，resize 后拼接为视觉向量；"
                              "在这些向量上求欧氏 medoid，输出该 episode 首帧的 observation.state"),
              "selection": {"rule": ("episode_index 对齐 collect_data 排序后的时间戳文件夹；"
                                     "每路取最小帧号 JPG；三视角拼接后 L2 medoid"),
                            "view_folders": ["topImg", "leftImg", "rightImg"], "embed_size_wh": [96, 72],
                            "visual_feature_dim": matrix.shape[1], "episode_index_column": "episode_index",
                            "frame_index_column": "frame_index"},
              "data_parquet": str(output / "data/chunk-000/file-000.parquet"), "collect_data": str(root),
              "num_episodes": len(episodes), "state_dim": 14, "medoid_row_index_in_parquet": int(row.name),
              "medoid_index_among_first_frames": chosen, "sum_distances": sums[chosen],
              "mean_distance_to_other_episode_visuals": sums[chosen] / max(len(episodes) - 1, 1),
              "state": row["observation.state"].tolist(), "subsample": False}
    for key in ("episode_index", "frame_index", "index", "timestamp", "task_index"):
        record[f"medoid_row_{key}"] = row[key].item() if hasattr(row[key], "item") else row[key]
    dump_json(output / "doc/state_center.json", record)


def convert(args):
    import pandas as pd

    root, output = args.input.expanduser().resolve(), args.output.expanduser().resolve()
    if root == output or root in output.parents or output in root.parents:
        raise ValueError("输入、输出目录不能相同或互相包含")
    if output.exists():
        raise ValueError(f"输出已存在：{output}；请指定新的目录，避免混入旧数据")
    episodes, counts = inspect_episodes(root, args.max_episodes)
    tasks, labels, task_text = task_labels(args, len(episodes))
    args.ffmpeg, args.ffprobe = executable("ffmpeg", args.ffmpeg), executable("ffprobe", args.ffprobe)
    encoders = subprocess.run([args.ffmpeg, "-hide_banner", "-encoders"], check=True, capture_output=True, text=True)
    if args.encoder not in encoders.stdout:
        raise ValueError(f"FFmpeg 不支持 {args.encoder}")
    print(f"测试版编码：{args.encoder}, CRF={args.crf}, "
          f"H.264 GOP={args.gop}, B帧=0；轨迹数={len(episodes)}", flush=True)
    progress = ConversionProgress(episodes)
    progress.emit("reading")
    df = make_data(episodes, counts, labels, args.fps, args.action_mode, args.gripper_indices, progress)
    output.mkdir(parents=True)
    (output / "doc").mkdir()
    (output / "doc/tasks.jsonl").write_text(task_text, encoding="utf-8")
    parquet = output / "data/chunk-000/file-000.parquet"
    parquet.parent.mkdir(parents=True)
    df.to_parquet(parquet, index=False)
    (output / "meta").mkdir()
    pd.DataFrame({"task_index": sorted(tasks)}, index=[tasks[i] for i in sorted(tasks)]).to_parquet(output / "meta/tasks.parquet")
    dump_json(output / "meta/stats.json", make_stats(df))
    # Queue complete trajectories together so the first completed episode does
    # not have to wait for one whole camera view of the dataset to finish.
    jobs = [(eid, (episode / raw, count, output / "videos" / key / "chunk-000" / f"file-{eid:03d}.mp4", args))
            for eid, (episode, count) in enumerate(zip(episodes, counts)) for raw, key in VIEWS.items()]
    streams = {}
    progress.emit("encoding")
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(encode_video, job): (eid, job) for eid, job in jobs}
        for future in as_completed(futures):
            eid, job = futures[future]
            stream = future.result()
            key = job[2].parents[1].name
            if key in streams and any(stream[field] != streams[key][field] for field in ("width", "height", "codec_name")):
                raise ValueError(f"同一视角的各轨迹视频格式不一致：{key}")
            streams[key] = stream
            # Keep all stdout writes on this thread so JSON progress cannot
            # interleave with parallel encoder completion messages.
            print(f"编码完成：{job[2]}", flush=True)
            progress.video_done(eid, key)
    progress.emit("finalizing")
    episode_path = output / "meta/episodes/chunk-000/file-000.parquet"
    episode_path.parent.mkdir(parents=True)
    fps = inferred_fps(df)
    make_episodes(counts, labels, tasks, fps).to_parquet(episode_path, index=False)
    dump_json(output / "meta/info.json", make_info(output, df, counts, tasks, streams, round(fps)))
    if args.with_state_center:
        write_center(output, root, episodes, df)
        print(f"已生成代表性起始位姿：{output / 'doc/state_center.json'}", flush=True)
    if args.with_replay:
        with (output / "doc/replay.jsonl").open("w", encoding="utf-8") as handle:
            for _, row in df.iterrows():
                handle.write(json.dumps({"episode_index": int(row["episode_index"]), "frame_index": int(row["frame_index"]),
                                         "state": row["observation.state"].tolist()}, ensure_ascii=False) + "\n")
        print(f"已生成轨迹回放状态：{output / 'doc/replay.jsonl'}（{len(df)} 帧）", flush=True)
    print(f"\n转换完成：{output}\n轨迹：{len(episodes)}，总帧数：{len(df)}，动作模式：{args.action_mode}")
    progress.emit("complete")


if __name__ == "__main__":
    try:
        convert(parse_args())
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"转换失败：{exc}", file=sys.stderr)
        sys.exit(1)
