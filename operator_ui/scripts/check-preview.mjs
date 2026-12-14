import net from 'node:net';
import http from 'node:http';

// Exit 0: existing workspace; 10: port available; 1: conflict or invalid port.
const value = process.argv[2];
const port = Number(value);
if (!/^\d+$/.test(value || '') || !Number.isInteger(port) || port < 1 || port > 65535) {
  console.error('XTRAINER_UI_PORT 必须是 1 到 65535 的整数。');
  process.exit(1);
}

const address = `http://127.0.0.1:${port}/`;
const probe = net.createServer();
probe.once('error', async (error) => {
  if (error.code !== 'EADDRINUSE') {
    console.error(`无法使用端口 ${port}：${error.message}`);
    process.exitCode = 1;
    return;
  }
  const isWorkspace = await new Promise((resolve) => {
    const request = http.get(address+'api/health', (response) => {
      let body = '';
      response.setEncoding('utf8');
      response.on('data', (chunk) => {
        body += chunk;
        if (body.length > 65536) request.destroy();
      });
      response.on('end', () => resolve(response.statusCode === 200 &&
        body.includes('"service": "xtrainer"')));
      response.on('error', () => resolve(false));
    });
    request.setTimeout(2000, () => request.destroy());
    request.on('error', () => resolve(false));
  });
  if (isWorkspace) {
    console.log(`上位机界面已经运行，无需重复启动。\n请在浏览器打开：${address}`);
  } else {
    console.error(`端口 ${port} 已被其他服务占用（可能是旧版前端预览，请先关闭旧服务）。\n可使用其他端口：XTRAINER_UI_PORT=${port === 65535 ? 4174 : port + 1} ./start_ui.sh`);
    process.exitCode = 1;
  }
});
probe.listen({ host: '127.0.0.1', port }, () => {
  probe.close(() => { process.exitCode = 10; });
});
