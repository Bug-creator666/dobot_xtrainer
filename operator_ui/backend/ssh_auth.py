"""Provide OpenSSH with a one-time password through a private local socket."""
import os
from pathlib import Path
import socket
import tempfile
import threading


def take_password(body):
    password = body.pop('ssh_password', '')
    if not isinstance(password, str) or len(password) > 1024 or any(char in password for char in '\r\n\0'):
        raise ValueError('SSH 密码格式无效')
    try:
        password.encode('utf-8')
    except UnicodeError as error:
        raise ValueError('SSH 密码格式无效') from error
    return password


def askpass_env(password):
    if not password:
        return {}

    directory = tempfile.TemporaryDirectory(prefix='xtrainer-ssh-', dir='/tmp')
    endpoint = str(Path(directory.name) / 'askpass.sock')
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        server.bind(endpoint)
        server.listen(1)
        server.settimeout(15)
    except OSError:
        server.close()
        directory.cleanup()
        raise

    def serve_once():
        try:
            with server:
                client, _ = server.accept()
                with client:
                    client.settimeout(2)
                    client.sendall(password.encode('utf-8') + b'\n')
        except OSError:
            pass
        finally:
            directory.cleanup()

    threading.Thread(target=serve_once, daemon=True).start()
    return {
        'SSH_ASKPASS': str(Path(__file__).with_name('ssh_askpass.py').resolve()),
        'SSH_ASKPASS_REQUIRE': 'force',
        'XTRAINER_SSH_ASKPASS_SOCKET': endpoint,
    }
