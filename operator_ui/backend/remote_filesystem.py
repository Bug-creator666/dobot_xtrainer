"""List remote paths over the same SSH connection settings used for training."""
import json
import os
from pathlib import Path
import shlex
import subprocess

from commands import ssh_prefix
from core import RequestError
from ssh_auth import askpass_env,take_password


# Keep the same listing, filtering and pagination behavior on both machines.
# Send the listing options on stdin so paths never become shell arguments.
LIST_SCRIPT = Path(__file__).with_name('filesystem.py').read_text(encoding='utf-8') + '''
import json
import sys

try:
    result = browse_paths(**json.load(sys.stdin))
except (OSError, ValueError) as error:
    result = {'error': str(error)}
print(json.dumps({'xtrainer_listing': result}),flush=True)
'''


def browse_remote_paths(body):
    remote = body.get('remote')
    if not isinstance(remote, dict):
        raise RequestError('请填写 SSH 连接信息')
    password = take_password(body)
    ssh = ssh_prefix(remote, password_login=bool(password))
    command = shlex.join(['python3', '-I', '-c', LIST_SCRIPT])
    argv = [*ssh, command]
    options = {
        'value': str(body.get('path', '/')),
        'kind': str(body.get('kind', 'directory')),
        'hidden': body.get('hidden') is True,
        'search': str(body.get('search', '')),
        'offset': int(body.get('offset', 0)),
    }
    if not options['value'].startswith('/') or len(options['value']) > 4096 or len(options['search']) > 512:
        raise RequestError('无效的远程路径或筛选词')
    try:
        env = {**os.environ, **askpass_env(password)} if password else None
        response = subprocess.run(argv, input=json.dumps(options), capture_output=True, text=True, timeout=10, env=env)
    except subprocess.TimeoutExpired as error:
        raise RequestError('读取远程目录超时，请检查 SSH 连接') from error
    try:
        listing = json.loads(response.stdout).get('xtrainer_listing')
    except (ValueError,AttributeError):
        listing = None
    if response.returncode not in (0,255) or not isinstance(listing,dict):
        if 'Host key verification failed' in response.stderr or 'REMOTE HOST IDENTIFICATION HAS CHANGED' in response.stderr:
            raise RequestError('SSH 主机密钥校验失败，请先核对远程主机指纹')
        if 'Permission denied' in response.stderr:
            raise RequestError('SSH 登录失败，请检查用户名和密码' if password else 'SSH 密钥登录失败，可填写 SSH 密码后重试')
        raise RequestError('无法读取远程目录，请检查 SSH 连接及远程 python3')
    if 'error' in listing:
        raise RequestError(listing['error'])
    return listing
