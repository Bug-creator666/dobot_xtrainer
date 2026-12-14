"""Coordinate a trajectory writer and recycling across processes on Linux."""
from contextlib import contextmanager
import fcntl
from pathlib import Path


class RecordingInProgress(RuntimeError):
    pass


class EpisodeWriter:
    def __init__(self):
        self.path = None
        self.stream = None

    def start(self, path):
        path = Path(path)
        if path == self.path:
            return
        self.finish()
        path.mkdir(parents=True, exist_ok=True)
        stream = (path / '.recording.lock').open('a+b')
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            stream.close()
            raise
        self.path, self.stream = path, stream

    def finish(self):
        if self.stream is not None:
            self.stream.close()
        self.path = self.stream = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.finish()


@contextmanager
def finalized_episode(path):
    """Keep the deletion lock until recycling completes; support old datasets."""
    try:
        stream = (Path(path) / '.recording.lock').open('rb')
    except FileNotFoundError:
        yield
        return
    with stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RecordingInProgress('该轨迹正在录制或保存，请等待本条轨迹保存完成') from exc
        yield


def episode_is_recording(path):
    try:
        with finalized_episode(path):
            return False
    except RecordingInProgress:
        return True
