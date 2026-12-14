"""Stream a dataset or checkpoint tree over SSH using bounded JSON headers.

This module runs on both hosts. Each file header is followed by exactly its
declared byte count, and a final header marks a complete transfer.
"""
import ctypes
import errno
import json
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tempfile


def header(stream, value):
    stream.write(json.dumps(value).encode() + b'\n')
    stream.flush()


def read_header(stream):
    line = stream.readline(65536)
    if not line.endswith(b'\n'):
        raise ValueError('传输中断，未收到完整的文件信息')
    result = json.loads(line)
    if not isinstance(result, dict):
        raise ValueError('传输格式无效')
    return result


def check_tree(directory, kind):
    if kind == 'dataset' and not (directory / 'meta/info.json').is_file():
        raise ValueError('请选择含 meta/info.json 的 LeRobot 数据集目录')
    if kind == 'checkpoint' and not (directory / 'config.json').is_file():
        raise ValueError('请选择含 config.json 的 pretrained_model 权重目录')
    if kind == 'checkpoint' and not any(path.is_file() for path in directory.glob('*.safetensors')):
        raise ValueError('所选权重目录缺少 .safetensors 文件')


def transfer_bytes(source, target, size, update):
    remaining = size
    while remaining:
        chunk = source.read(min(remaining, 1024 * 1024))
        if not chunk:
            raise ValueError('传输中断，文件数据不完整')
        target.write(chunk)
        remaining -= len(chunk)
        update(len(chunk))


def send_tree(directory, kind, output, progress=lambda done,total: None):
    directory = directory.resolve(strict=True)
    check_tree(directory, kind)
    entries = []
    total = 0
    def fail(error):
        raise error
    for root, dirs, files in os.walk(directory, onerror=fail):
        for name in sorted(dirs + files):
            path = Path(root) / name
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                size = None
            elif stat.S_ISREG(info.st_mode):
                size = info.st_size
                total += size
            else:
                raise ValueError(f'传输目录内有符号链接或特殊文件：{path.relative_to(directory)}')
            entries.append((path, size))
    header(output, {'bytes':total,'entries':len(entries)})
    done = 0
    def update(size):
        nonlocal done
        done += size
        progress(done,total)
    progress(0,total)
    for path, size in entries:
        header(output, {'path':path.relative_to(directory).as_posix(),'size':size})
        if size is not None:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd,'rb') as source:
                current = os.fstat(source.fileno())
                if not stat.S_ISREG(current.st_mode) or current.st_size != size:
                    raise ValueError(f'传输时源文件发生变化：{path.name}')
                transfer_bytes(source,output,size,update)
    header(output, {'complete':True})


def publish(staging, destination):
    # Linux renameat2 publishes atomically even if another writer creates the target.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    if rename(-100, os.fsencode(staging), -100, os.fsencode(destination), 1):
        code = ctypes.get_errno()
        if code == errno.EEXIST:
            raise ValueError(f'目标目录已存在：{destination}')
        raise OSError(code, os.strerror(code), str(destination))


def receive_tree(destination, kind, source, progress=lambda done,total: None):
    if os.path.lexists(destination):
        raise ValueError(f'目标目录已存在：{destination}')
    if not destination.parent.is_dir():
        raise ValueError(f'目标父目录不存在：{destination.parent}')
    summary = read_header(source)
    total, count = summary.get('bytes'), summary.get('entries')
    if type(total) is not int or total < 0 or type(count) is not int or count < 1:
        raise ValueError('传输起始信息无效')
    done = 0
    def update(size):
        nonlocal done
        done += size
        progress(done,total)
    with tempfile.TemporaryDirectory(prefix='.xtrainer-transfer-',dir=destination.parent) as temp:
        stage = Path(temp) / 'data'
        stage.mkdir()
        progress(0,total)
        for _ in range(count):
            item = read_header(source)
            raw_path, size = item.get('path'), item.get('size')
            if not isinstance(raw_path,str) or any(part in ('','.','..') for part in raw_path.split('/')):
                raise ValueError('传输清单包含无效路径')
            output = stage / PurePosixPath(raw_path)
            if 'size' not in item or (size is not None and (type(size) is not int or size < 0 or done+size > total)):
                raise ValueError('传输清单包含无效文件大小')
            if size is None:
                output.mkdir()
            else:
                with output.open('xb') as target:
                    transfer_bytes(source,target,size,update)
        if done != total or read_header(source).get('complete') is not True:
            raise ValueError('传输未完成，目标目录未生成')
        check_tree(stage,kind)
        publish(stage,destination)


def main():
    action, kind, path = sys.argv[1:]
    try:
        if action == 'send':
            send_tree(Path(path),kind,sys.stdout.buffer)
        else:
            receive_tree(Path(path),kind,sys.stdin.buffer)
            header(sys.stdout.buffer,{'xtrainer_transfer_complete':True})
    except (OSError,ValueError) as error:
        if action == 'receive':
            header(sys.stdout.buffer,{'xtrainer_transfer_error':str(error)})
        else:
            print(str(error),file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
