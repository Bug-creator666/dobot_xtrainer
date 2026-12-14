// UI-only fixtures for progress and failure states; no backend writes or device operations.
import { chromium } from '/usr/lib/chatgpt/resources/cua_node/lib/node_modules/playwright/index.mjs';
const origin = process.env.QA_URL || 'http://127.0.0.1:4173';
const source = '/home/dobot/datasets/dataset_test/collect_data';
const browser = await chromium.launch({ executablePath: '/opt/google/chrome/chrome', headless: true, args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1440, height: 1080 } });
const errors = [], writes = [], checks = [];
let stage = { id: 'reading', state: 'running', phase: 'reading', done: 0, read: 9 };
try {
  const live = await (await context.request.get(origin + '/api/status')).json();
  await context.route('**/api/**', async route => {
    if (route.request().method() !== 'GET') { writes.push(route.request().url()); return route.abort(); }
    const url = new URL(route.request().url());
    if (url.pathname === '/api/status') return route.fulfill({ json: {
      ...live, logs: [], cameras: { top: { state: 'idle' }, left: { state: 'idle' }, right: { state: 'idle' } },
      settings: { ...live.settings, collection_root: '/tmp/ui-progress-fixture/collection/collect_data' },
      tasks: { conversion: { id: 'fixture-' + stage.id, state: stage.state, progress: stage.done === 60 ? 99 : 10,
        telemetry: { phase: stage.phase, total_episodes: 60, completed_episodes: stage.done, read_episodes: stage.read || 60 },
        config: { source, destination: '/tmp/ui-progress-fixture/output', fps: 25, taskMode: 'single', prompt: 'UI progress fixture' } } },
    } });
    if (url.pathname === '/api/episodes') {
      const path = url.searchParams.get('root').replace(/\/$/, ''), root = path.endsWith('/collect_data') ? path : path + '/collect_data';
      return route.fulfill({ json: { root, episodes: [], count: root === source ? 60 : 3, frames: 120 } });
    }
    if (url.pathname === '/api/dataset') return route.fulfill({ json: { info: {}, exists: false } });
    throw Error('Unexpected API read: ' + url.pathname);
  });
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(String(error)));
  await page.goto(origin);
  await page.getByText('本地服务已连接', { exact: true }).waitFor();
  await page.locator('nav').getByRole('button', { name: '数据转换', exact: true }).click();
  const metric = page.locator('.metric').filter({ hasText: '源轨迹' });
  async function expectCount(value, foot) {
    await page.waitForFunction(expected => {
      const card = [...document.querySelectorAll('.metric')].find(e => e.querySelector('.muted')?.textContent === '源轨迹');
      return card?.querySelector('.metric-value')?.textContent.replace(/\s/g, '') === expected;
    }, value + '条');
    if (foot) await metric.getByText(foot, { exact: true }).waitFor();
    checks.push(value + (foot ? ' · ' + foot : ''));
  }
  await expectCount('0/60', '读取观测 9/60');
  stage = { id: 'one', state: 'running', phase: 'encoding', done: 1 };
  await expectCount('1/60');
  stage = { id: 'two', state: 'running', phase: 'encoding', done: 2 };
  await expectCount('2/60');
  stage = { id: 'meta', state: 'running', phase: 'finalizing', done: 60 };
  await expectCount('60/60', '正在整理数据集元信息');
  stage = { id: 'failed', state: 'failed', phase: 'encoding', done: 2 };
  await expectCount('2/60', '转换失败，保留实际完成数');
  stage = { id: 'cancelled', state: 'cancelled', phase: 'encoding', done: 2 };
  await expectCount('2/60', '已取消，保留实际完成数');
  stage = { id: 'done', state: 'done', phase: 'complete', done: 60 };
  await expectCount('60/60', '全部轨迹处理完成');
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1080 });
    if (!await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)) throw Error('Overflow at ' + width);
  }
  await page.getByRole('textbox', { name: '原始数据目录', exact: true }).fill('/tmp/progress-other/collect_data');
  await expectCount('3', '当前源目录中的有效轨迹');
  if (errors.length || writes.length) throw Error(JSON.stringify({ errors, writes }));
  console.log(JSON.stringify({ status: 'passed', checks, responsiveWidths: [1440, 390], errors, backendWrites: writes }, null, 2));
} finally { await browser.close(); }
