#!/usr/bin/env python3
"""OpenSSH reads this helper's stdout directly, never through the task logger."""
import os
import socket
import sys


def main():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(os.environ['XTRAINER_SSH_ASKPASS_SOCKET'])
        with client.makefile('rb') as stream:
            secret = stream.readline(4097)
    if not secret.endswith(b'\n'):
        return 1
    sys.stdout.buffer.write(secret)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (KeyError, OSError):
        sys.exit(1)
