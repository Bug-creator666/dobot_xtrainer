// Mock every API, including config persistence; never open hardware or run a model.
import assert from 'node:assert/strict';
import { chromium } from '/usr/lib/chatgpt/resources/cua_node/lib/node_modules/playwright/index.mjs';
const origin=process.env.QA_URL||'http://127.0.0.1:4173';
const browser=await chromium.launch({executablePath:'/opt/google/chrome/chrome',headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1440,height:1080}});
const live=await(await context.request.get(origin+'/api/status')).json();
const errors=[],writes=[],reads=[];
let conversion={id:'old',state:'done',config:{destination:'/tmp/pose-old'}};
let active=false;
await context.route('**/api/**',async route=>{
 const request=route.request(),u=new URL(request.url());
 if(request.method()!=='GET'){
  assert.equal(u.pathname,'/api/config');writes.push(request.postDataJSON());return route.fulfill({json:{ok:true}});
 }
 if(u.pathname==='/api/status')return route.fulfill({json:{...live,logs:[],cameras:{},settings:{...live.settings,checkpoint:'/tmp/model',dataset_root:'/tmp/pose-old'},tasks:{conversion,inference:{id:'infer',state:active?'running':'idle'}}}});
 if(u.pathname==='/api/episodes')return route.fulfill({json:{episodes:[],count:0,frames:0}});
 if(u.pathname==='/api/dataset')return route.fulfill({json:{info:null}});
 if(u.pathname==='/api/inference/start-pose'){
  reads.push(u.searchParams.toString());
  const checkpoint=u.searchParams.get('checkpoint');
  if(checkpoint==='/tmp/missing')return route.fulfill({status:400,json:{error:'未找到数据集的 doc/state_center.json'}});
  const root=checkpoint==='/tmp/model2'?'/tmp/trained-dataset':u.searchParams.get('dataset');
  return route.fulfill({json:{path:root+'/doc/state_center.json',dataset_root:root,source:checkpoint==='/tmp/model2'?'checkpoint':'conversion'}});
 }
 throw Error('Unexpected read '+u.pathname);
});
try{
 const page=await context.newPage();page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(String(e)));
 await page.goto(origin);await page.locator('nav').getByRole('button',{name:'模型推理',exact:true}).click();
 const pose=page.getByRole('textbox',{name:'起始位姿 JSON',exact:true});
 async function value(expected){await page.waitForFunction(expected=>document.querySelector('input[aria-label="起始位姿 JSON"]')?.value===expected,expected,{timeout:10000})}
 const model=page.getByRole('textbox',{name:'模型权重目录',exact:true});
 await value('');assert.equal(await model.inputValue(),'');assert.equal(reads.length,0);
 await model.fill('/tmp/model');
 await page.getByRole('checkbox',{name:'自动关联数据集起始位姿'}).check();
 await value('/tmp/pose-old/doc/state_center.json');assert(await pose.getAttribute('readonly')!==null);
 conversion={id:'new',state:'done',config:{destination:'/tmp/pose-new'}};
 await value('/tmp/pose-new/doc/state_center.json');
 await model.fill('/tmp/model2');await value('/tmp/trained-dataset/doc/state_center.json');
 await model.fill('/tmp/missing');await value('');
 await page.getByText('未找到数据集的 doc/state_center.json',{exact:true}).waitFor();
 assert(await page.getByRole('button',{name:'运行前检查',exact:true}).isDisabled());
 await page.getByRole('checkbox',{name:'自动关联数据集起始位姿'}).uncheck();
 await pose.fill('/tmp/manual.json');assert(!(await page.getByRole('button',{name:'运行前检查',exact:true}).isDisabled()));
 await page.getByRole('checkbox',{name:'自动关联数据集起始位姿'}).check();
 await model.fill('/tmp/model2');await value('/tmp/trained-dataset/doc/state_center.json');
 active=true;await page.waitForFunction(()=>document.querySelector('input[aria-label="模型权重目录"]')?.disabled);
 const before=reads.length;
 conversion={id:'third',state:'done',config:{destination:'/tmp/pose-third'}};
 await page.waitForTimeout(1300);assert.equal(reads.length,before);assert.equal(await pose.inputValue(),'/tmp/trained-dataset/doc/state_center.json');
 assert.deepEqual(errors,[]);assert(writes.length>=3);
 console.log(JSON.stringify({status:'passed',checks:['conversion updates pose','checkpoint dataset preferred','missing pose blocks check','manual override','active inference freezes association'],mockConfigWrites:writes.length,pageErrors:errors},null,2));
}finally{await browser.close()}
