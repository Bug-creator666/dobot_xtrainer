// All actions are intercepted; no motion requests reach the live service.
import assert from 'node:assert/strict';
import { chromium } from '/usr/lib/chatgpt/resources/cua_node/lib/node_modules/playwright/index.mjs';
const origin=process.env.QA_URL||'http://127.0.0.1:4173';
const browser=await chromium.launch({executablePath:'/opt/google/chrome/chrome',headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1920,height:1300}});
const live=await(await context.request.get(origin+'/api/status')).json();
const tasks={},writes=[],errors=[];
const episode='/home/dobot/datasets/dataset_test/collect_data/20261120153649';
let sequence=0;
const task=(kind,config,telemetry={})=>({id:kind+'-'+ ++sequence,state:'running',started:Date.now()/1000,config,telemetry});
await context.route('**/api/**',async route=>{
 const req=route.request(),path=new URL(req.url()).pathname;
 if(req.method()==='GET'){
  if(path==='/api/status')return route.fulfill({json:{...live,tasks,logs:[],cameras:{},settings:{...live.settings,state_center:'/tmp/dataset/doc/state_center.json'}}});
  if(path==='/api/episodes')return route.fulfill({json:{episodes:[],count:0,frames:0}});
  if(path==='/api/dataset')return route.fulfill({json:{info:null}});
  if(path==='/api/inference/start-pose')return route.fulfill({json:{path:'/tmp/dataset/doc/state_center.json',dataset_root:'/tmp/dataset',source:'conversion'}});
  throw Error('Unexpected read '+path);
 }
 const data=req.postDataJSON();writes.push({path,data});
 if(path==='/api/config')return route.fulfill({json:{ok:true}});
 if(path==='/api/robot/reset'){tasks.reset=task('reset',data,{phase:'moving',stage:1,total_stages:2});return route.fulfill({json:tasks.reset});}
 if(path==='/api/replay/inspect'){
  if(data.episode==='/tmp/invalid-episode')return route.fulfill({status:400,json:{error:'请选择包含 observation 的单条原始轨迹目录'}});
  tasks.replay_inspect={...task('replay_inspect',data),state:'done',result:{frames:171,fps:25,duration:6.84}};
  return route.fulfill({json:tasks.replay_inspect});
 }
 if(path==='/api/replay/start'){tasks.replay=task('replay',data,{phase:'aligning',total_frames:171,completed_frames:0});return route.fulfill({json:tasks.replay});}
 if(path==='/api/tasks/control'){assert.equal(data.op,'stop');tasks[data.kind].state='cancelled';return route.fulfill({json:tasks[data.kind]});}
 throw Error('Unexpected write '+path);
});
try{
 const page=await context.newPage();page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(String(e)));
 await page.goto(origin);await page.locator('nav').getByRole('button',{name:'模型推理',exact:true}).click();
 const reset=page.locator('.robot-tool-card').filter({has:page.getByRole('heading',{name:'重置机械臂',exact:true})});
 const replay=page.locator('.robot-tool-card').filter({has:page.getByRole('heading',{name:'轨迹复现',exact:true})});
 const resetStart=reset.getByRole('button',{name:'重置机械臂',exact:true}),start=replay.getByRole('button',{name:'开始复现',exact:true});
 await resetStart.waitFor();assert.equal(writes.filter(x=>x.path!=='/api/config').length,0);
 assert.equal(await reset.getByRole('spinbutton').count(),0);
 assert.equal(await replay.getByRole('textbox',{name:'原始轨迹目录',exact:true}).inputValue(),'');
 assert(await start.isDisabled());
 await replay.getByRole('textbox',{name:'原始轨迹目录',exact:true}).fill(episode);
 async function simplified(){
  assert.equal(await replay.getByRole('combobox').count(),0);
  assert.equal(await replay.getByRole('spinbutton').count(),0);
  assert.equal(await replay.locator('.tool-summary,.tool-status,.progress').count(),0);
  assert.equal(await replay.getByText('选择一条含 observation 文件夹的原始轨迹',{exact:true}).count(),0);
 }
 await simplified();
 await resetStart.click();await reset.getByText('恢复位姿 1 / 2',{exact:true}).waitFor();assert(await start.isDisabled());
 assert.deepEqual(writes.findLast(x=>x.path==='/api/robot/reset').data,{speed:100});
 await reset.getByRole('button',{name:'停止重置',exact:true}).click();await reset.getByText('已停止',{exact:true}).first().waitFor();
 await replay.getByRole('button',{name:'读取轨迹',exact:true}).click();
 await page.waitForFunction(()=>[...document.querySelectorAll('.tool-replay-actions button')].find(b=>b.textContent==='读取轨迹')?.disabled===false);
 await simplified();await start.click();await replay.getByText('运行中',{exact:true}).waitFor();
 assert.deepEqual(writes.findLast(x=>x.path==='/api/replay/start').data,{episode,source:'state',fps:null});
 assert(await resetStart.isDisabled());assert(await replay.getByRole('textbox',{name:'原始轨迹目录',exact:true}).isDisabled());
 tasks.replay.telemetry={phase:'playing',total_frames:171,completed_frames:57};
 await page.waitForTimeout(1100);await simplified();
 await replay.getByRole('button',{name:'停止复现',exact:true}).click();await replay.getByText('已停止',{exact:true}).waitFor();
 await start.click();tasks.replay.state='done';await replay.getByText('已完成',{exact:true}).waitFor();
 for(const width of [1920,1440,390]){await page.setViewportSize({width,height:1300});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Overflow '+width);}
 await replay.getByRole('textbox',{name:'原始轨迹目录',exact:true}).fill('/tmp/invalid-episode');
 await replay.getByRole('button',{name:'读取轨迹',exact:true}).click();await page.getByText('请选择包含 observation 的单条原始轨迹目录',{exact:true}).waitFor();
 assert.deepEqual(errors,[]);
 console.log(JSON.stringify({status:'passed',checks:['only path and actions remain','inspection summary hidden','progress hidden while active','state/automatic FPS defaults','start/stop preserved','robot task exclusivity','error feedback','responsive 1920/1440/390'],pageErrors:errors},null,2));
}finally{await browser.close()}
