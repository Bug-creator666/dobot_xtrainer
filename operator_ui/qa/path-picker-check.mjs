// Isolated, read-only fixture server. No request can reach the robot service.
import assert from 'node:assert/strict';
import {mkdtempSync,mkdirSync,writeFileSync,existsSync,readFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {chromium} from '/usr/lib/chatgpt/resources/cua_node/lib/node_modules/playwright/index.mjs';

const ui=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const fixture=mkdtempSync(path.join(tmpdir(),'xtrainer-paths-'));
for(const name of ['dataset','数据集二','doc','.hidden','bulk','ckpt/pretrained_model','env/bin','envs/dobot_xtrainer','envs/lerobot'])mkdirSync(path.join(fixture,name),{recursive:true});
for(let n=0;n<205;n++)mkdirSync(path.join(fixture,'bulk',`episode${String(n).padStart(3,'0')}`));
writeFileSync(path.join(fixture,'doc','state_center.json'),'{}');
writeFileSync(path.join(fixture,'doc','ignore.txt'),'fixture');
writeFileSync(path.join(fixture,'env','bin','python'),'fixture');
const python=`
import importlib.util,sys,json
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs
ui=Path(sys.argv[1]);fixture=Path(sys.argv[2]);sys.path.insert(0,str(ui/'backend'))
from filesystem import browse_paths
spec=importlib.util.spec_from_file_location('preview',Path.home()/'.codex/skills/xtrainer-operator-ui/scripts/preview_server.py')
preview=importlib.util.module_from_spec(spec);spec.loader.exec_module(preview)
preview.SETTINGS.update(collection_root=str(fixture/'dataset/collect_data'),dataset_root=str(fixture/'dataset'),checkpoint=str(fixture/'ckpt'),state_center=str(fixture/'doc/state_center.json'),hardware_python=str(fixture/'env/bin/python'),training_python=str(fixture/'env/bin/python'))
class Handler(preview.Handler):
 def do_GET(self):
  url=urlparse(self.path);q=parse_qs(url.query)
  if url.path=='/api/filesystem':
   try:return self.send(200,browse_paths(q.get('path',[''])[0],kind=q.get('kind',['directory'])[0],suffix=q.get('suffix',[''])[0],hidden=q.get('hidden',['0'])[0]=='1',search=q.get('search',[''])[0],offset=int(q.get('offset',['0'])[0])))
   except (ValueError,OSError) as e:return self.send(400,{'error':str(e)})
  return super().do_GET()
server=ThreadingHTTPServer(('127.0.0.1',0),Handler);server.static_root=ui/'dist/client';server.daemon_threads=True
print('URL=http://127.0.0.1:'+str(server.server_port),flush=True)
server.serve_forever()
`;
const service=spawn('/home/dobot/miniconda3/bin/python',['-u','-c',python,ui,fixture],{stdio:['ignore','pipe','inherit']});
let browser;
try{
 const origin=await new Promise((resolve,reject)=>{service.stdout.on('data',data=>{const match=String(data).match(/URL=(\S+)/);if(match)resolve(match[1])});service.on('exit',code=>reject(Error('Preview exited '+code)))});
 browser=await chromium.launch({executablePath:'/opt/google/chrome/chrome',headless:true,args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage();
 const errors=[],writes=[],reads=[],remoteReads=[],deviceWrites=[];page.on('pageerror',e=>errors.push(String(e)));
 const condaWrites=[];
 const condaPaths={conda_env_dir:'',training_conda_env_dir:''};
 const deviceCameras={top:'1001',left:'1002',right:'1003'};
 const workspace={left_x_min:-450,left_x_max:290,left_z_min:44,right_x_min:-290,right_x_max:450,right_z_min:42,y_min:-750,y_max:-160};
 const collectionStarts=[];
 const sshRequests=[];
 const transferRequests=[];
 let tasks={},cameraPreview=false;
 const base=await(await context.request.get(origin+'/api/status')).json();
 await context.route('**/api/**',async route=>{
  const req=route.request(),url=new URL(req.url());
  if(url.pathname==='/api/device-settings'){
   if(req.method()==='POST')deviceWrites.push(req.postDataJSON());
   return route.fulfill({json:{camera:deviceCameras,workspace,...condaPaths}});
  }
  if(url.pathname==='/api/config'&&req.method()==='POST'){
   const data=req.postDataJSON();
   if(data.conda_env_dir||data.training_conda_env_dir){
    condaWrites.push(data);Object.assign(condaPaths,data);
    return route.fulfill({json:condaPaths});
   }
  }
  if(url.pathname==='/api/collection/start'&&req.method()==='POST'){
   collectionStarts.push(req.postDataJSON());
   return route.fulfill({json:{state:'starting'}});
  }
  if((url.pathname==='/api/cameras/start'||url.pathname==='/api/cameras/stop')&&req.method()==='POST'){
   cameraPreview=url.pathname.endsWith('/start');
   return route.fulfill({json:tasks.cameras});
  }
  if(url.pathname==='/api/filesystem/remote'){
   const {remote,path:location,kind,hidden,search,offset,ssh_password}=req.postDataJSON();
   remoteReads.push({remote,location,kind});
   sshRequests.push(ssh_password);
   const result=await context.request.get(origin+'/api/filesystem?'+new URLSearchParams({path:location,kind,hidden:hidden?'1':'0',search,offset}));
   return route.fulfill({status:result.status(),json:await result.json()});
  }
  if(url.pathname==='/api/training/check-remote'||url.pathname==='/api/training/start'){
   sshRequests.push(req.postDataJSON().ssh_password);
   return route.fulfill({json:{state:'done'}});
  }
  if(url.pathname==='/api/training/transfer'){
   transferRequests.push(req.postDataJSON());
   return route.fulfill({json:{state:'running'}});
  }
  if(req.method()!=='GET'){writes.push(url.pathname);return route.fulfill({status:405,json:{error:'只读测试禁止操作设备'}})}
  reads.push(url);
  if(url.pathname==='/api/status')return route.fulfill({json:{...base,tasks,camera_preview:cameraPreview}});
  return route.continue();
 });
 page.setDefaultTimeout(10000);
 await page.goto(origin);
 const field=name=>page.getByRole('textbox',{name,exact:true});
 const picker=name=>page.getByRole('dialog',{name:'选择'+name,exact:true});
 async function open(name,directory=fixture,remote=false){
  const rootRequest=page.waitForRequest(req=>{
   const url=new URL(req.url());
   return remote
    ? url.pathname==='/api/filesystem/remote'&&req.postDataJSON().path==='/'
    : url.pathname==='/api/filesystem'&&url.searchParams.get('path')==='/';
  });
  await page.getByRole('button',{name:'选择'+name,exact:true}).click();
  await rootRequest;
  const pop=picker(name);
  for(const part of directory.split('/').filter(Boolean)){
   await pop.getByRole('button',{name:part,exact:true}).dblclick();
  }
  await pop.locator('.path-entry-row').first().waitFor();
  return pop;
 }
 async function nav(name){await page.locator('nav').getByRole('button',{name,exact:true}).click()}
 async function close(pop){await pop.getByRole('textbox',{name:'筛选文件和文件夹'}).press('Escape')}
 async function confirm(pop){await pop.getByRole('button',{name:'确定',exact:true}).click();await pop.waitFor({state:'hidden'})}
 // The chosen directory is the parent. The dataset name adds one folder below it.
 await page.getByText('本地服务已连接',{exact:true}).waitFor();
 assert.equal(await field('数据集保存目录').inputValue(),'');
 assert.equal(await field('任务描述 / 提示词').inputValue(),'');
 assert(await page.getByRole('button',{name:'开始采集',exact:true}).isDisabled());
 await page.getByText('请填写数据集名称、选择数据集保存目录',{exact:true}).waitFor();
 assert(!reads.some(url=>['/api/episodes','/api/dataset','/api/inference/start-pose'].includes(url.pathname)));
 await field('数据集名称').fill('实验 A');
 let pop=await open('数据集保存目录');
 assert(await pop.getByRole('button',{name:'确定',exact:true}).isDisabled());
 const folder=pop.getByRole('button',{name:'数据集二',exact:true});
 await folder.click();
 assert.equal(await folder.getAttribute('aria-pressed'),'true');
 assert.equal(await field('数据集保存目录').inputValue(),'');
 await confirm(pop);
 const collectionParent=fixture+'/数据集二';
 assert.equal(await field('数据集保存目录').inputValue(),collectionParent);
 assert.equal(await field('数据集名称').inputValue(),'实验 A');
 await page.getByText('轨迹保存到 '+collectionParent+'/实验 A/collect_data',{exact:true}).waitFor();
 await field('数据集名称').fill('../invalid');
 assert(await page.getByRole('button',{name:'开始采集',exact:true}).isDisabled());
 const collectionRoot=collectionParent+'/实验 B';
 const request=page.waitForRequest(req=>{
  const url=new URL(req.url());
  return url.pathname==='/api/episodes'&&url.searchParams.get('root')===collectionRoot+'/collect_data';
 });
 await field('数据集名称').fill('实验 B');await request;
 assert.equal(await field('数据集保存目录').inputValue(),collectionParent);
 assert.equal(await page.locator('.collection-start-hint').count(),0);
 assert(await page.getByRole('button',{name:'启动预览',exact:true}).isVisible());
 await page.getByRole('button',{name:'开始采集',exact:true}).click();
 const collectionDialog=page.getByRole('dialog',{name:'确认启动采集',exact:true});
 await collectionDialog.getByText('轨迹保存到 '+collectionRoot+'/collect_data',{exact:true}).waitFor();
 await collectionDialog.getByRole('button',{name:'确认启动采集',exact:true}).click();
 await collectionDialog.waitFor({state:'hidden'});
 assert.deepEqual(collectionStarts,[{root:collectionRoot,task:'',fps:25}]);
 // Search, pagination and cancel preserve the committed path.
 await nav('数据转换');
 assert.equal(await field('原始数据目录').inputValue(),'');
 assert.equal(await field('输出数据集目录').inputValue(),'');
 assert.equal(await field('任务提示词').inputValue(),'');
 await page.getByRole('button',{name:'多任务',exact:true}).click();
 assert.equal(await field('任务1提示词').inputValue(),'');
 assert.equal(await field('任务2提示词').inputValue(),'');
 await page.getByRole('button',{name:'单任务',exact:true}).click();
 assert(await page.getByRole('button',{name:'开始转换',exact:true}).isDisabled());
 pop=await open('原始数据目录');
 assert.equal(await pop.getByRole('checkbox').count(),0);
 assert.equal(await pop.getByRole('button',{name:'.hidden',exact:true}).count(),0);
 await pop.getByRole('textbox',{name:'筛选文件和文件夹'}).fill('数据集二');
 await pop.getByRole('button',{name:'数据集二',exact:true}).waitFor();
 assert.equal(await pop.locator('.path-entry-row').count(),1);
 await close(pop);assert.equal(await field('原始数据目录').inputValue(),'');
 pop=await open('原始数据目录');
 await pop.getByRole('button',{name:'bulk',exact:true}).dblclick();
 await pop.getByRole('button',{name:'加载更多（200 / 205）'}).click();await pop.getByRole('button',{name:'episode204',exact:true}).waitFor();
 assert.equal(await pop.locator('.path-entry-row').count(),205);
 await pop.getByRole('button',{name:'上一级',exact:true}).click();
 await pop.getByRole('button',{name:'bulk',exact:true}).waitFor();await close(pop);
 // Choose a parent, then append the new output name in the editable field.
 pop=await open('输出数据集目录');
 assert.equal(await pop.getByRole('textbox').count(),1);
 await pop.getByRole('button',{name:'dataset',exact:true}).click();await confirm(pop);
 assert.equal(await field('输出数据集目录').inputValue(),fixture+'/dataset');
 await field('输出数据集目录').fill(fixture+'/dataset/新转换输出');
 assert(!existsSync(fixture+'/dataset/新转换输出'));
 // Desktop and mobile popovers stay inside the viewport.
 for(const width of [1440,390]){
  await page.setViewportSize({width,height:1000});
  await field('原始数据目录').fill(fixture);pop=await open('原始数据目录');
  const box=await pop.boundingBox();assert(box.x>=0&&box.x+box.width<=width,'Popover horizontal overflow');
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Page horizontal overflow');
  if(process.env.QA_SCREENSHOTS)await page.screenshot({path:path.join(process.env.QA_SCREENSHOTS,`paths-${width}.png`)});
  await close(pop);
 }
 await page.setViewportSize({width:1440,height:1000});
 // Remote server paths must never open the local workstation's filesystem.
 await nav('模型训练');assert.equal(await page.locator('.path-toggle').count(),2);
 assert.equal(await field('训练数据集目录').inputValue(),'');
 assert.equal(await field('输出目录').inputValue(),'');
 assert.equal(await field('实验名称').inputValue(),'');
 await page.getByRole('button',{name:'π0.5',exact:false}).click();assert.equal(await page.locator('.path-toggle').count(),3);
 assert.equal(await field('预训练权重目录').inputValue(),'');
 assert(await page.getByRole('button',{name:'启动训练',exact:true}).isDisabled());
 await page.getByRole('button',{name:'远程训练',exact:true}).click();assert.equal(await page.locator('.path-toggle').count(),6);
 assert.equal(await field('实验名称').inputValue(),'');
 for(const name of ['远程 Python 路径','远程项目目录','远程数据集目录','远程预训练权重目录','远程输出目录']){
  assert.equal(await field(name).inputValue(),'');
  assert.equal(await field(name).getAttribute('placeholder'),'选择远程路径');
 }
 await page.getByRole('button',{name:'选择远程项目目录',exact:true}).click();
 await picker('远程项目目录').getByRole('alert').filter({hasText:'请先填写服务器地址'}).waitFor();
 await close(picker('远程项目目录'));assert.equal(remoteReads.length,0);
 await field('服务器地址').fill('training.example');
 await page.getByLabel('SSH 密码',{exact:true}).fill('test-only-password');
 await page.getByRole('button',{name:'测试连接',exact:true}).click();
 pop=await open('远程项目目录',fixture,true);
 await pop.getByRole('button',{name:'dataset',exact:true}).click();await confirm(pop);
 assert.equal(await field('远程项目目录').inputValue(),fixture+'/dataset');
 pop=await open('远程 Python 路径',fixture+'/env/bin',true);
 await pop.getByRole('button',{name:'python',exact:true}).click();await confirm(pop);
 assert.equal(await field('远程 Python 路径').inputValue(),fixture+'/env/bin/python');
 assert.deepEqual(remoteReads[0],{remote:{host:'training.example',user:'dobot',port:22},location:'/',kind:'directory'});
 const downloadEvent=page.waitForEvent('download');
 await page.getByRole('button',{name:'导出配置',exact:true}).click();
 const download=await downloadEvent;
 assert(!readFileSync(await download.path(),'utf8').includes('test-only-password'));
 for(const [name,value] of [['远程数据集目录','/data/dataset'],['远程预训练权重目录','/data/weights'],['远程输出目录','/data/output'],['实验名称','测试训练']]){
  await field(name).fill(value);
 }
 const launch=page.waitForRequest(request=>new URL(request.url()).pathname==='/api/training/start');
 await page.getByRole('button',{name:'启动训练',exact:true}).click();await launch;
 assert(sshRequests.length>2&&sshRequests.every(value=>value==='test-only-password'));
 await page.getByRole('button',{name:'上传数据集',exact:true}).click();
 let transferDialog=page.getByRole('dialog',{name:'上传数据集',exact:true});
 await field('本机数据集目录').fill('/local/data/demo');
 await field('远程保存父目录').fill('/remote/data');
 await transferDialog.getByText('保存到 /remote/data/demo',{exact:true}).waitFor();
 await transferDialog.getByRole('button',{name:'开始上传'}).click();await transferDialog.waitFor({state:'hidden'});
 await page.getByRole('button',{name:'下载权重',exact:true}).click();
 transferDialog=page.getByRole('dialog',{name:'下载权重',exact:true});
 await field('远程权重目录').fill('/remote/checkpoints/last/pretrained_model');
 await field('本机保存父目录').fill('/local/weights');
 await transferDialog.getByText('保存到 /local/weights/pretrained_model',{exact:true}).waitFor();
 await transferDialog.getByRole('button',{name:'开始下载'}).click();await transferDialog.waitFor({state:'hidden'});
 assert.deepEqual(transferRequests.map(({direction,local_path,remote_path,ssh_password})=>({direction,local_path,remote_path,ssh_password})),[
  {direction:'upload',local_path:'/local/data/demo',remote_path:'/remote/data',ssh_password:'test-only-password'},
  {direction:'download',local_path:'/local/weights',remote_path:'/remote/checkpoints/last/pretrained_model',ssh_password:'test-only-password'},
 ]);
 await page.getByRole('button',{name:'本地训练',exact:true}).click();
 tasks={training:{id:'fixture-training',state:'running',started:Date.now()/1000,telemetry:{}}};
 await page.getByRole('button',{name:'选择训练数据集目录',exact:true}).waitFor({state:'visible'});
 await page.waitForFunction(()=>document.querySelector('.path-toggle')?.disabled===true);
 assert(await page.getByRole('button',{name:'选择输出目录',exact:true}).isDisabled());tasks={};
 // JSON picker, auto association lock, and the separate replay directory.
 await nav('模型推理');
 for(const name of ['模型权重目录','起始位姿 JSON','原始轨迹目录'])assert.equal(await field(name).inputValue(),'');
 assert(await page.getByRole('button',{name:'运行前检查',exact:true}).isDisabled());
 pop=await open('起始位姿 JSON',fixture);
 const docFolder=pop.getByRole('button',{name:'doc',exact:true});
 await docFolder.click();assert(await pop.getByRole('button',{name:'确定',exact:true}).isDisabled());
 await docFolder.dblclick();
 await pop.getByRole('button',{name:'state_center.json',exact:true}).waitFor();
 assert.equal(await pop.getByRole('button',{name:'ignore.txt',exact:true}).count(),0);
 await pop.getByRole('button',{name:'state_center.json',exact:true}).click();
 assert.equal(await field('起始位姿 JSON').inputValue(),'');await confirm(pop);
 assert.equal(await field('起始位姿 JSON').inputValue(),fixture+'/doc/state_center.json');
 pop=await open('原始轨迹目录');await close(pop);
 // Settings has a single Conda environment, plus write-only password and device fields.
 await page.getByRole('button',{name:'工作台设置',exact:true}).click();
 const settings=page.getByRole('dialog',{name:'工作台设置',exact:true});
 const top=settings.getByRole('textbox',{name:'顶部相机序列号'});
 await page.waitForFunction(()=>document.querySelector('.modal input[type=password]')?.disabled===false);
 assert.equal(await settings.locator('.path-picker').count(),2);
 assert.deepEqual(await settings.locator('input:not([type=number])').evaluateAll(inputs=>inputs.map(input=>input.value)),['','','',...Object.values(deviceCameras)]);
 assert.equal(await settings.getByLabel('电脑密码').inputValue(),'');
 assert(await settings.getByRole('button',{name:'保存配置'}).isDisabled());
 await top.fill('1004');await settings.getByRole('button',{name:'保存配置'}).click();
 await settings.waitFor({state:'hidden'});
 assert.deepEqual(deviceWrites,[{camera:{top:'1004'}}]);
 await page.getByRole('button',{name:'工作台设置',exact:true}).click();
 await settings.getByLabel('电脑密码').fill('fixture-password');
 await settings.getByRole('button',{name:'保存配置'}).click();await settings.waitFor({state:'hidden'});
 assert.deepEqual(deviceWrites[1],{passcode:'fixture-password'});
 await page.getByRole('button',{name:'工作台设置',exact:true}).click();
 const leftMin=settings.getByRole('spinbutton',{name:'左臂 X 最小值',exact:true});
 await leftMin.waitFor();assert.equal(await leftMin.inputValue(),'-450');
 await leftMin.fill('400');assert(await settings.getByRole('button',{name:'保存配置'}).isDisabled());
 await leftMin.fill('-400');
 await settings.getByRole('button',{name:'保存配置'}).click();await settings.waitFor({state:'hidden'});
 assert.deepEqual(deviceWrites[2],{workspace:{left_x_min:'-400'}});
 await page.getByRole('button',{name:'工作台设置',exact:true}).click();
 const hardwareCondaLabel='数采和推理 Conda 环境',trainingCondaLabel='训练 Conda 环境';
 const condaPicker=await open(hardwareCondaLabel,fixture+'/envs');
 await condaPicker.getByRole('button',{name:'dobot_xtrainer',exact:true}).click();await confirm(condaPicker);
 await settings.getByRole('button',{name:'保存配置'}).click();await settings.waitFor({state:'hidden'});
 assert.deepEqual(condaWrites,[{conda_env_dir:fixture+'/envs/dobot_xtrainer'}]);
 tasks={collection:{id:'fixture-collection',state:'running',config:collectionStarts[0],telemetry:{ready:true}},cameras:{id:'fixture-cameras',state:'running'}};
 await page.reload();
 await page.getByRole('button',{name:'停止采集',exact:true}).waitFor();
 await page.getByRole('button',{name:'启动预览',exact:true}).click();
 await page.getByRole('button',{name:'关闭预览',exact:true}).click();
 await page.getByRole('button',{name:'启动预览',exact:true}).waitFor();
 assert(await page.getByRole('button',{name:'停止采集',exact:true}).isVisible());
 assert.equal(await field('数据集名称').inputValue(),'实验 B');
 assert.equal(await field('数据集保存目录').inputValue(),collectionParent);
 await page.getByRole('button',{name:'工作台设置',exact:true}).click();
 await leftMin.waitFor();assert(await leftMin.isDisabled());
 assert.equal(await field(hardwareCondaLabel).inputValue(),fixture+'/envs/dobot_xtrainer');
 assert(await settings.getByRole('button',{name:'选择'+hardwareCondaLabel,exact:true}).isDisabled());
 const trainingCondaPicker=await open(trainingCondaLabel,fixture+'/envs');
 await trainingCondaPicker.getByRole('button',{name:'lerobot',exact:true}).click();await confirm(trainingCondaPicker);
 await settings.getByRole('button',{name:'保存配置'}).click();await settings.waitFor({state:'hidden'});
 assert.deepEqual(condaWrites,[{conda_env_dir:fixture+'/envs/dobot_xtrainer'},{training_conda_env_dir:fixture+'/envs/lerobot'}]);
 await page.getByRole('button',{name:'工作台设置',exact:true}).click();
 await page.waitForFunction(()=>document.querySelector('.modal input[type=password]')?.disabled===true&&document.querySelector('.modal input[aria-label="训练 Conda 环境"]')?.value.endsWith('/envs/lerobot'));
 assert.equal(await field(hardwareCondaLabel).inputValue(),fixture+'/envs/dobot_xtrainer');
 assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
 console.log(JSON.stringify({status:'passed',checks:['four modules','collection parent and dataset folder are independent','collection submit, recording list and active-task restore','single-click selection and explicit confirmation','search without hidden entries','double-click navigation, parent and pagination','editable output name','JSON selection restricts file type','local/remote distinction','active task disabled controls','device-only settings and write-only passcode','1440/390 responsive'],pageErrors:errors,writes},null,2));
}finally{
 await browser?.close();service.kill('SIGTERM');await new Promise(resolve=>service.once('exit',resolve));rmSync(fixture,{recursive:true,force:true});
}
