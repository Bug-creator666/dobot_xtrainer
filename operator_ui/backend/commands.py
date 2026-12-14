"""Validated argv builders; user input is never executed by a local shell."""
import base64
import json
from pathlib import Path
import re
import shlex
import sys
from core import ROOT,RequestError,absolute,positive

def replay_payload(data):
 episode=absolute(data.get('episode',''),exists=True)
 if not (episode/'observation').is_dir():raise RequestError('请选择包含 observation 的单条原始轨迹目录')
 source=data.get('source','state')
 if source not in {'state','control'}:raise RequestError('无效轨迹回放字段')
 fps=data.get('fps')
 if fps is not None and fps!='':
  try:fps=float(fps)
  except (TypeError,ValueError):raise RequestError('回放频率必须为 1 到 60 Hz')
  import math
  if not math.isfinite(fps) or not 1<=fps<=60:raise RequestError('回放频率必须为 1 到 60 Hz')
 else:fps=None
 return {'episode':str(episode),'source':source,'fps':fps}

def replay_argv(payload,python,ui_port=4173):
 argv=[str(python),'-u',str(ROOT/'scripts/replay_trajectory.py'),payload['episode'],'--source',payload['source'],'--ui-port',str(ui_port)]
 if payload['fps'] is not None:argv+=['--fps',str(payload['fps'])]
 return argv

def reset_argv(data,python):
 speed=positive(data.get('speed',100),'重置速度',maximum=100)
 return [str(python),'-u',str(ROOT/'scripts/reset_robot.py'),'--speed',str(speed)]

REMOTE_RUNNER=r'''
import base64,json,os,sys,signal,subprocess,select,time
cfg=json.loads(base64.b64decode(sys.argv[1]));p=subprocess.Popen(cfg['argv'],cwd=cfg['cwd'],env={**os.environ,'XTRAINER_PROJECT_ROOT':cfg['cwd']},start_new_session=True)
stopping=None
try:
 while p.poll() is None:
  ready,_,_=select.select([sys.stdin],[],[],.25)
  if ready:
   line=sys.stdin.readline()
   op=json.loads(line).get('op') if line else 'stop'
   if op=='pause':os.killpg(p.pid,signal.SIGSTOP)
   elif op=='resume':os.killpg(p.pid,signal.SIGCONT)
   elif op=='stop' and stopping is None:
    os.killpg(p.pid,signal.SIGCONT);os.killpg(p.pid,signal.SIGINT);stopping=time.monotonic()
  if stopping and time.monotonic()-stopping>6:os.killpg(p.pid,signal.SIGKILL)
  if stopping:time.sleep(.05)
 print('@xtrainer:'+json.dumps({'event':'remote_exit','data':{'code':p.returncode}}),flush=True)
 sys.exit(p.returncode)
finally:
 if p.poll() is None:
  os.killpg(p.pid,signal.SIGCONT);os.killpg(p.pid,signal.SIGINT)
  try:p.wait(timeout=5)
  except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
'''

def ssh_target(remote):
 host=str(remote.get('host',''));user=str(remote.get('user',''))
 if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:-]*',host) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*',user):raise RequestError('请填写有效的 SSH 服务器地址和用户名')
 return user+'@'+host

def ssh_prefix(remote, *, password_login=False):
 argv=['ssh','-T','-o','StrictHostKeyChecking=yes','-o','ClearAllForwardings=yes',
       '-o','ConnectTimeout=7','-o','ServerAliveInterval=3','-o','ServerAliveCountMax=2']
 if password_login:
  argv+=['-o','BatchMode=no','-o','PreferredAuthentications=password','-o','NumberOfPasswordPrompts=1']
 else:
  argv+=['-o','BatchMode=yes']
 return argv+['-p',str(positive(remote.get('port',22),'SSH端口',maximum=65535)),ssh_target(remote)]

def training_argv(data,python,root=ROOT,dataset=None):
 policy=data.get('policy','ACT')
 if policy not in {'ACT','π0.5'}:raise RequestError('不支持的策略')
 params=data.get('params',{});output=absolute(data.get('output',''));dataset=absolute(dataset or data.get('dataset',''))
 argv=[str(python),'-u',str(Path(root)/'ModelTrain'/('train_act.py' if policy=='ACT' else 'train_pi0.5.py')),'--dataset-root',str(dataset),'--output-dir',str(output),'--job-name',str(data.get('job','xtrainer')).strip()]
 if not argv[-1]:raise RequestError('实验名称不能为空')
 for key,flag in [('batch','batch-size'),('steps','steps'),('workers','num-workers'),('chunk','chunk-size'),('save','save-freq'),('log','log-freq')]:
  argv+=['--'+flag,str(positive(params.get(key),'训练参数 '+key,zero=key=='workers'))]
 if policy=='π0.5':argv+=['--pretrained-path',str(absolute(data.get('pretrained','')))]
 return argv

def remote_training(data, *, password_login=False):
 remote=data.get('remote',{});root=absolute(remote.get('root',''));python=absolute(remote.get('python',''));dataset=absolute(remote.get('path',''))
 argv=training_argv(data,python,root,dataset)
 payload=base64.b64encode(json.dumps({'argv':argv,'cwd':str(root)}).encode()).decode()
 return ssh_prefix(remote,password_login=password_login)+[shlex.join([str(python),'-u','-c',REMOTE_RUNNER,payload])]

def remote_check(data, *, password_login=False):
 remote=data.get('remote',{})
 python=str(absolute(remote['python'])) if remote.get('python') else 'python3'
 root=str(absolute(remote['root'])) if remote.get('root') else ''
 dataset=str(absolute(remote['path'])) if remote.get('path') else ''
 code='''
import json
from pathlib import Path
import sys

root,dataset=sys.argv[1:]
if root and not Path(root,"ModelTrain/train_act.py").is_file():
 sys.exit("远程项目目录缺少 ModelTrain/train_act.py")
if dataset and not Path(dataset,"meta/info.json").is_file():
 sys.exit("远程数据集目录缺少 meta/info.json")
print("@xtrainer:"+json.dumps({"event":"result","data":{"python":sys.executable,"dataset":dataset,"ok":True}}),flush=True)
print("@xtrainer:"+json.dumps({"event":"remote_exit","data":{"code":0}}),flush=True)
'''
 return ssh_prefix(remote,password_login=password_login)+[shlex.join([python,'-c',code,root,dataset])]

def conversion_argv(data,python,taskfile=None):
 source=absolute(data.get('source',''),exists=True);dest=absolute(data.get('destination',''))
 if dest.exists():raise RequestError('输出目录已存在，请指定新目录，避免覆盖数据')
 if source==dest or source in dest.parents or dest in source.parents:raise RequestError('输入与输出目录不能互相包含')
 argv=[str(python),'-u',str(ROOT/'data_collection/convert_xtrainer_lerobot_v3.py'),'--input',str(source),'--output',str(dest),'--fps',str(positive(data.get('fps',25),'FPS',maximum=120)),'--action-mode',data.get('actionMode','abs')]
 if argv[-1] not in {'abs','delta'}:raise RequestError('无效动作表示')
 if data.get('actionMode')=='delta':argv+=['--gripper-indices','6,13']
 if data.get('taskMode')=='multi':
  rows=data.get('tasks',[])
  if not rows:raise RequestError('请添加任务分配')
  labels={};text=[]
  for i,row in enumerate(rows):
   prompt=str(row.get('prompt','')).strip();match=re.fullmatch(r'\s*(\d+)\s*(?:[-–~]\s*(\d+))?\s*',str(row.get('range','')))
   if not prompt or not match:raise RequestError('任务提示词不能为空，范围格式为 0–29')
   a,b=int(match[1]),int(match[2] or match[1])
   if b<a or b-a>100000:raise RequestError('无效轨迹范围')
   for number in range(a,b+1):
    if number in labels:raise RequestError('轨迹范围重叠')
    labels[number]=i
   text.append(json.dumps({'task_index':i,'task':prompt},ensure_ascii=False))
  count=sum(1 for p in source.iterdir() if p.is_dir() and not p.name.startswith('.') and (p/'observation').is_dir())
  if set(labels)!=set(range(count)):raise RequestError(f'多任务范围必须完整覆盖 0 到 {count-1}')
  mapping=','.join(f'{number}-{labels[number]}' for number in range(count));text.append(json.dumps({'episode_task_index':mapping}))
  Path(taskfile).write_text('\n'.join(text)+'\n');argv+=['--tasks-jsonl',str(taskfile)]
 else:
  prompt=str(data.get('prompt','')).strip()
  if not prompt:raise RequestError('任务提示词不能为空')
  argv+=['--prompt',prompt]
 return argv
