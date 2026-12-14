import React, { useState, useEffect, useRef } from 'react';
import PathPicker from './PathPicker.jsx';
import { TrainingTimeEstimator, formatDuration, latestStepSeconds } from './trainingTime.js';
import { ApiOutlined, AppstoreOutlined, VideoCameraOutlined, SwapOutlined, ExperimentOutlined, RobotOutlined, SettingOutlined, QuestionCircleOutlined, BellOutlined, RightOutlined, DownOutlined, PlayCircleOutlined, PauseCircleOutlined, StopOutlined, CheckCircleFilled, ClockCircleOutlined, FolderOpenOutlined, DownloadOutlined, ReloadOutlined, ExpandOutlined, CloseOutlined, CodeOutlined, CloudServerOutlined, DesktopOutlined, CheckOutlined, PlusOutlined, DeleteOutlined, FileTextOutlined, SafetyCertificateOutlined, LinkOutlined, AimOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip } from 'recharts';

const EMPTY_EPISODES = {episodes:[],count:0,frames:0};
const cameraPreviewReady = camera => camera?.state==='ready' && camera.preview_ready!==false;
const CAMERA_SETTINGS = [['top','顶部相机序列号'], ['left','左腕相机序列号'], ['right','右腕相机序列号']];
const WORKSPACE_GROUPS = [
 ['左臂',[['left_x_min','X 最小值'],['left_x_max','X 最大值'],['left_z_min','Z 下限']]],
 ['右臂',[['right_x_min','X 最小值'],['right_x_max','X 最大值'],['right_z_min','Z 下限']]],
 ['双臂共用',[['y_min','Y 最小值'],['y_max','Y 最大值']]],
];
const MODULES = [
 {id:'collection', name:'数据采集', en:'DATA COLLECTION', icon:VideoCameraOutlined, desc:'连接设备，记录每一条高质量轨迹'},
 {id:'conversion', name:'数据转换', en:'DATA CONVERSION', icon:SwapOutlined, desc:'从原始轨迹到可训练的 LeRobot 数据集'},
 {id:'training', name:'模型训练', en:'MODEL TRAINING', icon:ExperimentOutlined, desc:'配置实验，跟踪模型的每一次进步'},
 {id:'inference', name:'模型推理', en:'MODEL INFERENCE', icon:RobotOutlined, desc:'从模型权重到真实世界的机器人任务'},
];
function Badge({children, tone='green'}) {return <span className={`badge ${tone}`}><span className="status-dot"/>{children}</span>}
function Btn({children, icon:Icon, kind='', ...props}) {return <button className={`btn ${kind}`} {...props}>{Icon&&<Icon aria-hidden="true"/>}{children}</button>}
function Field({label,children,hint,wide=false}) {const id=React.useId();return <div className={`field ${wide?'wide':''}`}><label htmlFor={id}>{label}</label>{React.isValidElement(children)?React.cloneElement(children,{id}):children}{hint&&<small>{hint}</small>}</div>}
function Panel({title,icon:Icon,extra,children,className=''}) {return <section className={`panel ${className}`}><div className="panel-head"><h3>{Icon&&<Icon aria-hidden="true"/>}{title}</h3>{extra}</div>{children}</section>}
function Metric({icon:Icon,label,value,unit,foot,tone=''}) {return <div className="metric"><div className={`metric-icon ${tone}`}><Icon aria-hidden="true"/></div><div><span className="muted">{label}</span><div className="metric-value">{value}<small>{unit}</small></div><span className="metric-foot">{foot}</span></div></div>}
function Progress({value}){return <div className="progress"><div style={{width:`${value}%`}}/></div>}
function download(name, data, mime='application/json') {const u=URL.createObjectURL(new Blob([data],{type:mime})); const a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}

const ACTIVE = ['starting','running','paused','stopping'];
const statusText = {idle:'未启动',starting:'启动中',running:'运行中',paused:'已暂停',stopping:'停止中',done:'已完成',failed:'失败',cancelled:'已停止'};
async function api(path,body){
 const response=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const data=await response.json();if(!response.ok)throw new Error(data.error||`请求失败 ${response.status}`);return data;
}
export function App(){
 const [page,setPage]=useState('collection'),[snapshot,setSnapshot]=useState(null),[online,setOnline]=useState(false);
 const [openingViews,setOpeningViews]=useState({});
 const [dialog,setDialog]=useState(null),[toast,setToast]=useState(''),[selectedEpisode,setSelectedEpisode]=useState(null);
 const [task,setTask]=useState(''),[datasetName,setDatasetName]=useState(''),[collectionParent,setCollectionParent]=useState(''),[rate,setRate]=useState('25'),[search,setSearch]=useState('');
 const [rawSummary,setRawSummary]=useState(null),[sourceData,setSourceData]=useState({count:0,frames:0}),[logOpen,setLogOpen]=useState(true),[logAfter,setLogAfter]=useState(0);
 const [source,setSource]=useState(''),[destination,setDestination]=useState(''),[convertPrompt,setConvertPrompt]=useState(''),[taskMode,setTaskMode]=useState('single'),[taskRows,setTaskRows]=useState([{range:'0–29',prompt:''},{range:'30–59',prompt:''}]),[actionMode,setActionMode]=useState('abs');
 const [policy,setPolicy]=useState('ACT'),[trainMode,setTrainMode]=useState('local'),[trainParams,setTrainParams]=useState({batch:16,steps:30000,workers:16,chunk:50,save:5000,log:200}),[trainDataset,setTrainDataset]=useState(''),[output,setOutput]=useState(''),[pretrained,setPretrained]=useState(''),[job,setJob]=useState(''),[advanced,setAdvanced]=useState(false),[datasetInfo,setDatasetInfo]=useState(null);
 const [remoteOutput,setRemoteOutput]=useState(''),[remotePretrained,setRemotePretrained]=useState('');
 const [remotePassword,setRemotePassword]=useState('');
 const [remote,setRemote]=useState({host:'',user:'dobot',port:22,path:'',root:'',python:''});
 const [transferPaths,setTransferPaths]=useState({local:'',remote:''});
 const [checkpoint,setCheckpoint]=useState(''),[inferPolicy,setInferPolicy]=useState('ACT'),[initialPose,setInitialPose]=useState(true),[device,setDevice]=useState('cuda'),[inferFps,setInferFps]=useState('25'),[stateCenter,setStateCenter]=useState(''),[inferChecked,setInferChecked]=useState(false);
 const [autoStateCenter,setAutoStateCenter]=useState(false),[poseResolving,setPoseResolving]=useState(false),[poseHint,setPoseHint]=useState('正在关联数据集起始位姿…');
 const [replayPath,setReplayPath]=useState('');
 const [calibrationReady,setCalibrationReady]=useState(false),[busy,setBusy]=useState(false),[frameTick,setFrameTick]=useState(0);
 const [savedCameras,setSavedCameras]=useState(null),[cameraDraft,setCameraDraft]=useState({});
 const [savedWorkspace,setSavedWorkspace]=useState(null),[workspaceDraft,setWorkspaceDraft]=useState({});
 const [savedCondaEnvDir,setSavedCondaEnvDir]=useState(''),[condaEnvDir,setCondaEnvDir]=useState('');
 const [savedTrainingCondaEnvDir,setSavedTrainingCondaEnvDir]=useState(''),[trainingCondaEnvDir,setTrainingCondaEnvDir]=useState('');
 const [devicePasscode,setDevicePasscode]=useState(''),[deviceSettingsError,setDeviceSettingsError]=useState('');
 const configured=useRef(false),seenEnds=useRef(new Set()),requesting=useRef(false),refreshRef=useRef(()=>{});
 const trainingTimeTracker=useRef(null);
 if(!trainingTimeTracker.current)trainingTimeTracker.current=new TrainingTimeEstimator();
 const [trainingTiming,setTrainingTiming]=useState({elapsedSeconds:0,totalSeconds:null,reason:'—',explanation:'尚未启动训练'});
 const datasetFolder=datasetName.trim();
 const validDatasetFolder=datasetFolder&&!['.','..'].includes(datasetFolder)&&!/[/\\]/.test(datasetFolder);
 const parentPath=collectionParent.trim();
 const collectPath=parentPath.startsWith('/')&&validDatasetFolder
  ? parentPath.replace(/\/+$/,'')+'/'+datasetFolder
  : '';
 const collectionDataPath=collectPath?collectPath+'/collect_data':'';
 const raw=rawSummary?.requestedRoot===collectionDataPath?rawSummary:EMPTY_EPISODES;
 const tasks=snapshot?.tasks||{},cams=snapshot?.cameras||{},logs=(snapshot?.logs||[]).filter(l=>l.id>logAfter),episodes=raw.episodes||[];
 const getTask=kind=>tasks[kind]||{state:'idle',telemetry:{},progress:0};
 const activeTask=kind=>ACTIVE.includes(getTask(kind).state);
 const collect=getTask('collection'),train=getTask('training'),conversion=getTask('conversion'),infer=getTask('inference'),debug=getTask('debug'),calibration=getTask('calibration'),preflight=getTask('preflight'),pose=getTask('pose'),reset=getTask('reset'),replay=getTask('replay'),replayInspect=getTask('replay_inspect');
 const collectBusy=activeTask('collection'),trainBusy=activeTask('training'),convertBusy=activeTask('conversion'),inferBusy=activeTask('inference');
 const resetBusy=activeTask('reset'),replayBusy=activeTask('replay'),toolsBusy=resetBusy||replayBusy;
 const serialBusy=['scan','debug','calibration','collection','inference','pose','preflight','reset','replay'].some(activeTask);
 const previewOn=snapshot?.camera_preview??activeTask('cameras');
 const cameraStopping=getTask('cameras').state==='stopping';
 const hasCameraPreview=Object.values(cams).some(cameraPreviewReady);
 const missingCollectionFields=[
  !datasetFolder?'填写数据集名称':!validDatasetFolder?'使用单层文件夹名称':'',
  !parentPath?'选择数据集保存目录':!parentPath.startsWith('/')?'填写绝对保存路径':'',
 ].filter(Boolean);
 const collectionStartBlocker=!online?'等待本地服务连接':busy?'正在处理操作，请稍候':serialBusy?'请先结束当前设备任务':cameraStopping?'相机正在关闭，请稍候':
  missingCollectionFields.length?'请'+missingCollectionFields.join('、'):'';
 const runConfig=train.config||{},runPolicy=runConfig.policy||policy,runMode=runConfig.mode||trainMode,runSteps=runConfig.params?.steps||trainParams.steps;
 const loggedStepSeconds=latestStepSeconds(snapshot?.logs,train);
 const poseReady=Boolean(checkpoint.trim())&&(!initialPose||Boolean(stateCenter.trim()&&(!autoStateCenter||!poseResolving)));
 const remoteConnected=Boolean(remote.host.trim()&&remote.user.trim()&&remote.port);
 const fileTransfer=getTask('file_transfer'),transferBusy=activeTask('file_transfer');
 const convertPromptReady=taskMode==='single'?Boolean(convertPrompt.trim()):taskRows.every(row=>row.prompt.trim());
 const trainPathsReady=trainMode==='local'
  ? Boolean(trainDataset.trim()&&output.trim()&&(policy!=='π0.5'||pretrained.trim()))
  : Boolean(remoteConnected&&remote.python.trim()&&remote.root.trim()&&remote.path.trim()&&remoteOutput.trim()&&(policy!=='π0.5'||remotePretrained.trim()));
 const checked=!toolsBusy&&poseReady&&inferChecked&&preflight.state==='done'&&preflight.result?.ok;
 const isModal=Boolean(dialog||selectedEpisode);
 const active=MODULES.find(m=>m.id===page),gpu=snapshot?.resources?.gpu;
 function notify(text){setToast(text)}
 function closeModal(){setDialog(null);setSelectedEpisode(null);setDevicePasscode('')}
 function openSettings(){
  setSavedCameras(null);setCameraDraft({});setSavedWorkspace(null);setWorkspaceDraft({});
  setSavedCondaEnvDir('');setCondaEnvDir('');
  setSavedTrainingCondaEnvDir('');setTrainingCondaEnvDir('');
  setDevicePasscode('');setDeviceSettingsError('');setDialog('settings');
 }
 function navigate(id){setPage(id);setSearch('')}
 async function refresh(){
  if(requesting.current)return;requesting.current=true;
  try{
   const data=await api('/api/status');setSnapshot(data);setOnline(true);
   if(!configured.current){
    configured.current=true;
    const activeConfig=kind=>ACTIVE.includes(data.tasks[kind]?.state)?data.tasks[kind].config:null;
    const collecting=activeConfig('collection');
    if(collecting){
     const lastSlash=collecting.root.lastIndexOf('/');
     setCollectionParent(collecting.root.slice(0,lastSlash)||'/');
     setDatasetName(collecting.root.slice(lastSlash+1));
     setTask(collecting.task);setRate(String(collecting.fps||25));
    }
    const running=activeConfig('training');
    if(running){
     setPolicy(running.policy);setTrainMode(running.mode);setTrainParams(running.params);setJob(running.job||'');
     setTrainDataset(running.dataset||'');
     if(running.mode==='remote'){
      if(running.remote)setRemote(current=>({...current,...running.remote}));
      setRemoteOutput(running.output||'');setRemotePretrained(running.pretrained||'');
     }else{
      setOutput(running.output||'');setPretrained(running.pretrained||'');
     }
    }
    const transfer=activeConfig('conversion');
    if(transfer){
     setSource(transfer.source);setDestination(transfer.destination);setConvertPrompt(transfer.prompt||'');
     setTaskMode(transfer.taskMode||'single');if(transfer.tasks)setTaskRows(transfer.tasks);
     setActionMode(transfer.actionMode||'abs');setRate(String(transfer.fps||25));
    }
    const inference=activeConfig('inference');
    if(inference){
     setCheckpoint(inference.checkpoint);setStateCenter(inference.initialPose?inference.state_center:'');
     setInitialPose(inference.initialPose);setDevice(inference.device);setInferFps(String(inference.fps));
     setActionMode(inference.actionMode==='delta'?'delta':'abs');
    }
    const replaying=activeConfig('replay');
    if(replaying)setReplayPath(replaying.episode);
   }
   for(const [kind,t] of Object.entries(data.tasks))if(['failed','done'].includes(t.state)&&!seenEnds.current.has(t.id)){seenEnds.current.add(t.id);if(t.state==='failed'){
    const reason=kind==='collection'&&(t.telemetry?.protection_reason||t.telemetry?.camera_stop_reason);
    notify(reason?(t.telemetry.protection_reason?reason+'触发，采集已停止':reason):
     kind==='remote_check'?'SSH 连接测试失败，请查看运行日志':`${kind} 任务失败，请查看运行日志`);
   }}
  }catch{setOnline(false)}finally{requesting.current=false}
 }
 refreshRef.current=refresh;
 useEffect(()=>{refresh();const t=setInterval(()=>refreshRef.current(),1000);return()=>clearInterval(t)},[]);
 useEffect(()=>{
  const update=()=>setTrainingTiming(trainingTimeTracker.current.update(train,Number(runSteps),Date.now()/1000,loggedStepSeconds));
  update();const timer=setInterval(update,1000);return()=>clearInterval(timer);
 },[train.id,train.state,train.started,train.ended,train.telemetry?.step,runSteps,loggedStepSeconds]);
 useEffect(()=>{if(!toast)return;const t=setTimeout(()=>setToast(''),5000);return()=>clearTimeout(t)},[toast]);
 useEffect(()=>{if(!hasCameraPreview)return;const t=setInterval(()=>setFrameTick(v=>v+1),200);return()=>clearInterval(t)},[hasCameraPreview]);
 useEffect(()=>{setInferChecked(false)},[checkpoint,inferPolicy,initialPose,device,inferFps,stateCenter,actionMode]);
 useEffect(()=>{
  if(!online||!autoStateCenter||inferBusy)return;
  if(!checkpoint.trim()){
   setStateCenter('');setPoseResolving(false);setPoseHint('请先选择模型权重目录');return;
  }
  let cancelled=false;setPoseResolving(true);setInferChecked(false);
  const dataset=conversion.state==='done'?conversion.config?.destination:snapshot?.settings?.dataset_root;
  const timer=setTimeout(async()=>{
   try{
    const result=await api('/api/inference/start-pose?'+new URLSearchParams({checkpoint,dataset:dataset||''}));
    if(cancelled)return;
    setStateCenter(result.path);setPoseHint((result.source==='checkpoint'?'已关联权重的训练数据集：':'已关联转换数据集：')+result.dataset_root+'；运行前检查会校验与权重是否匹配');
    if(result.path!==snapshot?.settings?.state_center)api('/api/config',{state_center:result.path}).catch(()=>{if(!cancelled)notify('位姿已关联，路径保存失败，请检查服务日志')});
   }catch(error){if(!cancelled){setStateCenter('');setPoseHint(error.message)}}
   finally{if(!cancelled)setPoseResolving(false)}
  },350);
  return()=>{cancelled=true;clearTimeout(timer)};
 },[online,autoStateCenter,inferBusy,checkpoint,conversion.id,conversion.state,conversion.config?.destination,snapshot?.settings?.dataset_root]);

 useEffect(()=>{
  if(!online)return;
  let cancelled=false;
  const summary=root=>root.trim()?api('/api/episodes?root='+encodeURIComponent(root)):EMPTY_EPISODES;
  Promise.all([summary(collectionDataPath),summary(source)]).then(([a,b])=>{
   if(!cancelled){setRawSummary({...a,requestedRoot:collectionDataPath});setSourceData({...b,requestedSource:source})}
  }).catch(e=>{if(!cancelled)notify(e.message)});
  return()=>{cancelled=true};
 },[online,snapshot,collectionDataPath,source]);
 useEffect(()=>{
  if(!online||!trainDataset.trim()){setDatasetInfo(null);return}
  let cancelled=false;
  api('/api/dataset?root='+encodeURIComponent(trainDataset)).then(data=>{if(!cancelled)setDatasetInfo(data.info)})
   .catch(()=>{if(!cancelled)setDatasetInfo(null)});
  return()=>{cancelled=true};
 },[online,trainDataset,conversion.state]);
 useEffect(()=>{if(!isModal)return;const previous=document.activeElement;const getFocus=()=>Array.from(document.querySelector('[role=dialog]')?.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href]')||[]);getFocus()[0]?.focus();function onKey(e){if(document.querySelector('.path-popover'))return;if(e.key==='Escape')closeModal();if(e.key==='Tab'){const list=getFocus();if(!list.length)return;if(e.shiftKey&&document.activeElement===list[0]){e.preventDefault();list.at(-1).focus()}else if(!e.shiftKey&&document.activeElement===list.at(-1)){e.preventDefault();list[0].focus()}}}document.addEventListener('keydown',onKey);const old=document.body.style.overflow;document.body.style.overflow='hidden';return()=>{document.removeEventListener('keydown',onKey);document.body.style.overflow=old;previous?.focus()}},[isModal]);
 async function action(path,body={}){setBusy(true);try{const value=await api(path,body);await refresh();return value}catch(e){notify(e.message);return null}finally{setBusy(false)}}
 async function control(kind,op){return action('/api/tasks/control',{kind,op})}
 async function openNativeCameraWindow(view){
  setOpeningViews(values=>({...values,[view]:true}));
  try{await api('/api/cameras/window',{view})}
  catch(error){notify(error.message)}
  finally{setOpeningViews(values=>({...values,[view]:false}))}
 }

 function inferencePayload(){return {policy:inferPolicy,checkpoint,initialPose,device,fps:Number(inferFps),...(stateCenter.trim()?{state_center:stateCenter}:{}),actionMode:actionMode==='abs'?'absolute':'delta'}}
 function replayPayload(){return {episode:replayPath.trim(),source:'state',fps:null}}
 async function beginReset(){setInferChecked(false);await action('/api/robot/reset',{speed:100})}
 async function beginReplay(){setInferChecked(false);await action('/api/replay/start',replayPayload())}
 function trainPayload(){return {policy,mode:trainMode,dataset:trainDataset,output:trainMode==='local'?output:remoteOutput,pretrained:trainMode==='local'?pretrained:remotePretrained,job,params:trainParams,remote}}
 const cameraSettingsLocked=['cameras','collection','inference','preflight'].some(activeTask);
 const passcodeLocked=['scan','debug','calibration','collection','inference','reset','replay'].some(activeTask);
 const hardwareCondaLocked=activeTask('cameras')||serialBusy||convertBusy||activeTask('replay_inspect');
 const trainingCondaLocked=trainBusy&&runMode==='local';
 const changingCondaEnv=Boolean(condaEnvDir.trim()&&condaEnvDir.trim()!==savedCondaEnvDir);
 const changingTrainingCondaEnv=Boolean(trainingCondaEnvDir.trim()&&trainingCondaEnvDir.trim()!==savedTrainingCondaEnvDir);
 const cameraChanges=Object.fromEntries(Object.entries(cameraDraft)
  .filter(([name,serial])=>serial.trim()!==savedCameras?.[name])
  .map(([name,serial])=>[name,serial.trim()]));
 const changingCameras=Object.keys(cameraChanges).length>0;
 const workspaceChanges=Object.fromEntries(Object.entries(workspaceDraft)
  .filter(([name,value])=>value===''||Number(value)!==savedWorkspace?.[name]));
 const changingWorkspace=Object.keys(workspaceChanges).length>0;
 const validWorkspace=Object.values(workspaceDraft).every(value=>value!==''&&Number.isFinite(Number(value)))&&
  ['left_x','right_x','y'].every(axis=>Number(workspaceDraft[axis+'_min'])<Number(workspaceDraft[axis+'_max']));
 const changingDeviceSettings=Boolean(changingCameras||devicePasscode||changingWorkspace);
 const canSaveSettings=Boolean(savedCameras&&(changingDeviceSettings||changingCondaEnv||changingTrainingCondaEnv)&&
  (!changingCondaEnv||!hardwareCondaLocked)&&(!changingTrainingCondaEnv||!trainingCondaLocked)&&
  (!changingCameras||!cameraSettingsLocked)&&(!devicePasscode||!passcodeLocked)&&
  (!changingWorkspace||(!collectBusy&&validWorkspace))&&
  Object.values(cameraChanges).every(Boolean));
 useEffect(()=>{
  if(dialog!=='settings')return;
  let cancelled=false;
  api('/api/device-settings').then(({camera,workspace,conda_env_dir='',training_conda_env_dir=''})=>{
   if(!cancelled){
    setSavedCameras(camera);setCameraDraft(camera);setSavedWorkspace(workspace);setWorkspaceDraft(workspace);
    setSavedCondaEnvDir(conda_env_dir);setCondaEnvDir(conda_env_dir);
    setSavedTrainingCondaEnvDir(training_conda_env_dir);setTrainingCondaEnvDir(training_conda_env_dir);
   }
  }).catch(error=>{if(!cancelled)setDeviceSettingsError(error.message)});
  return()=>{cancelled=true};
 },[dialog]);
 async function saveSettings(){
  if(!canSaveSettings)return;
  if(changingCondaEnv||changingTrainingCondaEnv){
   const paths={};
   if(changingCondaEnv)paths.conda_env_dir=condaEnvDir.trim();
   if(changingTrainingCondaEnv)paths.training_conda_env_dir=trainingCondaEnvDir.trim();
   const updated=await action('/api/config',paths);
   if(!updated)return;
   if(changingCondaEnv){
    setSavedCondaEnvDir(updated.conda_env_dir);setCondaEnvDir(updated.conda_env_dir);setInferChecked(false);
   }
   if(changingTrainingCondaEnv){
    setSavedTrainingCondaEnvDir(updated.training_conda_env_dir);setTrainingCondaEnvDir(updated.training_conda_env_dir);
   }
  }
  if(changingDeviceSettings){
   const payload={...(changingCameras?{camera:cameraChanges}:{}),...(devicePasscode?{passcode:devicePasscode}:{}),
    ...(changingWorkspace?{workspace:workspaceChanges}:{})};
   if(!await action('/api/device-settings',payload))return;
   if(changingCameras)setInferChecked(false);
  }
  closeModal();notify('工作台配置已保存');
 }
 async function beginCollection(){const value=await action('/api/collection/start',{root:collectPath,task,fps:Number(rate)});if(value)closeModal()}
 function remoteAuth(){return remotePassword?{ssh_password:remotePassword}:{}}
 function openTransfer(direction){
  setTransferPaths({local:direction==='upload'?trainDataset:'',remote:''});
  setDialog(direction==='upload'?'upload-dataset':'download-checkpoint');
 }
 async function startTransfer(direction){
  const result=await action('/api/training/transfer',{
   direction,local_path:transferPaths.local.trim(),remote_path:transferPaths.remote.trim(),remote,...remoteAuth(),
  });
  if(result)closeModal();
 }
 function transferPanel(){
  const total=fileTransfer.telemetry?.bytes_total,done=fileTransfer.telemetry?.bytes_done||0;
  const percent=fileTransfer.state==='done'?100:total>0?Math.min(99,Math.floor(done/total*100)):0;
  return <div className="remote-transfers wide">
   <div className="remote-transfer-actions">
    <Btn icon={CloudServerOutlined} disabled={!online||!remoteConnected||busy||transferBusy} onClick={()=>openTransfer('upload')}>上传数据集</Btn>
    <Btn icon={DownloadOutlined} disabled={!online||!remoteConnected||busy||transferBusy} onClick={()=>openTransfer('download')}>下载权重</Btn>
    {transferBusy&&<Btn kind="danger-outline" disabled={busy||fileTransfer.state==='stopping'} onClick={()=>control('file_transfer','stop')}>停止传输</Btn>}
   </div>
   {!remoteConnected&&<p className="subtle">填写 SSH 连接信息后可传输。</p>}
   {fileTransfer.id&&<div className="remote-transfer-status" role="status">
    <div className="progress-label"><span>{fileTransfer.config?.direction==='upload'?'数据集上传':'权重下载'}</span>{taskBadge(fileTransfer)}</div>
    {transferBusy&&<Progress value={percent}/>}
    {transferBusy&&total!=null&&<p className="subtle">{(done/1048576).toFixed(1)} / {(total/1048576).toFixed(1)} MiB</p>}
    {fileTransfer.state==='done'&&<p>已保存到 {fileTransfer.result?.destination}</p>}
    {fileTransfer.state==='failed'&&<p>{fileTransfer.result?.error||'文件传输失败，请查看运行日志'}</p>}
   </div>}
  </div>;
 }
 function transferDialog(){
  const uploading=dialog==='upload-dataset';
  const localLabel=uploading?'本机数据集目录':'本机保存父目录';
  const remoteLabel=uploading?'远程保存父目录':'远程权重目录';
  const source=uploading?transferPaths.local:transferPaths.remote;
  const parent=uploading?transferPaths.remote:transferPaths.local;
  const folder=source.trim().split('/').filter(Boolean).at(-1);
  const ready=Boolean(folder&&source.trim().startsWith('/')&&parent.trim().startsWith('/'));
  return <>
   <div className="form-grid">
    <Field label={localLabel} wide hint={uploading?'选择含 meta/info.json 的转换后数据集。':undefined}>
     <PathPicker label={localLabel} value={transferPaths.local} disabled={busy} onChange={path=>setTransferPaths(current=>({...current,local:path}))}/>
    </Field>
    <Field label={remoteLabel} wide hint={uploading?undefined:'选择含 config.json 和 .safetensors 的 pretrained_model 目录。'}>
     <PathPicker label={remoteLabel} value={transferPaths.remote} disabled={busy} remote={remote} sshPassword={remotePassword} onChange={path=>setTransferPaths(current=>({...current,remote:path}))}/>
    </Field>
    {ready&&<div className="parameter-note wide collection-save-path">保存到 {parent.trim().replace(/\/+$/,'')+'/'+folder}</div>}
   </div>
   <div className="form-actions">
    <Btn onClick={closeModal}>取消</Btn>
    <Btn kind="primary" disabled={!ready||!remoteConnected||busy||transferBusy} onClick={()=>startTransfer(uploading?'upload':'download')}>
     {uploading?'开始上传':'开始下载'}
    </Btn>
   </div>
  </>;
 }
 async function beginTrain(){
  if(train.state==='paused')return control('training','resume');
  await action('/api/training/start',{...trainPayload(),...(trainMode==='remote'?remoteAuth():{})});
 }
 async function beginConvert(){await action('/api/conversion/start',{source,destination,prompt:convertPrompt,taskMode,tasks:taskRows,actionMode,fps:Number(rate)})}
 async function beginInference(){if(await action('/api/inference/start',inferencePayload()))closeModal()}
 async function checkInference(){const value=await action('/api/inference/check',inferencePayload());if(value)setInferChecked(true)}
 async function deleteEpisode(episode){const result=await action('/api/episodes/delete',{root:collectionDataPath,id:episode.id});if(result){notify('轨迹已移入系统回收站')}}
 async function openDebug(){setDialog('hand-debug');if(!activeTask('debug'))await action('/api/debug/start')}
 function openCalibration(){setCalibrationReady(false);setDialog('calibration')}
 async function saveCalibration(){if(await action('/api/calibration/save',{id:calibration.id})){closeModal();notify('标定配置已保存')}}
 const visibleEpisodes=episodes.filter(e=>(e.id+e.task).includes(search));
 const jointSource=[infer,preflight,replay,reset].filter(t=>t.telemetry?.joints_deg||t.result?.joints_deg).sort((a,b)=>(b.started||0)-(a.started||0))[0];
 const joints=jointSource?.telemetry?.joints_deg||jointSource?.result?.joints_deg||null;
 const collectionProtection=collect.state==='failed'&&collect.telemetry?.protection_reason;
 const collectionStopReason=collect.state==='failed'&&(collectionProtection?collectionProtection+'触发，采集已停止':collect.telemetry?.camera_stop_reason);
 const collectionStatus=collectionProtection?'保护停止':collectBusy?(collect.state==='stopping'?'正在停止':collect.telemetry?.recording?'录制中':collect.telemetry?.ready?'等待主手 B 键':collect.telemetry?.camera_check==='checking'?'正在检查三路相机':'设备初始化中'):statusText[collect.state];
 const showConversionProgress=Boolean(conversion.id&&conversion.config?.source===sourceData.root&&sourceData.requestedSource===source);
 const conversionTelemetry=conversion.telemetry||{};
 const totalEpisodes=showConversionProgress?(conversionTelemetry.total_episodes??sourceData.count):sourceData.count;
 const completedEpisodes=showConversionProgress?Math.min(totalEpisodes,Math.max(0,conversionTelemetry.completed_episodes??(conversion.state==='done'?totalEpisodes:0))):0;
 const conversionSourceFoot=!showConversionProgress?'当前源目录中的有效轨迹':conversion.state==='done'?'全部轨迹处理完成':conversion.state==='failed'?'转换失败，保留实际完成数':conversion.state==='cancelled'?'已取消，保留实际完成数':conversionTelemetry.phase==='reading'?`读取观测 ${conversionTelemetry.read_episodes||0}/${totalEpisodes}`:conversionTelemetry.phase==='finalizing'?'正在整理数据集元信息':conversionTelemetry.phase==='complete'?'轨迹处理完成':conversionTelemetry.phase==='encoding'?'三路视频完成后累计':'正在检查源轨迹…';

 function taskBadge(item){return <Badge tone={item.state==='failed'?'amber':item.state==='done'?'green':ACTIVE.includes(item.state)?'blue':'gray'}>{statusText[item.state]}</Badge>}
 function robotToolsPanel(){return <div className="robot-tools-grid"><Panel title="重置机械臂" icon={ReloadOutlined} extra={taskBadge(reset)} className="robot-tool-card"><div className="panel-body form-grid"><p className="tool-description wide">经采集过渡位姿恢复初始化位置，同时将双侧夹爪归零。</p><div className="tool-status wide" aria-live="polite"><span>当前状态</span><b>{resetBusy?(reset.state==='stopping'?'正在停止':reset.telemetry?.stage?`恢复位姿 ${reset.telemetry.stage} / ${reset.telemetry.total_stages||2}`:'连接并使能双臂'):reset.state==='done'?'已恢复初始化位姿':statusText[reset.state]}</b></div><div className="form-actions wide"><Btn kind="primary" icon={ReloadOutlined} disabled={!online||busy||serialBusy} onClick={beginReset}>重置机械臂</Btn><Btn kind="danger-outline" icon={StopOutlined} disabled={!resetBusy||busy||reset.state==='stopping'} onClick={()=>control('reset','stop')}>停止重置</Btn></div></div></Panel><Panel title="轨迹复现" icon={PlayCircleOutlined} extra={taskBadge(replay)} className="robot-tool-card"><div className="panel-body form-grid"><Field label="原始轨迹目录" wide><PathPicker label="原始轨迹目录" value={replayPath} disabled={replayBusy} onChange={setReplayPath}/></Field><div className="form-actions tool-replay-actions wide"><Btn icon={FolderOpenOutlined} disabled={!online||busy||replayBusy||activeTask('replay_inspect')||!replayPath.trim()} onClick={()=>action('/api/replay/inspect',replayPayload())}>{activeTask('replay_inspect')?'读取中…':'读取轨迹'}</Btn><Btn kind="primary" icon={PlayCircleOutlined} disabled={!online||busy||serialBusy||activeTask('replay_inspect')||!replayPath.trim()} onClick={beginReplay}>开始复现</Btn><Btn kind="danger-outline" icon={StopOutlined} disabled={!replayBusy||busy||replay.state==='stopping'} onClick={()=>control('replay','stop')}>停止复现</Btn></div></div></Panel></div>}
 function renderCamera(name,key,large=false){
  const camera=cams[key],ready=cameraPreviewReady(camera);
  const stale=Boolean(camera?.preview_stale);
  const reconnecting=camera?.state==='reconnecting';
  const placeholder=camera?.error||(previewOn?(camera?.state==='ready'?'采集帧正常，预览暂不可用':'等待相机连接'):'预览已关闭');
  const label=ready?'实时画面 · 预览 5 FPS':stale?'画面暂停 · 恢复中':reconnecting?'正在重连':camera?.state==='ready'?'采集帧正常':previewOn||collectBusy?'未就绪':'预览已关闭';
  return <div className={`camera ${large?'camera-large':''} ${stale?'camera-frozen':''}`} key={key}>
   {ready||stale
    ?<img src={`/api/cameras/${key}.jpg?hold=1${ready?`&t=${frameTick}`:''}`} alt={`${name}${stale?'最后一帧':'实时画面'}`}/>
    :<div className="camera-empty"><VideoCameraOutlined aria-hidden="true"/><b>{name}</b><span>{placeholder}</span></div>}
   <div className="camera-top">
    <span>{name}</span>
    <button aria-label={`放大${name}`} title={openingViews[key]?'正在打开画面…':'桌面画面：拖动移动，右下角缩放'}
     onClick={()=>openNativeCameraWindow(key)} disabled={!ready||openingViews[key]}>
     {openingViews[key]?<ReloadOutlined spin aria-hidden="true"/>:<ExpandOutlined aria-hidden="true"/>}
    </button>
   </div>
   <div className="camera-bottom"><span>{label}</span><span>640 × 480</span></div>
  </div>
 }
 function cameraPanel(){return <Panel title="相机预览" icon={VideoCameraOutlined} extra={<Btn icon={previewOn?StopOutlined:VideoCameraOutlined} disabled={!online||busy||cameraStopping||inferBusy} onClick={()=>action(previewOn?'/api/cameras/stop':'/api/cameras/start')}>{cameraStopping?'正在关闭…':previewOn?'关闭预览':'启动预览'}</Btn>} className="camera-panel"><div className="camera-grid">{renderCamera('顶部相机','top',true)}<div className="side-cameras">{renderCamera('左腕相机','left')}{renderCamera('右腕相机','right')}</div></div></Panel>}
 function jointPanel(){return <Panel title="双臂关节状态" icon={RobotOutlined} extra={<span className="subtle">最近控制器读数 · °</span>}><div className="joint-table"><div className="joint-row heading"><span>机械臂</span>{[1,2,3,4,5,6].map(n=><span key={n}>J{n}</span>)}</div>{['左臂','右臂'].map((name,i)=><div className="joint-row" key={name}><b>{name}</b>{Array.from({length:6},(_,j)=><span key={j}>{joints?.[i*6+j]?.toFixed(2)??'—'}</span>)}</div>)}</div></Panel>}
 function episodeImages(episode){return <div className="thumbnail-strip">{['top','left','right'].map(view=><img key={view} src={`/api/episode/image?root=${encodeURIComponent(collectionDataPath)}&id=${encodeURIComponent(episode.id)}&view=${view}`} alt={`${view} 首帧`}/>)}</div>}
 const dialogTitle=selectedEpisode?'轨迹详情':({'hand-debug':'主手调试',calibration:'主手标定',settings:'工作台设置',help:'操作指南',notifications:'通知',pose:'起始位姿预览','start-inference':'确认启动推理','start-collection':'确认启动采集','upload-dataset':'上传数据集','download-checkpoint':'下载权重'})[dialog];
 return <div className="app-shell"><aside className="sidebar"><a className="brand" href="#" aria-label="越疆机器人工作台首页" onClick={e=>{e.preventDefault();navigate('collection')}}><img className="brand-logo" src="/assets/dobot-logo.png" alt="DOBOT 越疆机器人"/></a><div className="workspace-label">工作空间 <span>V 0.2</span></div><nav aria-label="主要模块">{MODULES.map(m=><button key={m.id} aria-label={m.name} title={m.name} className={`nav-item ${page===m.id?'active':''}`} onClick={()=>navigate(m.id)}><m.icon aria-hidden="true"/><span>{m.name}</span>{page===m.id&&<RightOutlined aria-hidden="true" className="nav-arrow"/>}</button>)}</nav><div className="nav-divider"/><button className="nav-item" aria-label="工作台设置" title="工作台设置" onClick={openSettings}><SettingOutlined aria-hidden="true"/><span>工作台设置</span></button><button className="nav-item" aria-label="使用帮助" title="使用帮助" onClick={()=>setDialog('help')}><QuestionCircleOutlined aria-hidden="true"/><span>使用帮助</span></button><div className="sidebar-bottom"><div className="local-label"><DesktopOutlined aria-hidden="true"/><span>本地工作空间</span><span className="status-dot"/></div><small>dobot_xtrainer</small><div className="sidebar-note">采集 · 转换 · 训练 · 推理</div></div></aside>
 <div className="main-shell"><header className="topbar"><div className="breadcrumb">工作台 <RightOutlined aria-hidden="true"/><span>{active.name}</span></div><div className="topbar-right"><Badge tone={online?'green':'amber'}>{online?'本地服务已连接':'后端未连接'}</Badge><span className="top-local"><DesktopOutlined aria-hidden="true"/> 本地模式</span><button className="icon-btn" aria-label="查看通知" onClick={()=>setDialog('notifications')}><BellOutlined aria-hidden="true"/></button></div></header><main>
 <div className="page-title"><div><span className="eyebrow">{active.en}</span><div className="title-line"><h1>{active.name}</h1><span className="title-sub">{active.desc}</span></div></div><div className="title-actions"><span className="muted">工作空间 / dobot_xtrainer</span><Btn icon={QuestionCircleOutlined} onClick={()=>setDialog('help')}>操作指南</Btn></div></div>
 <section className="workflow panel"><img className="workflow-art" src="/assets/workflow-xtrainer-v2.png" alt="Xtrainer 采集、转换、训练和推理流程"/><div className="workflow-steps">{MODULES.map((m,i)=><button key={m.id} className={page===m.id?'selected':''} onClick={()=>navigate(m.id)}><span className="step-number">0{i+1}</span>{m.name}<RightOutlined aria-hidden="true"/></button>)}</div></section>
 {!online&&<div className="info-note connection-banner"><ApiOutlined aria-hidden="true"/>后端尚未连接，请运行 ./start_ui.sh 启动完整服务。设备不会自动启动。</div>}
 <div className={`metrics ${page==='inference'?'inference-metrics':page==='collection'?'collection-metrics':''}`}>
 {page==='collection'?<><Metric icon={RobotOutlined} label="串口配置" value={`${(snapshot?.serials||[]).filter(s=>s.present).length} / 4`} foot="已配置设备节点 · 非连接验证"/><Metric icon={FileTextOutlined} label="轨迹总数" value={raw.count} unit="条" foot="读取当前原始数据目录"/><Metric icon={AppstoreOutlined} label="数据帧数" value={raw.frames.toLocaleString()} unit="帧" foot="已写入 observation 文件"/><Metric icon={ClockCircleOutlined} label="采集状态" value={collectionStatus||'未启动'} foot={collectBusy?`当前轨迹 ${collect.telemetry?.frames||0} 帧`:'由主手 B 键控制每条轨迹'} tone="cyan"/></>:page==='conversion'?<><Metric icon={FolderOpenOutlined} label="源轨迹" value={showConversionProgress?`${completedEpisodes}/${totalEpisodes}`:sourceData.count} unit="条" foot={conversionSourceFoot}/><Metric icon={SwapOutlined} label="目标格式" value="v3.0" foot="LeRobot Dataset"/><Metric icon={FileTextOutlined} label="任务数量" value={taskMode==='single'?1:taskRows.length} unit="个" foot="提示词写入任务元数据"/><Metric icon={CheckCircleFilled} label="转换进度" value={Math.round(conversion.progress||0)} unit="%" foot={statusText[conversion.state]} tone="cyan"/></>:page==='training'?<><Metric icon={ExperimentOutlined} label={train.started?'最近训练策略':'当前策略'} value={runPolicy} foot={train.started?runConfig.job||'最近实验':runPolicy==='ACT'?'动作模仿学习':'视觉语言动作模型'}/><Metric icon={CloudServerOutlined} label="计算资源" value={runMode==='local'?'本地 GPU':'远程 GPU'} foot={runMode==='local'?gpu?.name||'未读取到 GPU':runConfig.remote?.host||remote.host||'未配置服务器'}/><Metric icon={ThunderboltOutlined} label="训练步数" value={(train.telemetry?.step||0).toLocaleString()} foot={`目标 ${Number(runSteps).toLocaleString()} steps`}/><Metric icon={CheckCircleFilled} label="训练进度" value={Math.round(train.progress||0)} unit="%" foot={statusText[train.state]} tone="cyan"/></>:<><Metric icon={RobotOutlined} label="当前模型" value={inferPolicy} foot={inferPolicy==='ACT'?'本地 ACT 权重':'预留接口 · 尚未接入'}/><Metric icon={ClockCircleOutlined} label="推理耗时" value={infer.telemetry?.predict_ms?.toFixed(1)??'—'} unit="ms" foot="最近一次模型预测耗时"/><Metric icon={ThunderboltOutlined} label="控制频率" value={inferBusy?inferFps:'—'} unit="Hz" foot="目标频率 · 实际耗时见日志"/></>}
 </div>
 {page==='collection'&&<><div className="content-split">{cameraPanel()}<Panel title="采集配置" icon={SettingOutlined} extra={<Badge tone={collectBusy?'blue':'gray'}>{collectionStatus}</Badge>}><div className="panel-body form-grid"><Field label="数据集名称" hint={datasetFolder&&!validDatasetFolder?'请填写一级文件夹名称，不能包含斜杠':undefined}><input value={datasetName} placeholder="填写数据集名称" disabled={collectBusy} onChange={e=>setDatasetName(e.target.value)}/></Field><Field label="采集频率"><select value={rate} disabled={collectBusy} onChange={e=>setRate(e.target.value)}><option value="25">25 Hz</option><option value="20">20 Hz</option><option value="15">15 Hz</option></select></Field><Field label="任务描述 / 提示词" wide hint="每条轨迹记录任务文本，后续可用于 π0.5 训练"><textarea value={task} placeholder="填写任务提示词（选填）" disabled={collectBusy} onChange={e=>setTask(e.target.value)}/></Field><Field label="数据集保存目录" wide hint={collectionDataPath?<span className="collection-save-path">轨迹保存到 {collectionDataPath}</span>:'选择数据集文件夹所在的父目录'}><PathPicker label="数据集保存目录" value={collectionParent} disabled={collectBusy} onChange={setCollectionParent}/></Field><div className="device-list wide">{(snapshot?.serials||[]).map(d=><div key={d.name}><span>{d.name}</span><span className={d.present?'text-green mono':'subtle'}>{d.port||'未配置'} · {d.present?'存在':'未发现'}</span></div>)}</div><div className="preparation-note wide">{getTask('scan').state==='done'?'串口识别已完成':'按需识别串口、调试和标定；日常可沿用已有配置。'}<small>启动整场采集后，通过实体主手 A / B 键控制跟随和录制。</small>{collectionStopReason&&<small className="collection-stop-reason" role="status">{collectionStopReason}</small>}{!collectBusy&&collectionStartBlocker&&<small className="collection-start-hint" role="status">{collectionStartBlocker}</small>}</div><div className="form-actions collection-actions wide"><Btn icon={LinkOutlined} disabled={!online||busy||serialBusy} onClick={()=>action('/api/scan')}>{activeTask('scan')?'识别中…':'串口识别'}</Btn><Btn icon={ApiOutlined} disabled={!online||busy||(serialBusy&&!activeTask('debug'))} onClick={openDebug}>主手调试</Btn><Btn icon={AimOutlined} disabled={!online||busy||serialBusy} onClick={openCalibration}>主手标定</Btn>{collectBusy?<Btn kind="danger" icon={StopOutlined} disabled={busy||collect.state==='stopping'} onClick={()=>control('collection','stop')}>停止采集</Btn>:<Btn kind="primary" icon={PlayCircleOutlined} disabled={Boolean(collectionStartBlocker)} onClick={()=>setDialog('start-collection')}>开始采集</Btn>}</div></div></Panel></div>
 <Panel title="采集记录" icon={FileTextOutlined} extra={<div className="inline-controls"><input className="search-input" value={search} onChange={e=>setSearch(e.target.value)} placeholder="搜索轨迹或任务" aria-label="搜索采集记录"/><Btn icon={DownloadOutlined} onClick={()=>download('collection-manifest.json',JSON.stringify(episodes,null,2))}>导出清单</Btn></div>}><div className="table-wrap"><table><thead><tr><th>轨迹编号</th><th>任务描述</th><th>帧数</th><th>状态</th><th>更新时间</th><th>操作</th></tr></thead><tbody>{visibleEpisodes.map(e=><tr key={e.id}><td className="mono">{e.id}</td><td>{e.task}</td><td>{e.frames}</td><td><Badge tone={e.status==='录制中'?'blue':'green'}>{e.status}</Badge></td><td className="subtle">{e.date}</td><td><div className="episode-actions"><button className="text-button" onClick={()=>setSelectedEpisode(e)}>查看</button><button className="icon-btn delete-episode" aria-label={`删除轨迹 ${e.id}`} title={e.status==='录制中'?'本条轨迹保存完成后可删除':'移入系统回收站'} disabled={busy||convertBusy||e.status==='录制中'} onClick={()=>deleteEpisode(e)}><DeleteOutlined aria-hidden="true"/></button></div></td></tr>)}</tbody></table>{!visibleEpisodes.length&&<div className="empty">{episodes.length?'没有匹配的轨迹':'当前目录暂无采集轨迹'}</div>}</div><div className="table-footer">共 {raw.count} 条轨迹<span>当前显示 {visibleEpisodes.length} 条</span></div></Panel></>}
 {page==='conversion'&&<div className="content-split equal"><Panel title="转换配置" icon={SwapOutlined}><div className="panel-body form-grid"><Field label="原始数据目录" wide hint="选到 collect_data 这一层，打开后能看到每条轨迹的文件夹。"><PathPicker label="原始数据目录" value={source} disabled={convertBusy} onChange={setSource}/></Field><Field label="输出数据集目录" wide hint="先选父目录，再在路径末尾补上一个尚不存在的数据集文件夹名。"><PathPicker label="输出数据集目录" value={destination} disabled={convertBusy} onChange={setDestination}/></Field><Field label="数据格式"><select disabled><option>LeRobot v3</option></select></Field><Field label="动作表示"><select value={actionMode} disabled={convertBusy} onChange={e=>setActionMode(e.target.value)}><option value="abs">绝对关节位置（默认）</option><option value="delta">关节增量</option></select></Field><Field label="数据帧率（Hz）"><input type="number" min="1" max="120" value={rate} disabled={convertBusy} onChange={e=>setRate(e.target.value)}/></Field><div className="wide"><span className="field-label">任务设置</span><div className="segmented">{['single','multi'].map(v=><button key={v} disabled={convertBusy} className={taskMode===v?'active':''} onClick={()=>setTaskMode(v)}>{v==='single'?'单任务':'多任务'}</button>)}</div></div>{taskMode==='single'?<Field label="任务提示词" wide><textarea value={convertPrompt} placeholder="填写任务提示词" disabled={convertBusy} onChange={e=>setConvertPrompt(e.target.value)}/></Field>:<div className="wide task-mapping"><div className="mapping-head"><span>轨迹范围（0 开始）</span><span>任务提示词</span></div>{taskRows.map((r,i)=><div className="mapping-row" key={i}><input aria-label={`任务${i+1}轨迹范围`} value={r.range} disabled={convertBusy} onChange={e=>setTaskRows(rows=>rows.map((x,j)=>i===j?{...x,range:e.target.value}:x))}/><input aria-label={`任务${i+1}提示词`} placeholder="填写提示词" value={r.prompt} disabled={convertBusy} onChange={e=>setTaskRows(rows=>rows.map((x,j)=>i===j?{...x,prompt:e.target.value}:x))}/><button className="icon-btn" aria-label={`删除任务${i+1}`} disabled={convertBusy||taskRows.length===1} onClick={()=>setTaskRows(rows=>rows.filter((_,j)=>i!==j))}><DeleteOutlined aria-hidden="true"/></button></div>)}<Btn icon={PlusOutlined} disabled={convertBusy} onClick={()=>setTaskRows(rows=>[...rows,{range:'',prompt:''}])}>添加任务</Btn></div>}<div className="info-note wide"><SafetyCertificateOutlined aria-hidden="true"/>任务范围须完整覆盖按目录名排序的全部轨迹，保持训练与推理的动作表示一致。</div><div className="form-actions wide">{convertBusy?<Btn kind="danger-outline" disabled={busy} onClick={()=>control('conversion','stop')}>取消转换</Btn>:<Btn kind="primary" icon={SwapOutlined} disabled={!online||busy||collectBusy||!source.trim()||!destination.trim()||!convertPromptReady} onClick={beginConvert}>开始转换</Btn>}</div></div></Panel><div className="stack"><Panel title="源数据概览" icon={AppstoreOutlined}><div className="dataset-summary"><div className="dataset-icon"><FolderOpenOutlined aria-hidden="true"/></div><div><h3>{source.split('/').filter(Boolean).at(-1)||'未选择目录'}</h3><span className="subtle">原始 Xtrainer 数据</span></div></div><div className="detail-grid"><div><span>轨迹数量</span><b>{sourceData.count} episodes</b></div><div><span>总帧数</span><b>{sourceData.frames.toLocaleString()} frames</b></div><div><span>图像通道</span><b>top / left / right</b></div><div><span>目标内容</span><b>Parquet + MP4</b></div></div></Panel><Panel title="转换进度" icon={ClockCircleOutlined} extra={taskBadge(conversion)}><div className="panel-body"><div className="progress-label"><span>LeRobot 数据集生成</span><b>{Math.round(conversion.progress||0)}%</b></div><Progress value={conversion.progress||0}/><p className="parameter-note">三路视频均完成后计为一条轨迹；元信息写入完成后总进度显示 100%。错误详情见运行日志。</p>{conversion.state==='done'&&conversion.config?.destination&&<Btn kind="primary full" onClick={()=>{setTrainDataset(conversion.config.destination);navigate('training')}}>使用此数据集训练</Btn>}</div></Panel></div></div>}
 {page==='training'&&<div className="content-split training-split"><Panel title="训练配置" icon={ExperimentOutlined} extra={<Btn icon={DownloadOutlined} onClick={()=>download('training-config.json',JSON.stringify(trainPayload(),null,2))}>导出配置</Btn>}><div className="panel-body form-grid"><div className="wide"><span className="field-label">策略模型</span><div className="policy-picker">{['ACT','π0.5'].map(p=><button key={p} disabled={trainBusy} className={policy===p?'active':''} onClick={()=>setPolicy(p)}><strong>{p}</strong><span>{p==='ACT'?'高效动作模仿学习':'视觉语言动作模型'}</span>{policy===p&&<CheckCircleFilled aria-hidden="true"/>}</button>)}</div></div><fieldset className="config-fields wide" disabled={trainBusy}><div className="wide"><span className="field-label">运行位置</span><div className="segmented"><button className={trainMode==='local'?'active':''} onClick={()=>setTrainMode('local')}><DesktopOutlined aria-hidden="true"/>本地训练</button><button className={trainMode==='remote'?'active':''} onClick={()=>setTrainMode('remote')}><CloudServerOutlined aria-hidden="true"/>远程训练</button></div></div>{trainMode==='remote'&&<div className="remote-box wide"><div className="form-grid">{[['host','服务器地址'],['user','用户名'],['port','SSH 端口']].map(([key,label])=><Field label={label} key={key}><input value={remote[key]} onChange={e=>setRemote({...remote,[key]:e.target.value})}/></Field>)}
          <Field label="SSH 密码"><input type="password" autoComplete="off" value={remotePassword} placeholder="留空用 SSH 密钥" onChange={e=>setRemotePassword(e.target.value)}/></Field>
          {[['python','远程 Python 路径'],['root','远程项目目录'],['path','远程数据集目录']].map(([key,label])=><Field key={key} label={label} wide>
           <PathPicker label={label} kind={key==='python'?'file':'directory'} value={remote[key]} disabled={trainBusy} remote={remote} sshPassword={remotePassword} onChange={path=>setRemote(current=>({...current,[key]:path}))}/>
          </Field>)}</div><div className="remote-test"><span className="subtle">支持密码或 SSH 密钥登录</span><Btn disabled={!online||busy||!remoteConnected||activeTask('remote_check')} onClick={()=>action('/api/training/check-remote',{remote,...remoteAuth()})}>测试连接</Btn></div>{tasks.remote_check&&<div className="parameter-note">连接测试：{statusText[tasks.remote_check.state]}</div>}</div>}<Field label={trainMode==='local'?'训练数据集目录':'本地参考数据集目录'} wide><PathPicker label={trainMode==='local'?'训练数据集目录':'本地参考数据集目录'} value={trainDataset} disabled={trainBusy} onChange={setTrainDataset}/></Field>{policy==='π0.5'&&<Field label={trainMode==='local'?'预训练权重目录':'远程预训练权重目录'} wide>{trainMode==='local'?<PathPicker label="预训练权重目录" value={pretrained} disabled={trainBusy} onChange={setPretrained}/>:<PathPicker label="远程预训练权重目录" value={remotePretrained} disabled={trainBusy} remote={remote} sshPassword={remotePassword} onChange={setRemotePretrained}/>}</Field>}<Field label="实验名称" wide><input value={job} placeholder="填写实验名称" onChange={e=>setJob(e.target.value)}/></Field><Field label={trainMode==='local'?'输出目录':'远程输出目录'} wide>{trainMode==='local'?<PathPicker label="输出目录" value={output} disabled={trainBusy} onChange={setOutput}/>:<PathPicker label="远程输出目录" value={remoteOutput} disabled={trainBusy} remote={remote} sshPassword={remotePassword} onChange={setRemoteOutput}/>}</Field>{[['batch','Batch size'],['steps','训练步数'],['workers','Data workers'],['chunk','Chunk size']].map(([key,label])=><Field label={label} key={key}><input type="number" min={key==='workers'?0:1} value={trainParams[key]} onChange={e=>setTrainParams({...trainParams,[key]:e.target.value})}/></Field>)}<button className="advanced-button wide" onClick={()=>setAdvanced(v=>!v)}>高级参数<DownOutlined aria-hidden="true" rotate={advanced?180:0}/></button>{advanced&&<>{[['save','保存间隔'],['log','日志间隔']].map(([key,label])=><Field label={label} key={key}><input type="number" min="1" value={trainParams[key]} onChange={e=>setTrainParams({...trainParams,[key]:e.target.value})}/></Field>)}<div className="parameter-note wide">π0.5 使用 bfloat16；绝对动作；不上传 Hub。</div></>}</fieldset>{trainMode==='remote'&&transferPanel()}<div className="form-actions wide">{train.state==='running'?<Btn disabled={busy} onClick={()=>control('training','pause')}>暂停训练</Btn>:<Btn kind="primary" disabled={!online||busy||['starting','stopping'].includes(train.state)||(train.state!=='paused'&&(!trainPathsReady||!job.trim()))} onClick={beginTrain}>{train.state==='paused'?'继续训练':'启动训练'}</Btn>}{trainBusy&&<Btn kind="danger-outline" disabled={busy} onClick={()=>control('training','stop')}>终止训练</Btn>}</div></div></Panel><div className="stack"><Panel title="训练监控" icon={ThunderboltOutlined} extra={taskBadge(train)}><div className="panel-body"><div className="progress-label"><span>训练进度</span><b>{train.telemetry?.step||0} / {runSteps}</b></div><Progress value={train.progress||0}/><div className="training-stats"><div><span>当前 Loss</span><b>{train.curve?.at(-1)?.loss?.toFixed(4)??'—'}</b></div><div className="training-time-block"><span>耗时 / 预计总时长</span><b className="training-time-value" title={trainingTiming.explanation}><span>{formatDuration(trainingTiming.elapsedSeconds)}</span><span className={trainingTiming.totalSeconds==null?'training-time-pending':''}>/ {trainingTiming.totalSeconds==null?trainingTiming.reason:formatDuration(trainingTiming.totalSeconds)}</span></b></div><div><span>{trainMode==='local'?'GPU 显存':'远程显存'}</span><b>{trainMode==='local'&&gpu?(gpu.used/1024).toFixed(1):'—'}<small> GB</small></b></div></div></div><div className="chart-heading"><span><span className="legend-dot"/>训练 Loss</span><span className="subtle">{runConfig.job||'训练日志实时解析'}</span></div><div className="chart-wrap">{train.curve?.length?<ResponsiveContainer width="100%" height={220}><LineChart data={train.curve}><CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e9eff5"/><XAxis dataKey="step" tick={{fontSize:11,fill:'#8b9aad'}} tickLine={false} axisLine={false}/><YAxis tick={{fontSize:11,fill:'#8b9aad'}} tickLine={false} axisLine={false} width={38}/><Tooltip/><Line dataKey="loss" name="Loss" stroke="#0879f9" strokeWidth={2} dot={false} isAnimationActive={false}/></LineChart></ResponsiveContainer>:<div className="empty">等待训练日志中的 Loss 数据</div>}</div></Panel><Panel title="运行资源" icon={CloudServerOutlined}><div className="panel-body"><div className="resource-heading"><DesktopOutlined aria-hidden="true"/><div><b>{trainMode==='local'?'本地训练节点':'远程训练节点'}</b><span>{trainMode==='local'?gpu?.name||'GPU 指标不可用':remote.host||'尚未配置'}</span></div></div>{trainMode==='local'?[['GPU 利用率',gpu?.utilization],['显存使用率',gpu?100*gpu.used/gpu.total:null],['CPU 利用率',snapshot?.resources?.cpu]].map(([label,value])=><div className="resource-bar" key={label}><div><span>{label}</span><b>{value==null?'—':value.toFixed(1)+'%'}</b></div><Progress value={value||0}/></div>):<div className="parameter-note">远程训练日志通过 SSH 返回；GPU 资源指标请在服务器查看。</div>}<div className="parameter-note">{datasetInfo?.total_episodes?`本地参考数据集：${datasetInfo.total_episodes} 条 / ${datasetInfo.total_frames} 帧`:'所选本地目录尚无可用 LeRobot 元数据'}</div></div></Panel>{train.state==='done'&&runMode==='local'&&runConfig.output&&<Btn kind="primary" onClick={()=>{setInferPolicy(runPolicy);setCheckpoint(runConfig.output+'/checkpoints/last/pretrained_model');navigate('inference')}}>使用检查点进行推理</Btn>}</div></div>}
 {page==='inference'&&<div className="content-split"><div className="stack">{cameraPanel()}{jointPanel()}{robotToolsPanel()}</div><div className="stack"><Panel title="推理配置" icon={SettingOutlined} extra={taskBadge(infer)}><div className="panel-body form-grid"><Field label="策略模型" wide><select value={inferPolicy} disabled={inferBusy} onChange={e=>setInferPolicy(e.target.value)}><option>ACT</option><option>π0.5</option></select></Field>{inferPolicy==='π0.5'&&<div className="info-note wide">π0.5 推理接口已预留，本版本暂未接入。训练可使用 π0.5。</div>}<Field label="模型权重目录" wide><PathPicker label="模型权重目录" value={checkpoint} disabled={inferBusy} onChange={setCheckpoint}/></Field><Field label="计算设备"><select value={device} disabled={inferBusy} onChange={e=>setDevice(e.target.value)}><option value="cuda">CUDA · 本地 GPU</option><option value="cpu">CPU</option></select></Field><Field label="控制频率"><select value={inferFps} disabled={inferBusy} onChange={e=>setInferFps(e.target.value)}><option value="25">25 Hz</option><option value="20">20 Hz</option></select></Field><Field label="动作表示" wide><select value={actionMode} disabled={inferBusy} onChange={e=>setActionMode(e.target.value)}><option value="abs">绝对关节位置</option><option value="delta">关节增量（夹爪保持绝对值）</option></select></Field><label className="check-field wide"><input type="checkbox" checked={autoStateCenter} disabled={inferBusy} onChange={e=>{setAutoStateCenter(e.target.checked);setInferChecked(false)}}/><span>自动关联数据集起始位姿<small>优先读取权重训练数据集的 doc/state_center.json</small></span></label><Field label="起始位姿 JSON" wide hint={autoStateCenter?(poseResolving?'正在关联数据集起始位姿…':poseHint):'选择本机起始位姿 JSON 文件'}><PathPicker label="起始位姿 JSON" value={stateCenter} readOnly={autoStateCenter} disabled={inferBusy} kind="file" suffix=".json" placeholder="选择起始位姿 JSON" onChange={setStateCenter}/></Field><label className="check-field wide"><input type="checkbox" checked={initialPose} disabled={inferBusy} onChange={e=>setInitialPose(e.target.checked)}/><span>从数据集代表性起始位姿开始<small>位姿文件必须匹配当前权重</small></span><button className="text-button" disabled={inferBusy||toolsBusy||busy||!poseReady||inferPolicy!=='ACT'} onClick={async()=>{setDialog('pose');await action('/api/pose',inferencePayload())}}>预览</button></label><div className="info-note wide"><SafetyCertificateOutlined aria-hidden="true"/>启动后会连接双臂并发送模型动作。先完成相机预览和运行前检查。</div><div className="form-actions wide"><Btn icon={CheckCircleFilled} disabled={!online||busy||inferBusy||toolsBusy||!poseReady||activeTask('preflight')||inferPolicy!=='ACT'} onClick={checkInference}>{activeTask('preflight')?'检查中…':'运行前检查'}</Btn>{!inferBusy?<Btn kind="primary" icon={PlayCircleOutlined} disabled={!online||busy||!checked||inferPolicy!=='ACT'} onClick={()=>setDialog('start-inference')}>启动推理</Btn>:<Btn icon={infer.state==='paused'?PlayCircleOutlined:PauseCircleOutlined} disabled={busy||!infer.telemetry?.step||infer.state==='stopping'} onClick={()=>control('inference',infer.state==='paused'?'resume':'pause')}>{infer.state==='paused'?'继续':'暂停'}</Btn>}</div><Btn kind="danger full wide" icon={StopOutlined} disabled={!inferBusy||busy||infer.state==='stopping'} onClick={()=>control('inference','stop')}>停止运行</Btn></div></Panel><Panel title="运行状态" icon={ThunderboltOutlined}><div className="detail-grid"><div><span>已执行步数</span><b>{infer.telemetry?.step??0}</b></div><div><span>Chunk size</span><b>{infer.telemetry?.chunk??'—'}</b></div><div><span>最大关节偏差</span><b>{infer.telemetry?.max_error_deg?.toFixed(2)??'—'}°</b></div><div><span>运行前检查</span><b className={checked?'text-green':''}>{activeTask('preflight')?'检查中':checked?'通过':preflight.state==='failed'?'失败':'未检查'}</b></div></div></Panel></div></div>}
 <Panel title="运行日志" icon={CodeOutlined} extra={<div className="inline-controls"><span className="subtle">{logs.length} 条</span><button className="text-button" onClick={()=>download('xtrainer.log',logs.map(l=>`[${l.time}] [${l.kind}] [${l.level}] ${l.text}`).join('\n'),'text/plain')}>导出</button><button className="text-button" onClick={()=>setLogAfter(snapshot?.logs?.at(-1)?.id||0)}>清空显示</button><button className="icon-btn" aria-label={logOpen?'收起日志':'展开日志'} onClick={()=>setLogOpen(v=>!v)}><DownOutlined aria-hidden="true" rotate={logOpen?180:0}/></button></div>} className="log-panel">{logOpen&&<div className="log-output" role="log" aria-label="运行日志">{logs.length?logs.slice(-12).map(l=><div key={l.id}><time>{l.time}</time><span className="log-level">{l.kind}</span><span className={l.level==='ERROR'?'text-error':''}>{l.text}</span></div>):<div className="subtle">暂无日志</div>}</div>}</Panel><footer className="footer"><span>XTRAINER WORKSPACE · V 0.2.0</span><span>本地任务服务 · 设备操作由用户显式启动</span></footer>
 </main></div>
 {toast&&<div className="toast" role="status"><CheckCircleFilled aria-hidden="true"/>{toast}</div>}
 {isModal&&<div className="modal-backdrop" onClick={closeModal}><section className="modal" role="dialog" aria-modal="true" aria-label={dialogTitle||'工作台对话框'} onClick={e=>e.stopPropagation()}><div className="modal-head"><h3>{dialogTitle}</h3><button className="icon-btn" aria-label="关闭对话框" onClick={closeModal}><CloseOutlined aria-hidden="true"/></button></div>
 {selectedEpisode?<><div className="detail-grid"><div><span>轨迹编号</span><b>{selectedEpisode.id}</b></div><div><span>帧数</span><b>{selectedEpisode.frames}</b></div><div><span>任务</span><b>{selectedEpisode.task}</b></div><div><span>状态</span><b>{selectedEpisode.status}</b></div></div>{episodeImages(selectedEpisode)}<p className="subtle">该轨迹各视角的首帧。</p></>:dialog==='hand-debug'?<><div className="script-caption"><CodeOutlined aria-hidden="true"/>主手按键调试 · {taskBadge(debug)}</div><p>使用实体主手 A 键短按锁定或解锁。此处显示按键读数与锁定指令状态。</p><div className="hand-debug-grid">{['左主手','右主手'].map((name,i)=><div className="hand-debug-card" key={name}><div><b>{name}</b><Badge tone={debug.telemetry?.hand_locked?.[i]===false?'blue':'gray'}>{debug.telemetry?.hand_locked?debug.telemetry.hand_locked[i]?'已锁定':'已解锁':'等待读取'}</Badge></div><ApiOutlined aria-hidden="true"/><span className="subtle">按键：{debug.telemetry?.keys?.[i]?.join(' / ')||'—'}</span></div>)}</div><div className="form-actions"><Btn kind="primary" disabled={!activeTask('debug')||busy} onClick={async()=>{if(await control('debug','stop'))closeModal()}}>结束调试</Btn></div><p className="subtle">关闭弹窗不会停止进程；结束调试后再进行标定或采集。</p></>:dialog==='calibration'?<><div className="script-caption"><CodeOutlined aria-hidden="true"/>2_get_offset.py · {taskBadge(calibration)}</div><p>将左右主手摆到配置指定的标定姿态，读取偏移量后确认保存。</p><label className="check-field calibration-ready"><input type="checkbox" checked={calibrationReady} onChange={e=>setCalibrationReady(e.target.checked)}/><span>确认主手已摆到标定姿态</span></label>{calibration.state==='done'&&calibration.result&&<div className="calibration-preview"><div className="table-wrap"><table><thead><tr><th>主手</th>{[1,2,3,4,5,6].map(n=><th key={n}>J{n}</th>)}</tr></thead><tbody>{['HAND_LEFT','HAND_RIGHT'].map((name,i)=><tr key={name}><td>{i===0?'左':'右'}主手</td>{calibration.result[name]?.offsets?.map((v,j)=><td key={j}>{v.toFixed(2)}</td>)}</tr>)}</tbody></table></div><small>关节偏移 · rad</small><div className="calibration-grippers">{['HAND_LEFT','HAND_RIGHT'].map((name,i)=><span key={name}>{i===0?'左':'右'}主手夹爪：{calibration.result[name]?.gripper?.join(' / ')}（ID / 闭合° / 张开°）</span>)}</div></div>}<div className="info-note">保存将更新 dobot_settings.ini，旧配置自动备份。</div><div className="form-actions"><Btn disabled={!calibrationReady||busy||serialBusy} onClick={()=>action('/api/calibration/read')}>读取标定值</Btn><Btn kind="primary" disabled={busy||calibration.state!=='done'||!calibration.result} onClick={saveCalibration}>保存标定</Btn></div></>:dialog==='upload-dataset'||dialog==='download-checkpoint'?transferDialog():dialog==='settings'?<>
  <div className="form-grid">
   <Field label="数采和推理 Conda 环境" wide hint={hardwareCondaLocked?'停止相机预览和正在使用数采环境的任务后可修改。':'选到 dobot_xtrainer 这一层，目录内应有 bin/python。'}>
    <PathPicker label="数采和推理 Conda 环境" value={condaEnvDir} disabled={!savedCameras||busy||hardwareCondaLocked} onChange={setCondaEnvDir}/>
   </Field>
   <Field label="训练 Conda 环境" wide hint={trainingCondaLocked?'停止本机训练后可修改。':'选到 lerobot 这一层，目录内应有 bin/python，用于本机训练。'}>
    <PathPicker label="训练 Conda 环境" value={trainingCondaEnvDir} disabled={!savedCameras||busy||trainingCondaLocked} onChange={setTrainingCondaEnvDir}/>
   </Field>
   <Field label="电脑密码" wide>
    <input type="password" autoComplete="new-password" value={devicePasscode} placeholder="留空保留当前密码"
     disabled={!savedCameras||busy||passcodeLocked} onChange={e=>setDevicePasscode(e.target.value)}/>
   </Field>
   {CAMERA_SETTINGS.map(([name,label])=>
    <Field key={name} label={label} wide>
     <input value={cameraDraft[name]||''} placeholder="输入相机序列号" autoComplete="off" maxLength={64}
      disabled={!savedCameras||busy||cameraSettingsLocked} onChange={e=>setCameraDraft({...cameraDraft,[name]:e.target.value})}/>
    </Field>
   )}
   {!savedCameras&&<div className="parameter-note wide" role="status">{deviceSettingsError||'正在读取设备配置…'}</div>}
   {cameraSettingsLocked&&<div className="parameter-note wide">停止相机预览、采集或推理任务后可修改相机序列号。</div>}
   {passcodeLocked&&<div className="parameter-note wide">结束设备任务后可修改电脑密码。</div>}
   {savedWorkspace&&<section className="workspace-settings wide" aria-label="工作台空间范围">
    <h4>工作台空间范围 <span>mm</span></h4>
    <p>用于采集时的主从跟随范围保护，保存后下次启动采集生效。</p>
    {WORKSPACE_GROUPS.map(([group,fields])=><fieldset key={group} disabled={busy||collectBusy}>
     <legend>{group}</legend>
     <div className="workspace-bounds">
      {fields.map(([name,label])=><Field key={name} label={label}>
       <input type="number" step="any" aria-label={group+' '+label} value={workspaceDraft[name]??''}
        onChange={e=>setWorkspaceDraft({...workspaceDraft,[name]:e.target.value})}/>
      </Field>)}
     </div>
    </fieldset>)}
    {collectBusy&&<p>停止采集后可修改范围。</p>}
    {changingWorkspace&&!validWorkspace&&<p role="status">请填写有效数值，最小值须小于最大值。</p>}
   </section>}
  </div>
  <div className="form-actions"><Btn kind="primary" disabled={busy||!online||!canSaveSettings} onClick={saveSettings}>保存配置</Btn></div>
 </>:dialog==='help'?<><ol className="help-list"><li><b>采集</b><p>按需预览相机画面、识别串口、调试和标定。工作台会在使能前检查三路相机的新帧。开始采集会启动机器人并初始化；之后 A 键控制跟随，B 键开始/结束每条录制。整场完成后点击停止采集。</p></li><li><b>转换</b><p>选择原始目录、新输出目录和任务提示词，转换结束后进入训练。</p></li><li><b>训练</b><p>本地支持 ACT / π0.5。远程须配置 SSH 密码或密钥，以及远程项目、数据集、环境和输出目录。</p></li><li><b>推理</b><p>ACT 权重先做运行前检查，再确认启动。π0.5 推理接口暂未接入。暂停会停止发送新动作，继续时重新读取观测并预测。</p></li></ol></>:dialog==='notifications'?<><p>{online?'本地后端服务已连接。':'本地后端未连接。'}</p><p>失败任务详情请查看运行日志；设备和任务不会自动启动。</p></>:dialog==='pose'?<><div className="script-caption">{taskBadge(pose)}</div>{pose.state==='done'&&pose.result?<><p>代表轨迹：{pose.result.episode||'指定姿态'}</p>{pose.result.rows.map(row=><div className="pose-row" key={row.arm}><b>{row.arm}</b><p>当前：{row.current.map(v=>v.toFixed(2)).join(' / ')}</p><p>目标：{row.target.map(v=>v.toFixed(2)).join(' / ')}</p><p>差值：{row.delta.map(v=>v.toFixed(2)).join(' / ')}</p></div>)}<div className="info-note">{pose.result.note}</div></>:<p>{pose.state==='failed'?'读取失败，请查看运行日志。':'正在读取双臂角度…'}</p>}</>:dialog==='start-collection'?<><p>将先检查三路相机的新画面。三路就绪后启动双臂服务和采集程序。</p><div className="info-note"><SafetyCertificateOutlined aria-hidden="true"/>现有脚本会使能双臂、操作夹爪并恢复采集初始姿态。确认设备与工作区就绪后启动。</div><p>随后等待主手 B 键录制，每次开始录制会创建独立轨迹目录。</p><p className="collection-save-path">轨迹保存到 {collectionDataPath}</p><div className="form-actions"><Btn onClick={closeModal}>取消</Btn><Btn kind="primary" disabled={busy||!collectPath} onClick={beginCollection}>确认启动采集</Btn></div></>:<><p>即将启动 <b>{inferPolicy}</b> 并向双臂发送模型动作。</p><div className="confirm-summary"><span>初始位姿</span><b>{initialPose?'先恢复到数据集代表性起点':'保持当前位姿'}</b></div><div className="form-actions"><Btn onClick={closeModal}>取消</Btn><Btn kind="primary" disabled={busy} onClick={beginInference}>确认启动推理</Btn></div></>}
 </section></div>}
 </div>
}
