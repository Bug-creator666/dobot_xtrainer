"""Test only newly created overlays against an already running preview; no device commands."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import tkinter as tk
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from native_camera_host import PreviewHost

root = tk.Tk(className='XtrainerPreviewTest')
listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
listener.bind('\0xtrainer-overlay-qa-' + str(os.getpid()))
listener.listen(8)
listener.setblocking(False)
host = PreviewHost(root, os.environ.get('QA_URL', 'http://127.0.0.1:4173'), listener)


def pump_until(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        root.update()
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError('Overlay did not reach expected state')


try:
    for view in ('top', 'left', 'right'):
        host.show(view)
    pump_until(lambda: all(v.snapshot()['ready'] and v.drawn_size for v in host.views.values()))
    snapshots = [v.snapshot() for v in host.views.values()]
    assert len({s['pid'] for s in snapshots}) == 1
    assert len({s['window_id'] for s in snapshots}) == 3
    assert all(s['frameless'] and s['mapped'] for s in snapshots)
    managed = {int(x, 16) for x in re.findall(r'0x[0-9a-f]+', subprocess.check_output(['xprop', '-root', '_NET_CLIENT_LIST'], text=True))}
    assert all(s['frame_id'] not in managed and s['window_id'] not in managed for s in snapshots)

    overlay = host.views['top']
    x, y, w, h = overlay.snapshot()['bounds']
    overlay.press(SimpleNamespace(x=100, y=100, x_root=x+100, y_root=y+100))
    overlay.drag(SimpleNamespace(x_root=x+220, y_root=y+160))
    pump_until(lambda: overlay.snapshot()['bounds'][:2] == [x+120, y+60])
    overlay.pointer = None
    x, y, w, h = overlay.snapshot()['bounds']
    overlay.press(SimpleNamespace(x=w-10, y=h-10, x_root=x+w-10, y_root=y+h-10))
    overlay.drag(SimpleNamespace(x_root=x+w+70, y_root=y+h+50))
    pump_until(lambda: overlay.snapshot()['bounds'][2:] == [w+80, round((w+80)*3/4)])
    overlay.pointer = None

    # The close hit target closes only that view; the shared GUI host and others remain.
    old_pid = overlay.snapshot()['pid']
    overlay.press(SimpleNamespace(x=overlay.canvas.winfo_width()-19, y=19))
    root.update()
    assert set(host.views) == {'left', 'right'}
    assert all(v.snapshot()['mapped'] for v in host.views.values())
    reopened = host.show('top')
    assert reopened['pid'] == old_pid and not reopened['reused']
    pump_until(lambda: host.views['top'].snapshot()['ready'])
    print(json.dumps({'status': 'passed', 'sharedProcess': True, 'noTaskbarWindows': True,
                      'imageDrag': True, 'cornerResize': True, 'independentCloseAndReopen': True}))
finally:
    for overlay in list(host.views.values()):
        overlay.close()
    try:
        root.update()
        root.destroy()
    except tk.TclError:
        pass
    listener.close()
