import { chromium } from '/usr/lib/chatgpt/resources/cua_node/lib/node_modules/playwright/index.mjs';
import { writeFile, readFile } from 'node:fs/promises';
const browser=await chromium.launch({executablePath:'/opt/google/chrome/chrome',headless:true,args:['--no-sandbox']});
const page=await browser.newPage({viewport:{width:1440,height:1080},deviceScaleFactor:1});
const errors=[];const checks=[];page.setDefaultTimeout(8000);
page.on('pageerror',e=>errors.push(String(e)));
page.on('response',r=>{if(r.status()>=400)console.log('HTTP',r.status(),r.url())});
page.on('console',m=>{if(m.type()==='error')errors.push(m.text())});
async function check(name,fn){console.log('CHECK',name);await fn();checks.push({name,result:'passed'});console.log('PASS',name)}
async function assert(value,message){if(!value)throw new Error(message)}
async function nav(name){await page.locator('nav').getByRole('button',{name,exact:true}).click();await page.getByRole('heading',{name,exact:true,level:1}).waitFor()}
try{
await page.goto('http://127.0.0.1:4173/');await page.locator('.workflow-art').waitFor();await page.evaluate(()=>document.fonts.ready);await page.clock.install();
await check('全部参考图与流程图加载',async()=>{await assert(await page.locator('img').evaluateAll(images=>images.every(i=>i.complete&&i.naturalWidth>0)),'image missing')});
await page.evaluate(()=>window.scrollTo(0,0));await page.clock.runFor(3500);await page.screenshot({path:'qa/collection-desktop.png',fullPage:true});
await check('采集准备按钮顺序及识别前置状态',async()=>{
 const buttons=await page.locator('.collection-actions button').allTextContents();
 await assert(buttons.join('|')==='串口识别|主手调试|主手标定|开始采集','unexpected order '+buttons.join('|'));
 for(const name of ['主手调试','主手标定','开始采集'])await assert(await page.getByRole('button',{name,exact:true}).isDisabled(),name+' should require serial identification');
 await page.getByRole('button',{name:'串口识别',exact:true}).click();
 await assert(await page.locator('.device-list>div').count()===4,'expected four serial devices');
 await assert((await page.locator('.metrics').first().innerText()).includes('4 / 4'),'incorrect device count');
});
await check('主手调试左右按键、关闭及保持识别状态',async()=>{
 await page.getByRole('button',{name:'主手调试',exact:true}).click();const dialog=page.getByRole('dialog',{name:'主手调试',exact:true});await dialog.waitFor();
 await dialog.getByRole('button',{name:'模拟按下左手 A 键'}).click();await assert((await dialog.locator('.hand-debug-card').first().innerText()).includes('已解锁'),'left not unlocked');
 await dialog.getByRole('button',{name:'模拟按下右手 A 键'}).click();await assert((await dialog.locator('.hand-debug-card').nth(1).innerText()).includes('已解锁'),'right not unlocked');
 await page.screenshot({path:'qa/hand-debug-desktop.png'});
 await dialog.getByRole('button',{name:'结束调试'}).click();await assert(await page.getByRole('button',{name:'开始采集',exact:true}).isEnabled(),'start should remain available');
});
await check('主手标定姿态确认、读取与保存',async()=>{
 await page.getByRole('button',{name:'主手标定',exact:true}).click();const dialog=page.getByRole('dialog',{name:'主手标定',exact:true});await dialog.waitFor();
 await assert(await dialog.getByRole('button',{name:'读取标定值',exact:true}).isDisabled(),'reading needs ready pose');
 await assert(await dialog.getByRole('button',{name:'保存标定',exact:true}).isDisabled(),'save requires preview');
 await dialog.getByRole('checkbox',{name:'确认主手已摆到标定姿态（模拟）'}).check();await dialog.getByRole('button',{name:'读取标定值',exact:true}).click();
 await assert(await dialog.locator('tbody tr').count()===2,'two hand offsets required');
 await page.screenshot({path:'qa/calibration-desktop.png'});
 await dialog.getByRole('button',{name:'保存标定',exact:true}).click();await page.getByText('本次标定：已完成（模拟）').waitFor();
});
await check('采集连接、开始、暂停、继续和保存',async()=>{await page.getByRole('button',{name:'串口识别',exact:true}).click();await page.getByRole('button',{name:'开始采集',exact:true}).click();for(const name of ['串口识别','主手调试','主手标定'])await assert(await page.getByRole('button',{name,exact:true}).isDisabled(),'preparation must be disabled while recording');await page.clock.runFor(2100);await page.getByRole('button',{name:'暂停',exact:true}).click();await page.getByRole('button',{name:'继续',exact:true}).click();await page.clock.runFor(1100);await page.getByRole('button',{name:'结束并保存',exact:true}).click();await assert(await page.locator('tbody tr').first().innerText().then(s=>s.includes('DEMO_')&&s.includes('75')),'demo record absent')});
let deletedDemoId='';let deletedOriginalId='';
await check('每条轨迹删除图标、取消与键盘关闭',async()=>{
 const first=page.locator('tbody tr').first();const id=(await first.locator('td').first().innerText()).trim();
 await assert(await page.getByRole('button',{name:'删除轨迹 '+id,exact:true}).count()===1,'missing delete icon');
 await page.getByRole('button',{name:'删除轨迹 '+id,exact:true}).click();const dialog=page.getByRole('dialog',{name:'删除轨迹',exact:true});await dialog.waitFor();await assert((await dialog.innerText()).includes(id),'confirmation must identify episode');
 await page.clock.runFor(3500);await page.screenshot({path:'qa/delete-confirm-desktop.png'});
 await dialog.getByRole('button',{name:'取消',exact:true}).click();await assert(await page.getByRole('button',{name:'删除轨迹 '+id,exact:true}).count()===1,'cancel removed episode');
 await page.getByRole('button',{name:'删除轨迹 '+id,exact:true}).click();await page.keyboard.press('Escape');await assert(await page.getByRole('dialog').count()===0,'Escape did not cancel delete');
});
await check('确认删除新采集轨迹并同步统计',async()=>{
 deletedDemoId=(await page.locator('tbody tr').first().locator('td').first().innerText()).trim();
 await page.getByRole('button',{name:'删除轨迹 '+deletedDemoId,exact:true}).click();await page.getByRole('dialog',{name:'删除轨迹',exact:true}).getByRole('button',{name:'确认删除',exact:true}).click();
 await assert(await page.getByRole('button',{name:'删除轨迹 '+deletedDemoId,exact:true}).count()===0,'deleted row still visible');
 await assert((await page.locator('.metric').filter({hasText:'轨迹总数'}).innerText()).includes('60'),'trajectory count not restored');
 await assert((await page.locator('.metric').filter({hasText:'数据帧数'}).innerText()).includes('11,282'),'frame count not restored');
});
await check('删除示例轨迹后搜索、统计与导出一致',async()=>{
 deletedOriginalId=(await page.locator('tbody tr').first().locator('td').first().innerText()).trim();
 await page.getByRole('button',{name:'删除轨迹 '+deletedOriginalId,exact:true}).click();await page.getByRole('dialog',{name:'删除轨迹',exact:true}).getByRole('button',{name:'确认删除',exact:true}).click();
 await assert((await page.locator('.metric').filter({hasText:'轨迹总数'}).innerText()).includes('59'),'original count not decremented');
 await assert((await page.locator('.metric').filter({hasText:'数据帧数'}).innerText()).includes('11,096'),'original frames not decremented');
 await page.getByRole('textbox',{name:'搜索采集记录'}).fill(deletedOriginalId);await page.getByText('没有匹配的轨迹').waitFor();await page.getByRole('textbox',{name:'搜索采集记录'}).fill('');
 const [download]=await Promise.all([page.waitForEvent('download'),page.getByRole('button',{name:'导出清单',exact:true}).click()]);const data=JSON.parse(await readFile(await download.path(),'utf8'));
 await assert(data.every(row=>row.id!==deletedOriginalId&&row.id!==deletedDemoId),'export includes deleted record');
});
await check('轨迹搜索空状态及详情关闭',async()=>{await page.getByRole('textbox',{name:'搜索采集记录'}).fill('nomatch');await page.getByText('没有匹配的轨迹').waitFor();await page.getByRole('textbox',{name:'搜索采集记录'}).fill('');await page.getByRole('button',{name:'查看',exact:true}).first().click();await page.getByRole('dialog').waitFor();await page.keyboard.press('Escape');await assert(await page.getByRole('dialog').count()===0,'escape did not close')});
await check('相机放大',async()=>{await page.getByRole('button',{name:'放大顶部相机'}).click();await page.getByRole('dialog',{name:'顶部相机'}).waitFor();await page.getByRole('button',{name:'关闭对话框'}).click()});
await nav('数据转换');await page.evaluate(()=>window.scrollTo(0,0));await page.clock.runFor(3500);await page.screenshot({path:'qa/conversion-desktop.png',fullPage:true});
await check('多任务提示词与转换完成到训练',async()=>{await page.getByRole('button',{name:'多任务',exact:true}).click();await page.getByRole('button',{name:'添加任务',exact:true}).click();await page.getByRole('textbox',{name:'任务3轨迹范围'}).fill('60–69');await page.getByRole('textbox',{name:'任务3提示词'}).fill('放回零件');await page.getByRole('button',{name:'删除任务3'}).click();await page.getByRole('button',{name:'开始转换',exact:true}).click();await page.clock.runFor(7200);await page.getByRole('button',{name:'使用此数据集训练'}).waitFor();await page.getByRole('button',{name:'使用此数据集训练'}).click();await page.getByRole('heading',{name:'模型训练',exact:true,level:1}).waitFor()});
await check('本地默认、模型切换和高级参数',async()=>{await assert(await page.getByRole('button',{name:'本地训练',exact:true}).getAttribute('class')==='active','not default local');await page.getByRole('button',{name:'π0.5 视觉语言动作模型'}).click();await page.getByRole('textbox',{name:'预训练权重目录'}).waitFor();await page.getByRole('button',{name:'高级参数'}).click();await page.getByRole('spinbutton',{name:'保存间隔'}).waitFor()});
await page.evaluate(()=>window.scrollTo(0,0));await page.clock.runFor(3500);await page.screenshot({path:'qa/training-desktop.png',fullPage:true});
await check('远程连接测试与训练启停',async()=>{await page.getByRole('button',{name:'远程训练',exact:true}).click();await page.getByRole('button',{name:'启动训练',exact:true}).click();await page.getByRole('status').filter({hasText:'请先测试远程连接'}).waitFor();await page.getByRole('button',{name:'测试连接',exact:true}).click();await page.getByRole('button',{name:'启动训练',exact:true}).click();await page.clock.runFor(1500);await page.getByRole('button',{name:'暂停演示',exact:true}).click();await page.getByRole('button',{name:'继续演示',exact:true}).click();await page.clock.runFor(70000);await page.getByRole('button',{name:'使用检查点进行推理'}).waitFor();await page.getByRole('button',{name:'使用检查点进行推理'}).click();await page.getByRole('heading',{name:'模型推理',exact:true,level:1}).waitFor()});
await check('推理前检查、只读预览、确认、暂停和停止',async()=>{await assert(await page.getByRole('button',{name:'启动推理',exact:true}).isDisabled(),'inference not gated');await page.getByRole('button',{name:'预览',exact:true}).click();await page.getByRole('dialog',{name:'初始位姿预览'}).waitFor();await page.getByRole('button',{name:'关闭预览'}).click();await page.getByRole('button',{name:'运行前检查',exact:true}).click();await page.getByRole('button',{name:'启动推理',exact:true}).click();await page.getByRole('button',{name:'开始演示',exact:true}).click();await page.clock.runFor(2000);await page.getByRole('button',{name:'暂停',exact:true}).click();await page.getByRole('button',{name:'继续',exact:true}).click();await page.getByRole('button',{name:'停止运行',exact:true}).click();await assert(await page.getByRole('button',{name:'停止运行',exact:true}).isDisabled(),'stop failed')});
await page.evaluate(()=>window.scrollTo(0,0));await page.clock.runFor(3500);await page.screenshot({path:'qa/inference-desktop.png',fullPage:true});
await check('日志折叠和清空',async()=>{await page.getByRole('button',{name:'收起日志'}).click();await assert(await page.getByRole('log').count()===0,'logs visible');await page.getByRole('button',{name:'展开日志'}).click();await page.getByRole('button',{name:'清空',exact:true}).click();await page.getByText('暂无日志').waitFor()});
for(const width of [1100,800,390]){
 await page.setViewportSize({width,height:1000});
 for(const name of ['数据采集','数据转换','模型训练','模型推理']){await nav(name);await check(`${width}px ${name} 页面无水平溢出`,async()=>{const sizes=await page.evaluate(()=>({scroll:document.documentElement.scrollWidth,width:window.innerWidth}));await assert(sizes.scroll<=sizes.width,JSON.stringify(sizes))});}
 await page.evaluate(()=>window.scrollTo(0,0));await page.clock.runFor(3500);await page.screenshot({path:`qa/inference-${width}.png`,fullPage:true});
 if(width===390){
  await nav('数据采集');await page.evaluate(()=>window.scrollTo(0,0));await page.screenshot({path:'qa/collection-preparation-390.png',fullPage:true});
  await page.getByRole('button',{name:/^删除轨迹 /}).first().click();await page.getByRole('dialog',{name:'删除轨迹',exact:true}).waitFor();await page.screenshot({path:'qa/delete-confirm-390.png'});await page.keyboard.press('Escape');
  for(const name of ['主手调试','主手标定']){
   await page.getByRole('button',{name,exact:true}).click();const dialog=page.getByRole('dialog',{name,exact:true});await dialog.waitFor();
   if(name==='主手标定'){await dialog.getByRole('checkbox').check();await dialog.getByRole('button',{name:'读取标定值',exact:true}).click();}
   await assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),'modal overflow');
   await page.screenshot({path:`qa/${name==='主手调试'?'hand-debug':'calibration'}-390.png`});await page.keyboard.press('Escape');
  }
 }

}
await page.setViewportSize({width:1440,height:1080});await nav('数据采集');await page.evaluate(()=>window.scrollTo(0,0));await page.clock.runFor(3500);await page.screenshot({path:'qa/collection-final.png',fullPage:true});
await assert(errors.length===0,'console errors: '+errors.join('\n'));
await writeFile('qa/browser-results.json',JSON.stringify({checks,errors,viewport:{width:1440,height:1080},status:'passed'},null,2));
console.log(JSON.stringify({status:'passed',checks:checks.length,errors},null,2));
}catch(e){console.error('ORIGINAL FAILURE', e);try{await page.evaluate(()=>window.scrollTo(0,0));await page.clock.runFor(3500);await page.screenshot({path:'qa/failure.png',fullPage:true})}catch{};await writeFile('qa/browser-results.json',JSON.stringify({checks,errors,status:'failed',failure:String(e)},null,2));console.error(e);process.exitCode=1}finally{await browser.close()}
