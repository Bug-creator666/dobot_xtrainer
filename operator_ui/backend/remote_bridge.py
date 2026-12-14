"""Keep the SSH control pipe owned by the backend; EOF/parent loss stops remote work."""
import json
import os
import select
import signal
import subprocess
import sys
import time
import base64
stop=False
parent=int(os.environ.get("XTRAINER_UI_PARENT",os.getppid()))
def interrupt(*_):
 global stop
 stop=True
for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):signal.signal(sig,interrupt)
argv=json.loads(base64.b64decode(sys.argv[1]))
p=subprocess.Popen(argv,stdin=subprocess.PIPE,text=True)
try:
 while p.poll() is None and not stop:
  if os.getppid()!=parent:break
  ready,_,_=select.select([sys.stdin],[],[],.25)
  if ready:
   line=sys.stdin.readline()
   if not line:break
   p.stdin.write(line);p.stdin.flush()
   if json.loads(line).get('op')=='stop':stop=True
 if p.poll() is None:
  try:p.stdin.write('{"op":"stop"}\n');p.stdin.flush();p.stdin.close()
  except (BrokenPipeError,OSError):pass
  try:p.wait(timeout=8)
  except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=2)
 sys.exit(p.returncode or 0)
finally:
 if p.poll() is None:p.terminate()
