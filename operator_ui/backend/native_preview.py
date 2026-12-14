"""One desktop preview host for all views; no taskbar applications or device ownership."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import threading
import time

from core import UI, RequestError

VIEWS = {'top': '顶部相机', 'left': '左腕相机', 'right': '右腕相机'}


def viewer_address(base_url, view=None):
    key = hashlib.sha256(base_url.encode()).hexdigest()[:20]
    return '\0xtrainer-camera-host-' + key


def viewer_request(base_url, view=None, op='status', timeout=.4, **options):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as channel:
            channel.settimeout(timeout)
            channel.connect(viewer_address(base_url, view))
            channel.sendall(json.dumps({'op': op, 'view': view, **options}).encode() + b'\n')
            data = b''
            while b'\n' not in data and len(data) < 8192:
                chunk = channel.recv(8192 - len(data))
                if not chunk:
                    break
                data += chunk
        result = json.loads(data)
        return result if result.get('ok') else None
    except (OSError, ValueError):
        return None


class NativeWindowManager:
    def __init__(self, runtime, base_url):
        self.runtime = Path(runtime)
        self.base_url = base_url
        self.lock = threading.Lock()

    def open(self, view, python):
        if view not in VIEWS:
            raise RequestError('未知相机视角')
        with self.lock:
            existing = viewer_request(self.base_url, view, 'open')
            if existing:
                return {**existing, 'native': True, 'reused': existing.get('reused', True)}
            if not os.environ.get('DISPLAY'):
                raise RequestError('原生窗口需要在有图形桌面的会话中启动后端（缺少 DISPLAY）')
            log_path = self.runtime / 'native-camera-host.log'
            self.runtime.mkdir(parents=True, exist_ok=True)
            env = os.environ.copy()
            env['PYTHONUNBUFFERED'] = '1'
            env['PYTHONDONTWRITEBYTECODE'] = '1'
            # A viewer has its own lifetime: no task parent watchdog or device cleanup.
            for key in ('XTRAINER_UI_PARENT', 'XTRAINER_UI_TASK', 'XTRAINER_UI_RUNTIME'):
                env.pop(key, None)
            try:
                with log_path.open('a') as log:
                    child = subprocess.Popen(
                        [str(python), '-u', str(UI / 'backend/native_camera_host.py'),
                         '--base-url', self.base_url, '--view', view],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                        env=env, start_new_session=True,
                    )
            except OSError as exc:
                raise RequestError('无法启动原生相机窗口：' + str(exc)) from exc
            # Reap manually closed windows without binding their lifetime to the server.
            threading.Thread(target=child.wait, daemon=True).start()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                result = viewer_request(self.base_url, view, 'open')
                if result:
                    return {**result, 'native': True, 'reused': False}
                if child.poll() is not None:
                    detail = log_path.read_text(errors='replace')[-1600:]
                    raise RequestError('原生窗口启动失败，请检查 Tkinter、Pillow 和桌面连接：' + detail)
                time.sleep(.05)
            # A process which never opened a window is a failed launch, not an active viewer.
            child.terminate()
            raise RequestError('原生窗口启动超时，请查看 ' + str(log_path))

    # Intentionally no shutdown hook: only the window's close button closes a viewer.
