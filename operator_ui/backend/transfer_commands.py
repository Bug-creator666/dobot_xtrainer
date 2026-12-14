"""Validate transfer paths and build the SSH worker command."""
from pathlib import Path, PurePosixPath
import shlex
import sys

from commands import ssh_prefix
from core import RequestError, absolute
from transfer_stream import check_tree


def transfer_command(body, *, password_login):
    direction = body.get('direction')
    if direction not in ('upload','download'):
        raise RequestError('无效的传输方向')
    remote = body.get('remote')
    if not isinstance(remote,dict):
        raise RequestError('请填写 SSH 连接信息')
    remote_path = body.get('remote_path','')
    if not isinstance(remote_path,str) or not remote_path.startswith('/') or '\0' in remote_path:
        raise RequestError('请选择远程绝对路径')
    remote_path = PurePosixPath('/' + remote_path.lstrip('/'))
    if '..' in remote_path.parts:
        raise RequestError('请选择有效的远程路径')
    local_value = body.get('local_path','')
    local = absolute(local_value,exists=True)
    if not local.is_dir():
        raise RequestError('请选择本机目录')
    if direction == 'upload':
        check_tree(local,'dataset')
        name = Path(local_value).name
        if not name or name == '..':
            raise RequestError('请选择数据集文件夹')
        source, destination = str(local), str(remote_path / name)
        params = ('receive','dataset',destination)
    else:
        if not remote_path.name:
            raise RequestError('请选择远程权重文件夹')
        source, destination = str(remote_path), str(local / remote_path.name)
        if Path(destination).exists() or Path(destination).is_symlink():
            raise RequestError(f'目标目录已存在：{destination}')
        params = ('send','checkpoint',source)
    backend = Path(__file__).resolve().parent
    script = (backend / 'transfer_stream.py').read_text(encoding='utf-8')
    ssh = ssh_prefix(remote,password_login=password_login)
    command = shlex.join(['python3','-I','-u','-c',script,*params])
    config = {'direction':direction,'source':source,'destination':destination,
              'remote':{key:remote[key] for key in ('host','user','port') if key in remote}}
    return [sys.executable,'-u',str(backend/'transfer_worker.py'),direction,source,destination,*ssh,command],config
