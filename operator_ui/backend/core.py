"""Local task lifecycle and dataset operations; no hardware imports in the web process."""
from __future__ import annotations
import configparser
import base64
import sys
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time
import uuid
from collections import deque

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / 'operator_ui'
sys.path.insert(0,str(ROOT))
from scripts.episode_guard import episode_is_recording,finalized_episode,RecordingInProgress
ACTIVE = {'starting', 'running', 'paused', 'stopping'}
COLLECTION_PROTECTION_REASONS = {
 '[Warn]:The left robot speed of the TCP is moving too fast!': '左臂末端速度保护',
 '[Warn]:The right robot speed of the TCP is moving too fast!': '右臂末端速度保护',
 '[Warn]:The left arm is out of the safe zone!': '左臂工作范围保护',
 '[Warn]:The right arm is out of the safe zone!': '右臂工作范围保护',
 '[Warn]:The J3 joints of the robotic arm are out of the safe position!': 'J3 关节位置保护',
}
COLLECTION_CAMERA_ERRORS = {
 f'AssertionError: Error: please check the {key} camera!': label+'采集断帧，采集已停止'
 for key,label in [('top','顶部相机'),('left','左腕相机'),('right','右腕相机')]
}
DEFAULTS = {
 'hardware_python': '/home/dobot/miniconda3/envs/dobot_xtrainer/bin/python',
 'training_python': '/home/dobot/miniconda3/envs/lerobot/bin/python',
 'collection_root': '/home/dobot/datasets/dataset_test/collect_data',
 'dataset_root': '/home/dobot/robot_ws/datasets/xtrainer_lerobot_test',
 'checkpoint': '/home/dobot/dobot_xtrainer/outpus/last/pretrained_model',
 'state_center': str(ROOT / 'Run_Inference/act_start_pose.json'),
}
class RequestError(ValueError): pass

def absolute(value, *, exists=False):
 p=Path(str(value)).expanduser()
 if not p.is_absolute(): raise RequestError('请填写绝对路径')
 p=p.resolve()
 if exists and not p.exists(): raise RequestError(f'路径不存在：{p}')
 return p

def conda_environment(value, label):
 environment=absolute(value,exists=True)
 python=environment/'bin/python'
 if not python.is_file() or not os.access(python,os.X_OK):
  raise RequestError(f'{label}目录应包含可执行的 bin/python')
 return str(environment),str(python)

def positive(value, name, zero=False, maximum=100000000):
 try: n=int(value)
 except (TypeError,ValueError): raise RequestError(f'{name} 必须为整数')
 if str(value).strip()!=str(n) or not (0 if zero else 1)<=n<=maximum: raise RequestError(f'{name} 超出允许范围')
 return n

def read_json(path, default=None):
 try: return json.loads(Path(path).read_text())
 except (OSError,ValueError): return default

def atomic_json(path, value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
 temp.write_text(json.dumps(value,ensure_ascii=False,indent=2));temp.replace(path)

def raw_root(value):
 p=absolute(value)
 # Both a dataset directory and its collect_data directory are accepted.
 return p/'collect_data' if (p/'collect_data').is_dir() else p

def episodes(value):
 root=raw_root(value)
 result=[]
 if root.is_dir():
  for p in sorted(root.iterdir(),reverse=True):
   if p.is_symlink() or not p.is_dir() or p.name.startswith('.') or not (p/'observation').is_dir(): continue
   files=list((p/'observation').glob('*.pkl'))
   meta=read_json(p/'episode.json',{})
   recording=episode_is_recording(p)
   result.append({'id':p.name,'frames':len(files),'task':meta.get('task') or '未标注任务','date':time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(p.stat().st_mtime)),'status':'录制中' if recording else '已保存'})
 return {'root':str(root),'episodes':result,'count':len(result),'frames':sum(r['frames'] for r in result)}

def episode_dir(value, episode):
 root=raw_root(value)
 if not re.fullmatch(r'[A-Za-z0-9_-]+',str(episode)): raise RequestError('无效轨迹编号')
 p=root/episode
 if p.is_symlink() or not p.is_dir() or not (p/'observation').is_dir() or p.resolve().parent!=root: raise RequestError('轨迹不存在或不是原始轨迹目录')
 return p

def trash_episode(value, episode):
 p=episode_dir(value,episode)
 try:
  with finalized_episode(p):return _trash_episode(p,episode)
 except RecordingInProgress as exc:raise RequestError(str(exc)) from exc

def _trash_episode(p,episode):
 import shutil
 gio=shutil.which('gio')
 if not gio:raise RequestError('未安装系统回收站工具 gio；为避免永久删除，本次操作已取消')
 result=subprocess.run([gio,'trash','--',str(p)],capture_output=True,text=True,timeout=20)
 if result.returncode:raise RequestError('移入系统回收站失败：'+result.stderr.strip())
 return {'trashed':True,'id':episode}


class TaskManager:
 def __init__(self,runtime):
  self.runtime=Path(runtime);self.runtime.mkdir(parents=True,exist_ok=True)
  self.lock=threading.RLock();self.tasks={};self.logs=deque(maxlen=2000);self.sequence=0;self.closing=False
 def log(self,text,kind='system',level='INFO'):
  with self.lock:
   self.sequence+=1;self.logs.append({'id':self.sequence,'time':time.strftime('%H:%M:%S'),'kind':kind,'level':level,'text':str(text)[:6000]})
 def active(self,kind):
  with self.lock:return self.tasks.get(kind,{}).get('state') in ACTIVE
 def start(self,kind,argv,*,resources=(),payload=None,env=None,remote=False,on_exit=None):
  with self.lock:
   if self.closing:raise RequestError('服务正在关闭')
   if self.active(kind): raise RequestError('该任务已经运行')
   for item in self.tasks.values():
    if item['state'] in ACTIVE and set(resources)&set(item['resources']):raise RequestError(f"设备被 {item['kind']} 任务占用，请先停止该任务")
   token=uuid.uuid4().hex;directory=self.runtime/token;directory.mkdir()
   if payload is not None:atomic_json(directory/'request.json',payload)
   task={'id':token,'kind':kind,'state':'starting','resources':list(resources),'started':time.time(),'ended':None,'returncode':None,'result':None,'telemetry':{},'progress':0,'curve':[],'directory':str(directory),'remote':remote,'config':payload or {},'process':None,'command':argv}
   self.tasks[kind]=task
   childenv=os.environ.copy();childenv.update({'PYTHONUNBUFFERED':'1'});childenv.update(env or {})
   if Path(argv[0]).is_absolute():childenv['PATH']=str(Path(argv[0]).parent)+os.pathsep+childenv.get('PATH','')
   childenv['XTRAINER_UI_RUNTIME']=str(self.runtime);childenv['XTRAINER_UI_TASK']=str(directory);childenv['XTRAINER_UI_PARENT']=str(os.getpid())
   if remote:argv=[sys.executable,'-u',str(UI/'backend/remote_bridge.py'),base64.b64encode(json.dumps(argv).encode()).decode()]
   try:p=subprocess.Popen(argv,cwd=ROOT,env=childenv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1,start_new_session=True)
   except OSError as exc:
    task.update(state='failed',ended=time.time());raise RequestError(str(exc))
   task['process']=p;task['state']='running';self.log(f'任务已启动，PID {p.pid}',kind)
   threading.Thread(target=self._watch,args=(task,on_exit),daemon=True).start()
   return self.public(task)
 def _watch(self,task,on_exit):
  p=task['process'];kind=task['kind']
  remote_exit_code=None
  try:
   with (Path(task['directory'])/'task.log').open('w') as file:
    for line in p.stdout:
     file.write(line);file.flush();line=line.strip()
     if not line:continue
     if line.startswith('@xtrainer:'):
      try:
       event=json.loads(line[10:])
       with self.lock:
        if event.get('event')=='result':task['result']=event['data']
        elif event.get('event')=='remote_exit' and (kind=='remote_check' or task['remote']):
         reported=event['data'].get('code')
         if type(reported) is int:remote_exit_code=reported
        else:task['telemetry'].update(event.get('data',{}))
      except (ValueError,KeyError):self.log(line,kind,'ERROR')
     else:
      self.log(line,kind)
      with self.lock:
       if kind=='collection':
        if line in COLLECTION_PROTECTION_REASONS:
         task['telemetry'].setdefault('protection_reason',COLLECTION_PROTECTION_REASONS[line])
        elif line in COLLECTION_CAMERA_ERRORS:
         task['telemetry']['camera_stop_reason']=COLLECTION_CAMERA_ERRORS[line]
       if kind=='conversion' and '编码完成' in line:task['progress']=min(99,task['progress']+100/max(1,task.get('total_videos',3)))
       if kind=='training':
        step=re.search(r'\bstep[:=]\s*([\d,.]+)\s*([KM]?)',line,re.I);loss=re.search(r'\bloss[:=]\s*([\d.eE+-]+)',line)
        if step:
         number=float(step[1].replace(',',''))*{'':1,'K':1000,'M':1000000}[step[2].upper()];task['telemetry']['step']=int(number)
         task['progress']=min(99,number/max(1,task.get('target_steps',1))*100)
         if loss:task['curve']=(task['curve']+[{'step':number,'loss':float(loss[1])}])[-400:]
   code=p.wait()
   # Some SSH gateways deliver stdout but omit the channel exit status.
   if code==255 and remote_exit_code is not None:code=remote_exit_code
   with self.lock:
    task['returncode']=code;task['ended']=time.time()
    protected=kind=='collection' and task['telemetry'].get('protection_reason')
    task['state']='cancelled' if task['state']=='stopping' else ('failed' if code!=0 or protected else 'done')
    if task['state']=='done':task['progress']=100
   self.log(f"任务结束：{task['state']}，退出码 {code}",kind,'INFO' if code==0 else 'ERROR')
  except Exception as exc:
   self.log(str(exc),kind,'ERROR');task.update(state='failed',ended=time.time())
  finally:
   if p.stdout:p.stdout.close()
   if p.stdin:
    try:p.stdin.close()
    except (BrokenPipeError,OSError):pass
   if on_exit:
    try:on_exit()
    except Exception as exc:self.log(str(exc),kind,'ERROR')
 def public(self,task):return {k:v for k,v in task.items() if k not in {'process','command'}}
 def snapshot(self):
  with self.lock:return {key:self.public(value) for key,value in self.tasks.items()}
 def control(self,kind,op):
  with self.lock:
   task=self.tasks.get(kind)
   if not task or task['state'] not in ACTIVE:raise RequestError('任务未运行')
   p=task['process']
   if op in {'pause','resume'} and kind not in {'training','inference'}:raise RequestError('此任务仅支持停止；机器人任务不使用进程冻结暂停')
   if op=='pause' and task['state']!='running':raise RequestError('只有运行中的训练可以暂停')
   if op=='resume' and task['state']!='paused':raise RequestError('训练未暂停')
   if kind=='inference' and op in {'pause','resume'} and not task['telemetry'].get('step'):
    raise RequestError('初始化阶段请使用停止；模型开始执行后才能暂停')
   if op=='stop':task['state']='stopping'
   elif op=='pause':task['state']='paused'
   elif op=='resume':task['state']='running'
   else:raise RequestError('无效任务操作')
   if kind=='inference' and op in {'pause','resume'}:
    atomic_json(Path(task['directory'])/'control.json',{'op':op})
   elif task['remote']:
    try:p.stdin.write(json.dumps({'op':op})+'\n');p.stdin.flush()
    except (BrokenPipeError,OSError):pass
   else:
    try:
     if op=='stop':os.killpg(p.pid,signal.SIGCONT);os.killpg(p.pid,signal.SIGINT)
     else:os.killpg(p.pid,signal.SIGSTOP if op=='pause' else signal.SIGCONT)
    except ProcessLookupError:pass
   if op=='stop':threading.Thread(target=self._kill_later,args=(task,),daemon=True).start()
   return self.public(task)
 def _kill_later(self,task):
  p=task['process']
  try:p.wait(timeout=10)
  except subprocess.TimeoutExpired:
   try:os.killpg(p.pid,signal.SIGKILL)
   except ProcessLookupError:pass
 def shutdown(self):
  self.closing=True
  for kind in list(self.tasks):
   if self.active(kind):
    try:self.control(kind,'stop')
    except RequestError:pass
