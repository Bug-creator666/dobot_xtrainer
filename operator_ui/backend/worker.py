"""Hardware-dependent operations run only in the configured robot environment."""
import argparse
import configparser
import importlib.util
import json
import os
from pathlib import Path
import runpy
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(Path(__file__).resolve().parent)]
from frames import FrameSlot,SharedCamera,WebPreview
STOP=threading.Event()
OUTPUT_LOCK=threading.Lock()
CAMERA_NAMES={'top':'顶部相机','left':'左腕相机','right':'右腕相机'}

def emit(event,data):
 line='@xtrainer:'+json.dumps({'event':event,'data':data},ensure_ascii=False)+'\n'
 with OUTPUT_LOCK:
  sys.stdout.write(line)
  sys.stdout.flush()

def config():
 c=configparser.ConfigParser();c.read(ROOT/'dobot_config/dobot_settings.ini');return c

def camera_serials():
 settings=config()
 serials={name:settings.get('CAMERA',name,fallback='') for name in CAMERA_NAMES}
 if not all(serials.values()) or len(set(serials.values()))!=len(serials):
  raise ValueError('请在工作台设置填写三个不同的相机序列号')
 return serials

def dashboard(command):
 results={}
 for ip in ('192.168.5.1','192.168.5.2'):
  with socket.create_connection((ip,29999),timeout=3) as s:
   s.settimeout(3);s.sendall(command.encode());reply=b''
   while b';' not in reply and len(reply)<65536:
    chunk=s.recv(4096)
    if not chunk:break
    reply+=chunk
   results[ip]=reply.decode()
 return results

def camera_worker():
 import cv2
 import pyrealsense2 as rs
 from dobot_control.cameras.realsense_camera import RealSenseCamera
 serials=camera_serials()
 context=rs.context()
 detection_lock=threading.Lock()
 detected=set()
 next_detection=0

 def is_detected(serial):
  nonlocal detected,next_detection
  with detection_lock:
   if time.monotonic()>=next_detection:
    try:
     detected={device.get_info(rs.camera_info.serial_number) for device in context.query_devices()
               if device.supports(rs.camera_info.serial_number)}
    except RuntimeError:
     detected=set(serials.values())
    next_detection=time.monotonic()+1
   return serial in detected

 directory=Path(os.environ['XTRAINER_UI_FRAMES']);directory.mkdir(exist_ok=True)
 web_preview=WebPreview(directory)
 threads=[]
 pending={}
 preview_lock=threading.Lock()
 preview_available=threading.Event()

 def render_previews():
  last_jpeg_at={}
  while not STOP.is_set():
   if not preview_available.wait(.2):continue
   with preview_lock:
    frames=list(pending.items());pending.clear();preview_available.clear()
   for name,(rgb,flip,captured_at) in frames:
    if STOP.is_set():return
    if not web_preview.show_img:continue
    try:
     preview=cv2.rotate(rgb,cv2.ROTATE_180) if flip else rgb
     ok,jpeg=cv2.imencode('.jpg',preview[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,75])
     if not ok:raise RuntimeError('JPEG 编码失败')
     path=directory/(name+'.jpg');temp=path.with_suffix('.tmp');temp.write_bytes(jpeg.tobytes());temp.replace(path)
    except (OSError,RuntimeError,cv2.error) as exc:
     emit('camera_preview',{'preview_'+name:{'state':'failed','error':str(exc),'time':last_jpeg_at.get(name,0)}})
    else:
     last_jpeg_at[name]=captured_at
     emit('camera_preview',{'preview_'+name:{'state':'ready','time':captured_at}})

 def capture(name,serial,flip):
  slot=None;last_failure=None

  def report_failure(state,error):
   nonlocal last_failure
   if (state,error)!=last_failure:
    emit('camera',{'camera_'+name:{'state':state,'serial':serial,'error':error}})
    last_failure=(state,error)

  try:
   while not STOP.is_set():
    if not is_detected(serial):
     report_failure('failed',f'未检测到{CAMERA_NAMES[name]}，请检查 USB 连接')
     STOP.wait(1)
     continue
    cam=None;last_preview=last_status=0
    try:
     cam=RealSenseCamera(device_id=serial,flip=False,verbose=False)
     if slot is None:slot=FrameSlot(directory/(serial+'.rgb'),write=True)
     while not STOP.is_set():
      rgb,_=cam.read(timeout_ms=2000);slot.put(rgb)
      now=time.monotonic()
      if now-last_status>=.25 or last_failure:
       emit('camera',{'camera_'+name:{'state':'ready','serial':serial,'time':time.time()}})
       last_status=now;last_failure=None
      if now-last_preview>=.1 and web_preview.show_img:
       preview_rgb=rgb.copy()
       with preview_lock:
        pending[name]=(preview_rgb,flip,time.time());preview_available.set()
       last_preview=now
    except (OSError,RuntimeError,ValueError,cv2.error) as exc:
     if slot:slot.invalidate()
     if not STOP.is_set():report_failure('reconnecting',str(exc))
    finally:
     if cam:
      try:cam._pipeline.stop()
      except Exception:pass
    STOP.wait(.25)
  finally:
   if slot:slot.close()
 preview_thread=threading.Thread(target=render_previews,daemon=True);preview_thread.start()
 for name,flip in [('top',True),('left',False),('right',True)]:
  thread=threading.Thread(target=capture,args=(name,serials[name],flip),daemon=True);thread.start();threads.append(thread)
 while not STOP.wait(.2):
  if all(not t.is_alive() for t in threads):raise RuntimeError('所有相机线程均已退出')
 for t in threads:t.join(timeout=3)
 preview_thread.join(timeout=1)

def load_script(name):
 path=ROOT/'data_collection'/name;spec=importlib.util.spec_from_file_location('ui_script',path);module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module);return module

def calibration_worker():
 m=load_script('2_get_offset.py');_,m.hands_dict=m.load_ini_data_hands();result={}
 for name,hand in m.hands_dict.items():
  offsets,gripper=m.get_config(name,hand);result[name]={'offsets':offsets,'gripper':gripper}
 emit('result',result)

def debug_worker():
 import numpy as np
 m=load_script('3_just_buttonA.py');_,hands=m.load_ini_data_hands()
 agent=m.BimanualAgent(m.DobotAgent('LEFT',hands['HAND_LEFT']),m.DobotAgent('RIGHT',hands['HAND_RIGHT']))
 agent.set_torque(2,True)
 last=np.zeros((2,3));pressed=[None,None];locked=[True,True]
 try:
  while not STOP.is_set():
   keys=np.asarray(agent.get_keys())
   if keys.shape!=(2,3):raise RuntimeError('主手按键读取失败')
   diff=keys-last
   for i in range(2):
    if diff[i,0]==-1:pressed[i]=time.monotonic()
    if diff[i,0]==1 and pressed[i] is not None:
     if time.monotonic()-pressed[i]<.5:locked[i]=not locked[i];agent.set_torque(i,locked[i])
     pressed[i]=None
   emit('debug',{'hand_locked':locked,'keys':keys.tolist(),'leader_joints':np.asarray(agent.act({})).tolist()});last=keys.copy();STOP.wait(.1)
 finally:
  for hand in (agent.agent_left,agent.agent_right):
   try:hand.set_torque(True);hand._robot._driver.close()
   except Exception:pass

def patch_cameras():
 import dobot_control.cameras.realsense_camera as module
 SharedCamera.directory=Path(os.environ['XTRAINER_UI_FRAMES']);module.RealSenseCamera=SharedCamera

def wait_for_collection_cameras(timeout=12):
 directory=Path(os.environ['XTRAINER_UI_FRAMES'])
 try:serials=camera_serials()
 except ValueError as exc:
  emit('collection',{'camera_stop_reason':str(exc)})
  raise
 started=time.monotonic()
 deadline=started+timeout
 while not STOP.is_set():
  missing=[]
  for name,serial in serials.items():
   slot=None
   try:
    slot=FrameSlot(directory/(serial+'.rgb'))
    stamp,_=slot.get()
    if stamp<started:missing.append(CAMERA_NAMES[name])
   except (OSError,ValueError,RuntimeError):
    missing.append(CAMERA_NAMES[name])
   finally:
    if slot:slot.close()
  if not missing and not STOP.is_set():return
  if time.monotonic()>=deadline and not STOP.is_set():
   reason='、'.join(missing)+'未收到新画面，请检查供电、连接和相机序列号'
   emit('collection',{'camera_stop_reason':reason})
   raise RuntimeError(reason)
  STOP.wait(.05)
 raise KeyboardInterrupt

def robot_service(kind,payload):
 # The server constructor enables arms and moves grippers. Only explicit task start calls this.
 port=int(payload.get('robot_port',6001))
 with socket.socket() as probe:
  if probe.connect_ex(('127.0.0.1',port))==0:raise RuntimeError('机器人服务端口已被占用，请先停止其他控制程序')
 path=ROOT/('data_collection/launch_nodes.py' if kind=='collection' else 'Run_Inference/launch_nodes_inference.py')
 p=subprocess.Popen([sys.executable,'-u',str(path),'--robot-port',str(port)],cwd=ROOT)
 emit('robot',{'robot_started':True})
 deadline=time.monotonic()+35
 while not STOP.is_set():
  if p.poll() is not None:raise RuntimeError(f'机器人服务启动失败：{p.returncode}')
  with socket.socket() as probe:
   if probe.connect_ex(('127.0.0.1',port))==0:return p
  if time.monotonic()>deadline:p.terminate();raise TimeoutError('机器人服务启动超时')
  STOP.wait(.2)
 p.terminate();raise KeyboardInterrupt

def control_worker(kind,payload):
 patch_cameras();server=None;agents=[]
 try:
  if kind=='collection':
   emit('collection',{'camera_check':'checking'})
   wait_for_collection_cameras()
   emit('collection',{'camera_check':'ready'})
  import dobot_control.robots.robot_node as node
  OriginalClient=node.ZMQClientRobot
  class LazyClient(OriginalClient):
   def __init__(self,*args,**kwargs):
    nonlocal server
    if server is None:
     if kind=='collection':wait_for_collection_cameras(timeout=2)
     server=robot_service(kind,payload)
    super().__init__(*args,**kwargs)
    import zmq
    self._socket.setsockopt(zmq.RCVTIMEO,5000);self._socket.setsockopt(zmq.SNDTIMEO,5000);self._socket.setsockopt(zmq.LINGER,0)
   def command_joint_state(self,*args,**kwargs):
    if STOP.is_set():raise KeyboardInterrupt
    return super().command_joint_state(*args,**kwargs)
  node.ZMQClientRobot=LazyClient
  if kind=='collection':
   m=load_script('run_control.py');m.STOP_EVENT=STOP
   OriginalAgent=m.DobotAgent
   def capture_agent(*args,**kwargs):
    agent=OriginalAgent(*args,**kwargs);agents.append(agent);return agent
   m.DobotAgent=capture_agent
   web_preview=WebPreview(SharedCamera.directory)
   root=Path(payload['root'])
   args=m.Args(show_img=web_preview.show_img,save_data_path=str(root.parent)+'/',
               project_name=root.name,task_prompt=payload.get('task',''),fps=int(payload['fps']))
   m.TARGET_LOOP_HZ=args.fps
   original=m.save_frame;last=[0]
   def save(folder,index,obs,action):
    original(folder,index,obs,action)
    episode=Path(folder).parent;meta=episode/'episode.json'
    if not meta.exists():meta.write_text(json.dumps({'task':args.task_prompt,'fps':args.fps},ensure_ascii=False))
    if time.monotonic()-last[0]>.25:emit('collection',{'recording':True,'episode':episode.name,'frames':index+1,'joints':obs['joint_positions'].tolist()});last[0]=time.monotonic()
   m.save_frame=save
   # The writer publishes completion after the final frame is closed, rather
   # than from the button thread while a frame may still be in flight.
   print('主手 A 键控制跟随，B 键开始/结束每条录制。',flush=True)
   emit('collection',{'recording':False,'ready':False,'show_img':args.show_img})
   m.main(args,web_preview=web_preview)
  else:
   from Run_Inference import run_inference_act as m
   sys.argv=[str(ROOT/'Run_Inference/run_inference_act.py'),'--checkpoint',payload['checkpoint'],'--device',payload.get('device','cuda'),'--fps',str(payload.get('fps',25)),'--steps','0','--action-mode',payload.get('actionMode','absolute'),'--no-show-img','--no-dry-run','--no-async-inference','--reset-to-start' if payload.get('initialPose') else '--no-reset-to-start','--state-center',payload['state_center']]
   m.main(m.parse_args())
 finally:
  for agent in agents:
   try:agent.set_torque(True);agent._robot._driver.close()
   except Exception as exc:print('主手清理：'+str(exc),flush=True)
  # Stop queued motion before releasing the worker-owned robot service.
  if server:
   try:emit('stop',{'reply':dashboard('ResetRobot()')})
   except Exception as exc:print(f'停止指令失败，请检查控制器：{exc}',flush=True)
   server.terminate()
   try:server.wait(timeout=5)
   except subprocess.TimeoutExpired:server.kill();server.wait()

def preflight(payload):
 import importlib.util
 kind=payload.get('policy','ACT');checkpoint=Path(payload['checkpoint']);cfg=json.loads((checkpoint/'config.json').read_text())
 if kind!='ACT':raise ValueError('π0.5 推理接口已保留，尚未接入')
 if cfg.get('type')!='act':raise ValueError('所选权重不是 ACT')
 for key in ['observation.state']:
  if cfg.get('input_features',{}).get(key,{}).get('shape')!=[14]:raise ValueError('模型状态必须是14维')
 if cfg.get('output_features',{}).get('action',{}).get('shape')!=[14]:raise ValueError('模型动作必须是14维')
 for name in ['model.safetensors','policy_preprocessor.json','policy_postprocessor.json']:
  if not (checkpoint/name).is_file():raise ValueError('模型文件缺失：'+name)
 if payload.get('device')=='cuda':
  import torch
  if not torch.cuda.is_available():raise RuntimeError('当前环境 CUDA 不可用')
 # Validate camera-key compatibility without loading weights or moving the robot.
 expected={'observation.images.top','observation.images.left_wrist','observation.images.right_wrist'}
 actual={k for k in cfg['input_features'] if k.startswith('observation.images.')}
 if actual!=expected:raise ValueError(f'模型相机特征不匹配：{sorted(actual)}')
 if payload.get('initialPose'):
  from Run_Inference.start_pose import load_start_pose
  load_start_pose(Path(payload['state_center']),checkpoint)
 replies=dashboard('GetAngle()')
 import re
 values=[]
 for ip,reply in replies.items():
  match=re.match(r'\s*0,\{([^{}]+)\}',reply)
  if not match:raise RuntimeError(f'{ip} 角度查询失败：{reply}')
  angles=[float(x) for x in match[1].split(',')]
  if len(angles)!=6:raise ValueError('关节读数不是6维')
  values+=angles
 emit('result',{'ok':True,'joints_deg':values,'policy':'ACT','message':'模型配置、相机特征、CUDA和双臂角度查询通过；未执行运动'})

def pose(payload):
 from Run_Inference.start_pose import load_start_pose
 import re
 import numpy as np
 goal,record=load_start_pose(Path(payload['state_center']),Path(payload['checkpoint']));replies=dashboard('GetAngle()');rows=[]
 for i,(ip,reply) in enumerate(replies.items()):
  match=re.match(r'\s*0,\{([^{}]+)\}',reply)
  if not match:raise RuntimeError('GetAngle 查询失败：'+reply)
  current=[float(x) for x in match[1].split(',')];target=np.rad2deg(goal[i*7:i*7+6]).tolist()
  if len(current)!=6:raise ValueError('无效角度反馈')
  rows.append({'arm':'左臂' if i==0 else '右臂','current':current,'target':target,'delta':[b-a for a,b in zip(current,target)]})
 emit('result',{'episode':record.get('episode'),'rows':rows,'note':'只查询角度，未发送运动指令；不代表路径已验证'})

def main():
 parser=argparse.ArgumentParser();parser.add_argument('kind');parser.add_argument('--payload',type=Path);args=parser.parse_args();payload=json.loads(args.payload.read_text()) if args.payload else {}
 for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:STOP.set() if args.kind in {'cameras','debug','collection'} else (_ for _ in ()).throw(KeyboardInterrupt()))
 parent=int(os.environ.get("XTRAINER_UI_PARENT",os.getppid()))
 def watch_parent():
  while not STOP.wait(.5):
   if os.getppid()!=parent:
    os.kill(os.getpid(),signal.SIGINT);return
 threading.Thread(target=watch_parent,daemon=True).start()
 if args.kind=='cameras':camera_worker()
 elif args.kind=='scan':
  path=ROOT/'dobot_config/dobot_settings.ini';original=path.read_bytes();mode=path.stat().st_mode&0o777
  backup=Path(os.environ['XTRAINER_UI_TASK'])/'dobot_settings.before.ini';backup.write_bytes(original);backup.chmod(0o600)
  try:runpy.run_path(str(ROOT/'data_collection/1_find_port.py'),run_name='__main__')
  except BaseException:
   temp=path.with_suffix('.ini.restore');temp.write_bytes(original);temp.chmod(mode);temp.replace(path);raise
 elif args.kind=='calibration':calibration_worker()
 elif args.kind=='debug':debug_worker()
 elif args.kind=='preflight':preflight(payload)
 elif args.kind=='pose':pose(payload)
 elif args.kind=='replay_inspect':
  from scripts.replay_trajectory import load_trajectory
  from Run_Inference.start_pose import ARM_INDICES,GRIPPER_INDICES
  import numpy as np
  trajectory=load_trajectory(Path(payload['episode']),payload.get('source','state'),payload.get('fps'))
  emit('result',{'episode':str(trajectory.path),'frames':len(trajectory.targets),'fps':trajectory.fps,'duration':len(trajectory.targets)/trajectory.fps,'source':trajectory.source,'fps_source':trajectory.fps_source,'first_joints_deg':np.rad2deg(trajectory.targets[0][ARM_INDICES]).tolist(),'first_grippers':trajectory.targets[0][GRIPPER_INDICES].tolist()})
 elif args.kind in {'collection','inference'}:control_worker(args.kind,payload)
 else:raise ValueError('Unknown worker')
if __name__=='__main__':
 try:main()
 except KeyboardInterrupt:print('任务已停止。',flush=True)
 except Exception:traceback.print_exc();sys.exit(1)
