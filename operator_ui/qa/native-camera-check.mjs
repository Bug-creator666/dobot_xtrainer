// Opens/focuses native windows only; never starts cameras, collection or robot tasks.
// Native windows deliberately remain on the desktop until the user closes them.
import { chromium } from '/usr/lib/chatgpt/resources/cua_node/lib/node_modules/playwright/index.mjs';

const origin = process.env.QA_URL || 'http://127.0.0.1:4173';
const browser = await chromium.launch({ executablePath: '/opt/google/chrome/chrome', headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1080 } });
const views = { top: '顶部相机', left: '左腕相机', right: '右腕相机' };
const errors = [], mutations = [], results = {};
context.on('page', p => p.on('pageerror', error => errors.push(String(error))));
context.on('request', r => { if (r.method() === 'POST' && new URL(r.url()).pathname !== '/api/cameras/window') mutations.push(r.url()); });
try {
  const before = await (await context.request.get(origin + '/api/status')).json();
  if (Object.keys(views).some(view => before.cameras[view]?.state !== 'ready')) throw Error('Enable three-camera preview manually before this GUI check');
  const main = await context.newPage();
  await main.goto(origin);
  await main.getByText('本地服务已连接', { exact: true }).waitFor();
  async function open(view) {
    const response = main.waitForResponse(r => new URL(r.url()).pathname === '/api/cameras/window' && r.request().method() === 'POST');
    await main.getByRole('button', { name: '放大' + views[view], exact: true }).click();
    const request = await response, result = await request.json();
    if (!request.ok() || !result.native || result.gui !== 'tkinter' || !result.mapped || !result.window_id) throw Error(JSON.stringify(result));
    return result;
  }
  for (const view of Object.keys(views)) results[view] = await open(view);
  if (new Set(Object.values(results).map(r => r.pid)).size !== 1) throw Error('Views must share one preview process');
  if (new Set(Object.values(results).map(r => r.window_id)).size !== 3 || Object.values(results).some(r=>!r.frameless||!r.shared_process)) throw Error('Expected three frameless overlays');
  const repeat = await open('top');
  if (!repeat.reused || repeat.pid !== results.top.pid) throw Error('Same-view click must reuse the native window');
  await main.locator('nav').getByRole('button', { name: '模型推理', exact: true }).click();
  const inference = await open('right');
  if (inference.pid !== results.right.pid) throw Error('Inference did not reuse the existing native view');
  if (context.pages().length !== 1 || await main.getByRole('dialog').count()) throw Error('Camera view opened a browser popup or modal');
  await main.getByRole('button', { name: '使用帮助', exact: true }).click();
  await main.getByRole('dialog', { name: '操作指南', exact: true }).waitFor();
  await main.getByRole('button', { name: '关闭对话框', exact: true }).click();
  await main.close();
  const after = await (await context.request.get(origin + '/api/status')).json();
  for (const [kind, task] of Object.entries(before.tasks)) if (after.tasks[kind]?.id !== task.id) throw Error('Device task replaced: ' + kind);
  if (errors.length || mutations.length) throw Error(JSON.stringify({ errors, mutations }));
  console.log(JSON.stringify({ status: 'passed', nativeWindows: results, duplicateAndCrossModuleReuse: true,
    browserPopups: 0, dashboardStillInteractive: true, deviceTaskIdsUnchanged: true, errors }, null, 2));
} finally { await browser.close(); }
