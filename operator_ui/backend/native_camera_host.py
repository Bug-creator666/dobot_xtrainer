#!/usr/bin/env python3
"""One hidden Tk application hosting draggable, image-only desktop overlays."""
import argparse
import io
import json
import os
import socket
import struct
import threading
import time
import tkinter as tk
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import urlopen

from PIL import Image, ImageTk
from native_preview import VIEWS, viewer_address, viewer_request


class CameraOverlay:
    def __init__(self, owner, view):
        self.owner, self.view = owner, view
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.frame, self.message, self.sequence = None, '正在连接画面…', 0
        self.rendered = self.photo = self.drawn_size = None
        self.hover, self.pointer, self.after_id = False, None, None
        self.window = tk.Toplevel(owner.root)
        self.window.title('Xtrainer · ' + VIEWS[view])
        # Unmanaged image overlays are deliberately absent from the dock/taskbar.
        self.window.overrideredirect(True)
        self.window.attributes('-topmost', True)
        index = list(VIEWS).index(view)
        screen_w, screen_h = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        width = min(640, max(320, (screen_w-192)//3))
        height = round(width*3/4)
        columns = max(1, min(3, (screen_w-144)//(width+16)))
        x = min(max(0, screen_w-width), 80+(index % columns)*(width+16))
        y = min(max(0, screen_h-height), 100+(index//columns)*(height+16))
        self.window.geometry(f'{width}x{height}+{x}+{y}')
        self.window.configure(bg='#101c2b')
        self.window.protocol('WM_DELETE_WINDOW', self.close)
        self.window.bind('<Escape>', lambda event: self.close())
        self.canvas = tk.Canvas(self.window, bg='#101c2b', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Enter>', lambda event: self.set_hover(True))
        self.canvas.bind('<Leave>', lambda event: self.set_hover(False))
        self.canvas.bind('<Motion>', self.motion)
        self.canvas.bind('<ButtonPress-1>', self.press)
        self.canvas.bind('<B1-Motion>', self.drag)
        self.canvas.bind('<ButtonRelease-1>', lambda event: setattr(self, 'pointer', None))
        self.canvas.bind('<Button-3>', self.context_menu)
        self.menu = tk.Menu(self.window, tearoff=False)
        self.menu.add_command(label=VIEWS[view], state='disabled')
        self.menu.add_separator()
        self.menu.add_command(label='关闭此画面', command=self.close)
        threading.Thread(target=self.read_frames, daemon=True).start()
        self.after_id = self.window.after(30, self.render)

    def set_hover(self, value):
        self.hover = value
        self.rendered = None

    def motion(self, event):
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        cursor = 'hand2' if event.x >= width-36 and event.y <= 38 else (
            'bottom_right_corner' if event.x >= width-26 and event.y >= height-26 else 'fleur')
        self.canvas.configure(cursor=cursor)

    def press(self, event):
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if event.x >= width-36 and event.y <= 38:
            self.close()
            return
        mode = 'resize' if event.x >= width-26 and event.y >= height-26 else 'move'
        self.pointer = (mode, event.x_root, event.y_root, self.window.winfo_rootx(),
                        self.window.winfo_rooty(), width, height)
        self.window.focus_force()
        self.canvas.focus_set()

    def drag(self, event):
        if not self.pointer or self.stop.is_set():
            return
        mode, px, py, x, y, width, height = self.pointer
        dx, dy = event.x_root-px, event.y_root-py
        screen_w, screen_h = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        if mode == 'move':
            x = max(0, min(x+dx, max(0, screen_w-width)))
            y = max(0, min(y+dy, max(0, screen_h-height)))
            self.window.geometry(f'+{x}+{y}')
        else:
            delta = dx if abs(dx) >= abs(dy*4/3) else dy*4/3
            limit = max(320, min(screen_w-x, (screen_h-y)*4/3))
            width = round(max(320, min(width+delta, limit)))
            height = round(width*3/4)
            self.window.geometry(f'{width}x{height}+{x}+{y}')

    def context_menu(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def read_frames(self):
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                with urlopen(self.owner.base_url+'/api/cameras/'+self.view+'.jpg', timeout=1) as response:
                    payload = response.read(2*1024*1024)
                with Image.open(io.BytesIO(payload)) as source:
                    frame = source.convert('RGB')
                with self.lock:
                    self.frame, self.message = frame, None
                    self.sequence += 1
                delay = max(0, .2-(time.monotonic()-started))
            except (OSError, ValueError, URLError) as exc:
                message = ('相机未就绪，请在主界面启动预览。' if isinstance(exc, HTTPError) and exc.code == 503
                           else '画面暂不可用，等待相机服务恢复…')
                with self.lock:
                    self.frame, self.message = None, message
                    self.sequence += 1
                delay = .8
            self.stop.wait(delay)

    def render(self):
        if self.stop.is_set():
            return
        width, height = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        with self.lock:
            frame, message, sequence = self.frame, self.message, self.sequence
        marker = (sequence, width, height, self.hover)
        if marker != self.rendered:
            self.rendered = marker
            self.canvas.delete('all')
            if frame is not None:
                scale = min(width/frame.width, height/frame.height)
                size = (max(1, round(frame.width*scale)), max(1, round(frame.height*scale)))
                self.photo = ImageTk.PhotoImage(frame.resize(size, Image.Resampling.BILINEAR))
                self.canvas.create_image(width/2, height/2, image=self.photo)
                self.drawn_size = size
            else:
                self.photo = self.drawn_size = None
                self.canvas.create_text(width/2, height/2, text=message, fill='#b1c3d8',
                                        width=max(1, width-32), font=('Noto Sans CJK SC', 12))
            if self.hover or frame is None:
                self.canvas.create_rectangle(width-32, 6, width-6, 32, fill='#20354b', outline='')
                self.canvas.create_text(width-19, 19, text='×', fill='white', font=('Arial', 16))
                self.canvas.create_rectangle(6, 6, 110, 30, fill='#20354b', outline='')
                self.canvas.create_text(14, 18, text=VIEWS[self.view], anchor='w', fill='white', font=('Noto Sans CJK SC', 10))
                for offset in (5, 10, 15):
                    self.canvas.create_line(width-offset, height-4, width-4, height-offset, fill='white', width=2)
        self.after_id = self.window.after(30, self.render)

    def focus(self):
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()
        self.canvas.focus_set()

    def snapshot(self):
        with self.lock:
            ready, frames = self.frame is not None, self.sequence
        return {'ok': True, 'view': self.view, 'pid': os.getpid(), 'window_id': self.window.winfo_id(),
                'frame_id': int(self.window.frame(), 0), 'ready': ready, 'frames': frames,
                'drawn_size': self.drawn_size, 'resizable': [True, True],
                'mapped': bool(self.window.winfo_ismapped()), 'gui': 'tkinter',
                'frameless': bool(self.window.overrideredirect()), 'shared_process': True,
                'bounds': [self.window.winfo_rootx(), self.window.winfo_rooty(),
                           self.window.winfo_width(), self.window.winfo_height()]}

    def close(self):
        if self.stop.is_set():
            return
        self.stop.set()
        if self.after_id:
            self.window.after_cancel(self.after_id)
        self.window.destroy()
        self.owner.views.pop(self.view, None)
        self.owner.schedule_exit()


class PreviewHost:
    def __init__(self, root, base_url, listener):
        self.root, self.base_url, self.listener = root, base_url, listener
        self.views = {}
        self.exit_after = None
        root.withdraw()
        self.command_after = root.after(30, self.commands)

    def show(self, view):
        reused = view in self.views
        if not reused:
            self.views[view] = CameraOverlay(self, view)
            self.views[view].window.update_idletasks()
        self.views[view].focus()
        return {**self.views[view].snapshot(), 'reused': reused}

    def schedule_exit(self):
        if self.exit_after is None:
            self.exit_after = self.root.after_idle(self.exit_if_empty)

    def exit_if_empty(self):
        self.exit_after = None
        if not self.views:
            self.root.after_cancel(self.command_after)
            self.listener.close()
            self.root.destroy()

    def commands(self):
        try:
            channel, _ = self.listener.accept()
        except BlockingIOError:
            channel = None
        if channel is not None:
            with channel:
                channel.settimeout(.15)
                try:
                    uid = struct.unpack('3i', channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
                    if uid != os.getuid():
                        raise ValueError('Wrong desktop user')
                    payload = b''
                    while b'\n' not in payload and len(payload) < 2048:
                        chunk = channel.recv(2048-len(payload))
                        if not chunk:
                            break
                        payload += chunk
                    request = json.loads(payload)
                    view, op = request.get('view'), request.get('op')
                    if view is None and op == 'status':
                        result = {'ok': True, 'pid': os.getpid(), 'views': list(self.views)}
                    elif view not in VIEWS:
                        raise ValueError('Unknown view')
                    elif op == 'open':
                        result = self.show(view)
                    elif view not in self.views:
                        result = {'ok': False, 'error': 'view_not_open'}
                    elif op in {'status', 'focus', 'close'}:
                        overlay = self.views[view]
                        if op == 'focus':
                            overlay.focus()
                        result = overlay.snapshot()
                        if op == 'close':
                            self.root.after_idle(overlay.close)
                    else:
                        raise ValueError('Unknown command')
                    channel.sendall(json.dumps(result).encode()+b'\n')
                except (OSError, ValueError):
                    pass
        self.command_after = self.root.after(30, self.commands)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--view', choices=list(VIEWS), required=True)
    parser.add_argument('--base-url', required=True)
    args = parser.parse_args()
    url = urlparse(args.base_url)
    if url.scheme != 'http' or url.hostname != '127.0.0.1' or not url.port or url.path not in {'', '/'}:
        parser.error('相机服务必须是本机 HTTP 地址')
    base_url = args.base_url.rstrip('/')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(viewer_address(base_url))
        except OSError:
            if viewer_request(base_url, args.view, 'open', timeout=2):
                return
            raise
        listener.listen(8)
        listener.setblocking(False)
        root = tk.Tk(className='XtrainerPreview')
        host = PreviewHost(root, base_url, listener)
        host.show(args.view)
        root.mainloop()


if __name__ == '__main__':
    main()
