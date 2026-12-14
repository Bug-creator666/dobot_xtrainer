"""Read and update the camera and computer settings in the robot INI."""
import configparser
from pathlib import Path
import re
import tempfile

from core import RequestError
from scripts.workspace_limits import WORKSPACE_SECTION, read_workspace, validate_workspace


CAMERAS = ('top', 'left', 'right')


def read_config(path):
    config = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding='utf-8') as source:
            config.read_file(source)
    except (configparser.Error, UnicodeError) as error:
        raise RequestError('设备配置文件格式无效') from error
    return config


def public_settings(config):
    return {'camera': {name: config.get('CAMERA', name, fallback='') for name in CAMERAS},
            'workspace': read_workspace(config)}


def save_device_settings(path, body):
    camera = body.get('camera', {})
    if not isinstance(camera, dict) or any(name not in CAMERAS for name in camera):
        raise RequestError('无效的相机配置')
    workspace = body.get('workspace', {})
    if not isinstance(workspace, dict):
        raise RequestError('无效的工作台空间范围')
    passcode = body.get('passcode')
    if 'passcode' in body and (
        not isinstance(passcode, str) or not passcode or passcode != passcode.strip()
        or any(char in passcode for char in '\r\n\x00')
    ):
        raise RequestError('电脑密码不能为空或包含换行、首尾空白')

    config = read_config(path)
    if workspace:
        limits = validate_workspace({**read_workspace(config), **workspace})
        if not config.has_section(WORKSPACE_SECTION):
            config.add_section(WORKSPACE_SECTION)
        for name,value in limits.items():
            config.set(WORKSPACE_SECTION, name, str(value))
    if camera:
        merged = public_settings(config)['camera']
        for name, serial in camera.items():
            if not isinstance(serial, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', serial.strip()):
                raise RequestError('相机序列号需为 1 至 64 位字母、数字、下划线或连字符')
            merged[name] = serial.strip()
        assigned = [serial for serial in merged.values() if serial]
        if len(set(assigned)) != len(assigned):
            raise RequestError('三路相机的序列号不能重复')
        if not config.has_section('CAMERA'):
            config.add_section('CAMERA')
        for name in camera:
            config.set('CAMERA', name, merged[name])
    if passcode is not None:
        if not config.has_section('COMPUTER'):
            config.add_section('COMPUTER')
        config.set('COMPUTER', 'passcode', passcode)
    settings = public_settings(config)
    if not camera and not workspace and passcode is None:
        return settings

    # Keep the saved INI owner-only and replace it atomically.
    stream = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, prefix='.device-settings-', delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            config.write(stream)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return settings
