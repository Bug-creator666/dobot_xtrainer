// Isolated UI states only. Does not start, stop or change real training tasks.
import { chromium } from '/usr/lib/chatgpt/resources/cua_node/lib/node_modules/playwright/index.mjs';
const origin = process.env.QA_URL || 'http://127.0.0.1:4173';
const browser = await chromium.launch({ executablePath: '/opt/google/chrome/chrome', headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1080 } });
const errors = [], writes = [], checks = [];
let job = { id: 'timing-fixture', state: 'running', started: Date.now()/1000-60, ended: null, telemetry: { step: 200 } };
try {
  const live = await (await context.request.get(origin + '/api/status')).json();
  await context.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    if (route.request().method() !== 'GET') { writes.push(url.pathname); return route.abort(); }
    if (url.pathname === '/api/status') return route.fulfill({ json: {
      ...live, cameras: { top: { state: 'idle' }, left: { state: 'idle' }, right: { state: 'idle' } },
      logs: [{ id: 1, kind: 'training', time: '12:00:00', level: 'INFO', text: `step:${job.telemetry.step} step_s:0.100 loss:0.3` }],
      tasks: { training: { ...job, curve: [], progress: 20, config: { policy: 'ACT', mode: 'local', dataset: '/tmp/timing-fixture/dataset', output: '/tmp/timing-fixture/output', job: 'timing-fixture', params: { steps: 1000, log: 200, batch: 16, chunk: 50, workers: 0, save: 500 } } } },
    } });
    if (url.pathname === '/api/episodes') return route.fulfill({ json: { root: url.searchParams.get('root'), count: 0, frames: 0, episodes: [] } });
    if (url.pathname === '/api/dataset') return route.fulfill({ json: { info: {}, exists: false } });
    throw Error('Unexpected API read: ' + url.pathname);
  });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(String(error)));
  await page.goto(origin);
  await page.getByText('本地服务已连接', { exact: true }).waitFor();
  await page.locator('nav').getByRole('button', { name: '模型训练', exact: true }).click();
  const value = page.locator('.training-time-value');
  async function expectTime(regex, description) {
    await page.waitForFunction(pattern => new RegExp(pattern).test(document.querySelector('.training-time-value')?.textContent.replace(/\s/g, '') || ''), regex.source);
    checks.push(description);
  }
  await page.getByText('耗时 / 预计总时长', { exact: true }).waitFor();
  await expectTime(/^00:01:\d{2}\/00:02:\d{2}$/, 'elapsed / estimated total rendered from real-step timing fixture');
  const forecast = await value.locator('span').last().innerText();
  const elapsed = await value.locator('span').first().innerText();
  await page.waitForTimeout(1400);
  if (await value.locator('span').last().innerText() !== forecast || await value.locator('span').first().innerText() === elapsed) throw Error('Elapsed should tick while forecast stays stable between progress logs');
  checks.push('elapsed ticks each second; estimate does not grow between logs');
  job = { ...job, state: 'paused' };
  await expectTime(/\/已暂停$/, 'paused state does not invent an ETA');
  job = { ...job, state: 'running' };
  await expectTime(/^00:01:\d{2}\/00:02:\d{2}$/, 'resume recalculates the total');
  job = { ...job, id: 'warming-fixture', started: Date.now()/1000-5, telemetry: { step: 0 } };
  await expectTime(/\/估算中$/, 'initialization waits for measured training speed');
  job = { ...job, id: 'finishing-fixture', telemetry: { step: 1000 } };
  await expectTime(/\/收尾中$/, 'finishing waits for actual task completion');
  const ended = Date.now()/1000;
  job = { ...job, id: 'done-fixture', state: 'done', started: ended-90, ended };
  await expectTime(/^00:01:30\/00:01:30$/, 'completed job shows actual total');
  await page.waitForTimeout(1400);
  if ((await value.innerText()).replace(/\s/g, '') !== '00:01:30/00:01:30') throw Error('Completed time kept increasing');
  for (const state of ['failed', 'cancelled']) {
    job = { ...job, id: state + '-fixture', state };
    await expectTime(/^00:01:30\/—$/, state + ' has no false completion estimate');
  }
  for (const width of [1440, 1100, 800, 390]) {
    await page.setViewportSize({ width, height: 1080 });
    if (!await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)) throw Error('Page overflow at ' + width);
    const fits = await value.evaluate(element => [...element.children].every(span => span.getBoundingClientRect().right <= element.parentElement.getBoundingClientRect().right + 1));
    if (!fits) throw Error('Timing text overlaps its next column at ' + width);
  }
  if (errors.length || writes.length) throw Error(JSON.stringify({ errors, writes }));
  console.log(JSON.stringify({ status: 'passed', checks, responsiveWidths: [1440, 1100, 800, 390], errors, backendWrites: writes }, null, 2));
} finally { await browser.close(); }
