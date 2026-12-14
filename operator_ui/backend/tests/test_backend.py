import ast
import configparser
import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import ANY,patch

BACKEND=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BACKEND))
import core
import commands
from server import Application
from scripts.episode_guard import EpisodeWriter
from native_preview import NativeWindowManager
from data_collection.convert_xtrainer_lerobot_v3 import ConversionProgress,VIDEO_KEYS


class BackendTests(unittest.TestCase):
 def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
 def tearDown(self):self.temp.cleanup()
 def episode(self,name='202612070001'):
  p=self.root/'data'/name;(p/'observation').mkdir(parents=True)
  for i in range(3):(p/'observation'/f'{i}.pkl').write_bytes(b'test')
  return p
 def wait(self,m,kind):
  deadline=time.monotonic()+5
  while m.active(kind) and time.monotonic()<deadline:time.sleep(.02)
  self.assertFalse(m.active(kind));return m.snapshot()[kind]
 def test_dataset_summary_and_hidden_dirs(self):
  episode=self.episode()
  (episode/'episode.json').write_text(json.dumps({'task':''}))
  (episode.parent/'.trash/old').mkdir(parents=True)
  summary=core.episodes(episode.parent)
  self.assertEqual((summary['count'],summary['frames']),(1,3))
  self.assertEqual(summary['episodes'][0]['task'],'未标注任务')
 def test_traversal_and_symlink_rejected(self):
  p=self.episode();(p.parent/'link').symlink_to(p,target_is_directory=True)
  for key in ['../data','link','missing']:
   with self.assertRaises(core.RequestError):core.episode_dir(p.parent,key)
 def test_recycle_uses_gio_no_permanent_delete(self):
  p=self.episode()
  with patch('subprocess.run') as run:
   run.return_value.returncode=0;core.trash_episode(p.parent,p.name);argv=run.call_args[0][0]
   self.assertEqual(argv[1:3],['trash','--']);self.assertEqual(argv[-1],str(p));self.assertTrue(p.is_dir())
 def test_missing_trash_tool_does_not_delete(self):
  p=self.episode()
  with patch('shutil.which',return_value=None):
   with self.assertRaises(core.RequestError):core.trash_episode(p.parent,p.name)
  self.assertTrue(p.is_dir())
 def test_multi_task_overlap_rejected(self):
  p=self.episode();data={'source':str(p.parent),'destination':str(self.root/'out'),'taskMode':'multi','tasks':[{'range':'0','prompt':'a'},{'range':'0','prompt':'b'}]}
  with self.assertRaises(core.RequestError):commands.conversion_argv(data,sys.executable,self.root/'tasks.jsonl')
 def test_conversion_counts_only_complete_trajectories_out_of_order(self):
  progress=ConversionProgress([Path('first'),Path('second')])
  for key in VIDEO_KEYS[:2]:self.assertEqual(progress.video_done(1,key)['completed_episodes'],0)
  complete=progress.video_done(1,VIDEO_KEYS[2]);self.assertEqual((complete['completed_episodes'],complete['encoded_videos']),(1,3))
  duplicate=progress.video_done(1,VIDEO_KEYS[2]);self.assertEqual((duplicate['completed_episodes'],duplicate['encoded_videos']),(1,3))
  for key in VIDEO_KEYS[:2]:self.assertEqual(progress.video_done(0,key)['completed_episodes'],1)
  complete=progress.video_done(0,VIDEO_KEYS[2]);self.assertEqual((complete['completed_episodes'],complete['total_episodes']),(2,2))
 def test_conversion_reading_and_finalizing_emit_real_counts(self):
  progress=ConversionProgress([Path('episode')])
  with patch.dict(os.environ,{'XTRAINER_UI_TASK':'test'}),patch('builtins.print') as output:
   progress.read(0);event=json.loads(output.call_args.args[0][10:])
   self.assertEqual(event['event'],'conversion');self.assertEqual(event['data']['read_episodes'],1);self.assertEqual(event['data']['completed_episodes'],0)
   for key in VIDEO_KEYS:progress.video_done(0,key)
   data=progress.emit('finalizing');self.assertEqual((data['phase'],data['completed_episodes'],data['total_episodes']),('finalizing',1,1))

 def test_multi_task_coverage_and_literal_prompt(self):
  p=self.episode();data={'source':str(p.parent),'destination':str(self.root/'out'),'taskMode':'multi','tasks':[{'range':'0','prompt':'$(touch x); `id`'}]};argv=commands.conversion_argv(data,sys.executable,self.root/'tasks.jsonl');self.assertIn('--tasks-jsonl',argv);self.assertIn('$(touch x)',(self.root/'tasks.jsonl').read_text())
 def test_multi_task_missing_coverage_rejected(self):
  p=self.episode();data={'source':str(p.parent),'destination':str(self.root/'out'),'taskMode':'multi','tasks':[{'range':'1','prompt':'a'}]}
  with self.assertRaises(core.RequestError):commands.conversion_argv(data,sys.executable,self.root/'tasks.jsonl')
 def test_training_parameter_validation(self):
  data={'dataset':str(self.root),'output':str(self.root/'out'),'policy':'ACT','params':dict(batch=16,steps=2,workers=0,chunk=50,save=1,log=1),'job':'run 1'}
  argv=commands.training_argv(data,sys.executable);self.assertEqual(argv[argv.index('--job-name')+1],'run 1');data['params']['steps']=-1
  with self.assertRaises(core.RequestError):commands.training_argv(data,sys.executable)
 def test_remote_host_rejects_options_and_shell(self):
  for host in ['-oProxyCommand=x','x;id','$(id)']:
   with self.assertRaises(core.RequestError):commands.ssh_target({'host':host,'user':'user'})
 def test_task_resources_results_and_cleanup(self):
  m=core.TaskManager(self.root/'run')
  try:
   m.start('scan',[sys.executable,'-u','-c','import time;time.sleep(60)'],resources=['serial'])
   with self.assertRaises(core.RequestError):m.start('debug',[sys.executable,'-c','pass'],resources=['serial'])
   m.control('scan','stop');self.assertEqual(self.wait(m,'scan')['state'],'cancelled')
   m.start('result',[sys.executable,'-u','-c','print(\'@xtrainer:{"event":"result","data":{"ok":true}}\')']);self.assertTrue(self.wait(m,'result')['result']['ok'])
  finally:m.shutdown()
 def test_training_pause_resume_and_stop(self):
  m=core.TaskManager(self.root/'run')
  try:
   m.start('training',[sys.executable,'-u','-c','import time;print("step:10 loss:0.2",flush=True);time.sleep(60)'])
   deadline=time.monotonic()+3
   while not m.tasks['training']['curve'] and time.monotonic()<deadline:time.sleep(.02)
   m.control('training','pause');self.assertEqual(m.snapshot()['training']['state'],'paused');m.control('training','resume');m.control('training','stop');self.assertEqual(self.wait(m,'training')['state'],'cancelled');self.assertEqual(m.snapshot()['training']['curve'][0]['loss'],.2)
  finally:m.shutdown()
 def test_inference_pause_uses_control_file_not_sigstop(self):
  m=core.TaskManager(self.root/'run')
  try:
   task=m.start('inference',[sys.executable,'-u','-c','import time;print(\'@xtrainer:{"event":"inference","data":{"step":1}}\',flush=True);time.sleep(60)'])
   deadline=time.monotonic()+3
   while not m.tasks['inference']['telemetry'] and time.monotonic()<deadline:time.sleep(.02)
   m.control('inference','pause');self.assertEqual(json.loads((Path(task['directory'])/'control.json').read_text()),{'op':'pause'});m.control('inference','resume');m.control('inference','stop');self.wait(m,'inference')
  finally:m.shutdown()
 def test_pi05_inference_reserved(self):
  app=Application(self.root/'app')
  with self.assertRaisesRegex(core.RequestError,'尚未接入'):app.action('/api/inference/start',{'policy':'π0.5'})
  self.assertEqual(app.manager.tasks,{})
 def test_shared_rgb_slot_preserves_color_and_flip(self):
  import numpy as np
  from frames import FrameSlot,SharedCamera
  path=self.root/'123.rgb';writer=FrameSlot(path,write=True)
  rgb=np.zeros((480,640,3),dtype=np.uint8);rgb[0,0]=[255,10,20];writer.put(rgb)
  SharedCamera.directory=self.root;camera=SharedCamera('123',flip=True)
  try:
   image,depth=camera.read();self.assertEqual(image[-1,-1].tolist(),[255,10,20]);self.assertEqual(depth.shape,(480,640,1))
   writer.invalidate()
   with self.assertRaisesRegex(RuntimeError,'已过期'):camera.read()
   writer.put(rgb)
   image,_=camera.read();self.assertEqual(image[-1,-1].tolist(),[255,10,20])
  finally:camera.stop();camera.slot.close();writer.close()
 def test_preview_reports_missing_camera_and_reopens_a_stalled_stream(self):
  import numpy as np
  import worker
  serials={'top':'1001','left':'1002','right':'1003'}
  connected=[serials['top'],serials['right']]
  devices=[SimpleNamespace(supports=lambda _:True,get_info=lambda _,serial=serial:serial) for serial in connected]
  sdk=SimpleNamespace(context=lambda:SimpleNamespace(query_devices=lambda:devices),
                      camera_info=SimpleNamespace(serial_number='serial'))
  rgb=np.zeros((480,640,3),dtype=np.uint8)
  opened=[]
  def open_camera(device_id,flip,verbose):
   self.assertFalse(verbose)
   opened.append(device_id)
   stalls=device_id==serials['right'] and opened.count(device_id)==1
   yielded=False
   def read(*,timeout_ms):
    nonlocal yielded
    if yielded and stalls:raise RuntimeError('取帧超时')
    yielded=True
    return rgb,None
   return SimpleNamespace(read=read,_pipeline=SimpleNamespace(stop=lambda:None))
  camera_module=SimpleNamespace(RealSenseCamera=open_camera)
  stop=threading.Event()
  events={}
  right_states=[]
  def emit(event,data):
   events.update(data)
   if 'camera_right' in data:right_states.append(data['camera_right']['state'])
   if {'camera_left','camera_top'}<=events.keys() and right_states[-3:]==['ready','reconnecting','ready']:
    stop.set()
  deadline=threading.Timer(2,stop.set)
  try:
   deadline.start()
   with patch.dict(sys.modules,{'pyrealsense2':sdk,'dobot_control.cameras.realsense_camera':camera_module}),patch.dict(os.environ,{'XTRAINER_UI_FRAMES':str(self.root)}),patch.object(worker,'camera_serials',return_value=serials),patch.object(worker,'emit',side_effect=emit),patch.object(worker,'STOP',stop):
    worker.camera_worker()
  finally:deadline.cancel()
  self.assertCountEqual(opened,connected+[serials['right']])
  self.assertEqual(right_states[:3],['ready','reconnecting','ready'])
  self.assertEqual(events['camera_left']['state'],'failed')
  self.assertEqual(events['camera_top']['state'],'ready')
  self.assertEqual(events['camera_right']['state'],'ready')
 def test_remote_runner_eof_stops_its_child(self):
  import base64
  pidfile=self.root/'child.pid'
  payload=base64.b64encode(json.dumps({'cwd':str(self.root),'argv':[sys.executable,'-u','-c',f'from pathlib import Path;import os,time;Path({str(pidfile)!r}).write_text(str(os.getpid()));time.sleep(60)']}).encode()).decode()
  p=subprocess.Popen([sys.executable,'-u','-c',commands.REMOTE_RUNNER,payload],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  child=None
  try:
   deadline=time.monotonic()+3
   while not pidfile.exists() and time.monotonic()<deadline:time.sleep(.01)
   child=int(pidfile.read_text());p.stdin.close();p.wait(timeout=7)
   with self.assertRaises(ProcessLookupError):os.kill(child,0)
  finally:
   if p.poll() is None:p.kill();p.wait()
   if child:
    try:os.killpg(child,signal.SIGKILL)
    except ProcessLookupError:pass
 def test_inference_pause_resume_discards_old_queue(self):
  import numpy as np
  from collections import deque
  from argparse import Namespace
  sys.path.insert(0,str(core.ROOT))
  from Run_Inference import run_inference_act as m
  control=self.root/'control.json';core.atomic_json(control,{'op':'pause'})
  class Policy:
   def __init__(self):self._action_queue=deque([1]);self.resets=0
   def reset(self):self.resets+=1;self._action_queue.clear()
  class Predictor:
   def __init__(self):self.policy=Policy();self.last_prediction_ms=0
   def select_action(self,snapshot):return np.zeros(14,dtype=np.float32)
  class Env:
   calls=0
   def get_obs(self):return {'joint_positions':np.zeros(14,dtype=np.float32)}
   def step(self,*args):self.calls+=1;return self.get_obs()
  env=Env();predictor=Predictor();values={**m.INFERENCE_CONFIG,'async_inference':False,'steps':3,'fps':200,'show_img':False,'log_every':100}
  def resume():
   time.sleep(.06);self.assertEqual(env.calls,0);core.atomic_json(control,{'op':'resume'})
  t=threading.Thread(target=resume);t.start()
  with patch.dict(os.environ,{'XTRAINER_UI_TASK':str(self.root)}):m.run_control_loop(Namespace(**values),Namespace(temporal_ensemble_coeff=None,chunk_size=2),predictor,env,{},m.ModelStateInput(np.zeros(14),np.ones(14)),np.zeros(14),threading.Event())
  t.join();self.assertEqual(predictor.policy.resets,1);self.assertEqual(env.calls,3)
 def test_startup_does_not_open_hardware(self):
  app=Application(self.root/'app');self.assertEqual(app.manager.snapshot(),{});self.assertTrue(all(v['state']=='idle' for v in app.camera_status().values()))
 def test_inference_requires_live_three_cameras(self):
  app=Application(self.root/'app')
  with self.assertRaisesRegex(core.RequestError,'三路'):app.action('/api/inference/check',{'checkpoint':str(self.root)})
  self.assertEqual(app.manager.tasks,{})
 def test_collection_accepts_optional_task_prompt(self):
  app=Application(self.root/'app')
  root=self.root/'dataset'
  try:
   with patch.object(app,'start_camera_stream'),patch.object(app,'worker') as worker:
    for prompt,expected in [({},''),({'task':'   '},''),({'task':'  测试任务  '},'测试任务')]:
     app.action('/api/collection/start',{'root':str(root),'fps':25,**prompt})
     worker.assert_called_with('collection',{'root':str(root),'fps':25,'task':expected},resources=['robot','serial'],on_exit=ANY)
  finally:app.frames_dir.rmdir()
 def test_collection_uses_raw_camera_health_not_jpeg_preview(self):
  app=Application(self.root/'app');now=time.time()
  telemetry={f'camera_{name}':{'state':'ready','time':now} for name in ('top','left','right')}
  telemetry['preview_top']={'state':'failed','time':now,'error':'JPEG failed'}
  app.manager.tasks['cameras']={'state':'running','telemetry':telemetry}
  app.require_cameras()
  self.assertFalse(app.camera_status()['top']['preview_ready'])
  telemetry['camera_top']['time']=now-3
  self.assertEqual(app.camera_status()['top']['state'],'reconnecting')
  with self.assertRaisesRegex(core.RequestError,'顶部相机'):app.require_cameras()
 def test_preview_holds_only_frames_from_current_preview_session(self):
  app=Application(self.root/'app')
  try:
   app.preview_file.touch()
   now=time.time()
   camera={'state':'reconnecting','error':'取帧超时'}
   jpeg={'state':'ready','time':now}
   app.manager.tasks['cameras']={'state':'running','telemetry':{'camera_left':camera,'preview_left':jpeg}}
   status=app.camera_status()['left']
   self.assertTrue(status['preview_stale'])
   self.assertFalse(status['preview_ready'])
   camera.update(state='failed',error='USB 设备未接入')
   self.assertFalse(app.camera_status()['left']['preview_stale'])
   camera.update(state='reconnecting')
   jpeg['time']=now-10
   self.assertFalse(app.camera_status()['left']['preview_stale'])
  finally:
   app.preview_file.unlink(missing_ok=True)
   app.frames_dir.rmdir()
 def test_web_preview_updates_show_img_without_opening_opencv(self):
  from data_collection import run_control
  from frames import WebPreview
  app=Application(self.root/'app')
  preview=WebPreview(app.frames_dir)
  app.manager.tasks['cameras']={'state':'running','telemetry':{}}
  app.manager.tasks['collection']={'state':'running','telemetry':{}}
  try:
   with patch.object(run_control.cv2,'imshow') as display,patch.object(run_control.cv2,'waitKey') as wait:
    app.action('/api/cameras/start',{})
    args=run_control.Args(show_img=preview.show_img)
    self.assertTrue(args.show_img)
    for route,enabled in [('stop',False),('start',True),('start',True),('stop',False)]:
     app.action('/api/cameras/'+route,{})
     run_control.update_preview(args,preview,None)
     self.assertIs(args.show_img,enabled)
     self.assertIs(preview.show_img,enabled)
    display.assert_not_called()
    wait.assert_not_called()
  finally:
   app.preview_file.unlink(missing_ok=True)
   app.frames_dir.rmdir()
 def test_direct_collection_displays_one_triplet_by_default(self):
  import numpy as np
  from data_collection import run_control
  views=[np.full((480,640,3),value,np.uint8) for value in (10,20,30)]
  canvas=np.empty((480,1920,3),np.uint8)
  with patch.object(run_control,'img_list',views),patch.object(run_control.cv2,'imshow') as display,patch.object(run_control.cv2,'waitKey') as wait:
   run_control.update_preview(run_control.Args(),None,canvas)
   run_control.update_preview(run_control.Args(show_img=False),None,None)
   display.assert_called_once_with('0',canvas)
   wait.assert_called_once_with(1)
  np.testing.assert_array_equal(canvas,np.concatenate(views,axis=1))
 def test_collection_owns_camera_stream_with_preview_closed(self):
  app=Application(self.root/'app')
  def fake_worker(kind,payload=None,resources=(),on_exit=None):
   return app.manager.start(kind,[sys.executable,'-c','import time; time.sleep(30)'],
                            payload=payload,resources=resources,on_exit=on_exit)
  try:
   with patch.object(app,'worker',side_effect=fake_worker) as worker:
    app.action('/api/collection/start',{'root':str(self.root/'dataset'),'fps':25})
    self.assertTrue(app.manager.active('cameras'))
    self.assertFalse(app.preview_file.exists())
    app.action('/api/cameras/start',{})
    self.assertTrue(app.preview_file.exists())
    app.action('/api/cameras/stop',{})
    self.assertFalse(app.preview_file.exists())
    self.assertTrue(app.manager.active('cameras'))
    self.assertTrue(app.manager.active('collection'))
    self.assertEqual([c.args[0] for c in worker.call_args_list],['cameras','collection'])
    app.action('/api/tasks/control',{'kind':'collection','op':'stop'})
    self.assertEqual(self.wait(app.manager,'collection')['state'],'cancelled')
    self.assertEqual(self.wait(app.manager,'cameras')['state'],'cancelled')
  finally:
   app.manager.shutdown()
   app.preview_file.unlink(missing_ok=True)
   app.frames_dir.rmdir()
 def test_collection_checks_for_new_frames_before_starting_robot(self):
  import numpy as np
  import worker
  settings=configparser.ConfigParser()
  settings['CAMERA']={'top':'1001','left':'1002','right':'1003'}
  rgb=np.zeros((480,640,3),dtype=np.uint8)
  before_frames=time.monotonic()
  for name in ('right','top','left'):
   if name=='top':after_right_frame=time.monotonic()
   slot=worker.FrameSlot(self.root/(settings['CAMERA'][name]+'.rgb'),write=True)
   try:slot.put(rgb)
   finally:slot.close()
  with patch.object(worker,'config',return_value=settings),patch.dict(os.environ,{'XTRAINER_UI_FRAMES':str(self.root)}):
   with patch.object(worker,'time',SimpleNamespace(monotonic=lambda:before_frames)):
    worker.wait_for_collection_cameras(timeout=0)
   check=worker.wait_for_collection_cameras
   with patch.object(worker,'time',SimpleNamespace(monotonic=lambda:after_right_frame)),patch.object(worker,'emit') as emit,patch.object(worker,'patch_cameras'),patch.object(worker,'robot_service') as robot,patch.object(worker,'wait_for_collection_cameras',side_effect=lambda:check(timeout=0)):
    with self.assertRaisesRegex(RuntimeError,'右腕相机未收到新画面'):
     worker.control_worker('collection',{})
    robot.assert_not_called()
    self.assertIn('camera_stop_reason',emit.call_args.args[1])
 def test_collection_protection_is_not_reported_as_success(self):
  manager=core.TaskManager(self.root/'run')
  try:
   manager.start('collection',[sys.executable,'-c','print("[Warn]:The right robot speed of the TCP is moving too fast!")'])
   result=self.wait(manager,'collection')
   self.assertEqual((result['state'],result['returncode']),('failed',0))
   self.assertEqual(result['telemetry']['protection_reason'],'右臂末端速度保护')
   manager.start('collection',[sys.executable,'-c','print("finished")'])
   self.assertEqual(self.wait(manager,'collection')['state'],'done')
  finally:manager.shutdown()
 def test_workspace_defaults_saved_ranges_and_active_collection_guard(self):
  from device_settings import public_settings,read_config
  from scripts.workspace_limits import WORKSPACE_DEFAULTS,inside_workspace,load_workspace
  ini=self.root/'dobot_settings.ini';ini.write_text('[CAMERA]\ntop = 101\n[HAND_LEFT]\nport = test\n')
  app=Application(self.root/'app')
  try:
   with patch('server.DOBOT_SETTINGS',ini):
    self.assertEqual(public_settings(read_config(ini))['workspace'],WORKSPACE_DEFAULTS)
    self.assertTrue(inside_workspace((-450,-750,45),'left',load_workspace(ini)))
    self.assertFalse(inside_workspace((-450,-750,44),'left',load_workspace(ini)))
    original=ini.read_bytes()
    with self.assertRaisesRegex(ValueError,'最小值'):
     app.action('/api/device-settings',{'workspace':{'left_x_min':400}})
    with self.assertRaisesRegex(ValueError,'有效'):
     app.action('/api/device-settings',{'workspace':{'y_max':'nan'}})
    self.assertEqual(ini.read_bytes(),original)
    with patch.object(app.manager,'active',side_effect=lambda kind:kind=='collection'):
     with self.assertRaisesRegex(core.RequestError,'停止采集'):
      app.action('/api/device-settings',{'workspace':{'left_x_min':-400}})
    app.action('/api/device-settings',{'workspace':{'left_x_min':-400}})
    bounds=load_workspace(ini)
    self.assertFalse(inside_workspace((-450,-750,45),'left',bounds))
    self.assertTrue(inside_workspace((-400,-750,45),'left',bounds))
    self.assertEqual(read_config(ini).get('HAND_LEFT','port'),'test')
  finally:app.frames_dir.rmdir()
 def test_conda_directories_set_task_pythons_independently(self):
  envs=self.root/'miniconda with space'/'envs'
  hardware=envs/'dobot_xtrainer/bin/python'
  training=self.root/'training envs/lerobot/bin/python'
  for python in (hardware,training):
   python.parent.mkdir(parents=True)
   python.symlink_to(sys.executable)
  app=Application(self.root/'app')
  try:
   selected=str(hardware.parent.parent)
   training_selected=str(training.parent.parent)
   original_training=app.settings['training_python']
   app.action('/api/config',{'conda_env_dir':selected})
   saved=core.read_json(app.settings_file)
   self.assertEqual(saved['hardware_python'],str(hardware))
   self.assertEqual(saved['training_python'],original_training)
   with self.assertRaisesRegex(core.RequestError,'bin/python'):
    app.action('/api/config',{'conda_env_dir':str(envs)})
   with self.assertRaisesRegex(core.RequestError,'训练 Conda 环境'):
    app.action('/api/config',{'conda_env_dir':selected,'training_conda_env_dir':str(envs)})
   self.assertEqual(core.read_json(app.settings_file),saved)
   with patch.object(app.manager,'active',side_effect=lambda kind:kind=='cameras'):
    with self.assertRaisesRegex(core.RequestError,'停止相机'):
     app.action('/api/config',{'conda_env_dir':selected})
    app.action('/api/config',{'training_conda_env_dir':training_selected})
   saved=core.read_json(app.settings_file)
   self.assertEqual(saved['training_conda_env_dir'],training_selected)
   self.assertEqual(saved['training_python'],str(training))
   self.assertEqual(saved['conda_env_dir'],selected)
   self.assertEqual(saved['hardware_python'],str(hardware))
   with patch.object(app.manager,'snapshot',return_value={'training':{'state':'running','remote':False}}):
    with self.assertRaisesRegex(core.RequestError,'停止本机训练'):
     app.action('/api/config',{'training_conda_env_dir':training_selected})
    app.action('/api/config',{'conda_env_dir':selected})
   self.assertEqual(core.read_json(app.settings_file),saved)
  finally:app.frames_dir.rmdir()
 def test_delete_blocked_during_conversion(self):
  app=Application(self.root/'app');app.manager.tasks['conversion']={'state':'running'}
  with self.assertRaisesRegex(core.RequestError,'停止'):app.action('/api/episodes/delete',{'root':str(self.root),'id':'a'})
 def test_native_window_api_uses_hardware_python_without_device_task(self):
  app=Application(self.root/'app');response={'native':True,'reused':False,'view':'right','pid':123}
  with patch.object(app.native_windows,'open',return_value=response) as open_window:
   self.assertEqual(app.action('/api/cameras/window',{'view':'right'}),response)
   open_window.assert_called_once_with('right',app.settings['hardware_python'])
  self.assertEqual(app.manager.tasks,{})
 def test_native_window_startup_does_not_hold_device_mutex(self):
  app=Application(self.root/'app');entered=threading.Event();release=threading.Event()
  def launch(*args):
   entered.set();release.wait(2);return {'native':True,'reused':False,'view':'top','pid':123}
  with patch.object(app.native_windows,'open',side_effect=launch):
   thread=threading.Thread(target=lambda:app.action('/api/cameras/window',{'view':'top'}));thread.start()
   try:
    self.assertTrue(entered.wait(1));available=app.mutex.acquire(timeout=.2)
    if available:app.mutex.release()
    self.assertTrue(available,'Window startup must not delay a device Stop action')
   finally:release.set();thread.join(3)
 def test_native_window_validation_and_existing_window_reuse(self):
  manager=NativeWindowManager(self.root,'http://127.0.0.1:4199')
  with self.assertRaises(core.RequestError):manager.open('invalid',sys.executable)
  with patch('native_preview.viewer_request',return_value={'ok':True,'view':'top','pid':123}),patch('subprocess.Popen') as spawn:
   result=manager.open('top',sys.executable);self.assertTrue(result['reused']);spawn.assert_not_called()
 def test_native_window_without_desktop_does_not_spawn(self):
  manager=NativeWindowManager(self.root,'http://127.0.0.1:4199')
  with patch.dict(os.environ,{'DISPLAY':''}),patch('native_preview.viewer_request',return_value=None),patch('subprocess.Popen') as spawn:
   with self.assertRaisesRegex(core.RequestError,'DISPLAY'):manager.open('left',sys.executable)
   spawn.assert_not_called()
 def test_saved_episode_deletable_while_collecting_another(self):
  saved=self.episode('saved');current=self.episode('current');app=Application(self.root/'app')
  app.manager.tasks['collection']={'state':'running','config':{'root':str(saved.parent)},'telemetry':{'recording':True,'episode':current.name}}
  with EpisodeWriter() as writer,patch('subprocess.run') as run:
   writer.start(current);run.return_value.returncode=0
   result=app.action('/api/episodes/delete',{'root':str(saved.parent),'id':saved.name})
   self.assertTrue(result['trashed']);self.assertEqual(run.call_args[0][0][-1],str(saved))
   rows={row['id']:row for row in app.raw_summary(saved.parent)['episodes']}
   self.assertEqual(rows['current']['status'],'录制中');self.assertEqual(rows['saved']['status'],'已保存')
 def test_final_frame_protected_after_button_release_until_writer_finishes(self):
  p=self.episode();app=Application(self.root/'app')
  app.manager.tasks['collection']={'state':'running','config':{'root':str(p.parent)},'telemetry':{'recording':False,'episode':p.name}}
  with EpisodeWriter() as writer,patch('subprocess.run') as run:
   writer.start(p)
   with self.assertRaisesRegex(core.RequestError,'保存完成'):app.action('/api/episodes/delete',{'root':str(p.parent),'id':p.name})
   self.assertEqual(app.raw_summary(p.parent)['episodes'][0]['status'],'录制中');run.assert_not_called()
   writer.finish();run.return_value.returncode=0
   self.assertTrue(app.action('/api/episodes/delete',{'root':str(p.parent),'id':p.name})['trashed'])
   self.assertEqual(app.raw_summary(p.parent)['episodes'][0]['status'],'已保存')
 def test_legacy_worker_current_episode_blocked_without_lock(self):
  p=self.episode();app=Application(self.root/'app')
  app.manager.tasks['collection']={'state':'running','config':{'root':str(p.parent)},'telemetry':{'recording':True,'episode':p.name}}
  with patch('subprocess.run') as run:
   with self.assertRaisesRegex(core.RequestError,'保存完成'):app.action('/api/episodes/delete',{'root':str(p.parent),'id':p.name})
   run.assert_not_called()
 def test_same_episode_name_in_other_dataset_can_be_deleted(self):
  p=self.episode();app=Application(self.root/'app')
  app.manager.tasks['collection']={'state':'running','config':{'root':str(self.root/'other')},'telemetry':{'recording':True,'episode':p.name}}
  self.assertEqual(app.raw_summary(p.parent)['episodes'][0]['status'],'已保存')
  with patch('subprocess.run') as run:
   run.return_value.returncode=0;self.assertTrue(app.action('/api/episodes/delete',{'root':str(p.parent),'id':p.name})['trashed'])
 def test_recycle_holds_lock_and_exception_releases_writer(self):
  p=self.episode()
  with self.assertRaisesRegex(RuntimeError,'fixture'):
   with EpisodeWriter() as writer:
    writer.start(p);raise RuntimeError('fixture')
  def recycle(*args,**kwargs):
   with EpisodeWriter() as writer:
    with self.assertRaises(BlockingIOError):writer.start(p)
   return subprocess.CompletedProcess(args[0],0)
  with patch('subprocess.run',side_effect=recycle):self.assertTrue(core.trash_episode(p.parent,p.name)['trashed'])
 def test_button_b_first_press_starts_then_stops_and_debounces(self):
  import numpy as np
  source=(core.ROOT/'data_collection/run_control.py').read_text();tree=ast.parse(source);node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='button_monitor_realtime')
  namespace=dict(np=np,time=time,datetime=datetime,STOP_EVENT=threading.Event(),BUTTON_POLL_HZ=100000,is_falling=np.array([0]),what_to_do=np.array([[0,1,0],[0,1,0]]),dt_time=np.array([20240507161455]),using_sensor_protection=False)
  calls=[]
  class Event:
   def set(self):calls.append('start')
   def clear(self):calls.append('stop')
  namespace['recording_event']=Event()
  # Startup high edges must not stop a phantom trajectory. Simultaneous B releases toggle once.
  states=[[[1,1,0],[1,1,0]],[[1,0,0],[1,0,0]],[[1,1,0],[1,1,0]],[[1,0,0],[1,1,0]],[[1,1,0],[1,1,0]]]
  class Agent:
   def get_keys(self):
    if states:return np.array(states.pop(0))
    namespace['is_falling'][0]=1;return np.array([[1,1,0],[1,1,0]])
  exec(compile(ast.Module(body=[node],type_ignores=[]),'buttons','exec'),namespace);namespace['button_monitor_realtime'](Agent());self.assertEqual(calls,['start','stop']);self.assertLess(namespace['dt_time'][0],2**63)

if __name__=='__main__':unittest.main()
