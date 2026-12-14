"""Bridge a directory transfer between the workstation and the SSH process."""
import json
from pathlib import Path
import subprocess
import sys
import time

from transfer_stream import receive_tree,read_header,send_tree


def event(kind,data):
    print('@xtrainer:'+json.dumps({'event':kind,'data':data}),flush=True)


def run(direction, source, destination, argv):
    last = -1.0
    def progress(done,total):
        nonlocal last
        now = time.monotonic()
        if done in (0,total) or now-last >= .35:
            event('transfer',{'bytes_done':done,'bytes_total':total})
            last = now
    uploading = direction == 'upload'
    ssh = subprocess.Popen(argv,stdin=subprocess.PIPE if uploading else subprocess.DEVNULL,stdout=subprocess.PIPE)
    try:
        if uploading:
            try:
                with ssh.stdin:
                    send_tree(Path(source),'dataset',ssh.stdin,progress)
            except BrokenPipeError:
                pass
            reply = read_header(ssh.stdout)
            if reply.get('xtrainer_transfer_error'):
                raise ValueError(reply['xtrainer_transfer_error'])
            if reply.get('xtrainer_transfer_complete') is not True:
                raise ValueError('远程服务器未确认上传完成')
        else:
            receive_tree(Path(destination),'checkpoint',ssh.stdout,progress)
        # The application-level receipt also works on gateways without exit status.
        event('result',{'destination':destination})
    finally:
        if ssh.poll() is None:
            try:
                ssh.wait(timeout=5)
            except subprocess.TimeoutExpired:
                ssh.kill()
                ssh.wait()
        ssh.stdout.close()


if __name__ == '__main__':
    try:
        run(sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4:])
    except (OSError,ValueError) as error:
        print(f'传输失败：{error}',file=sys.stderr,flush=True)
        event('result',{'error':str(error)})
        raise SystemExit(1)
