// 每题补一张后台界面截图：真实启动后端，打开离线接口文档页 /docs，存为 screenshots/6_后台接口文档.png
// 用法：node tools/shot_backend.js <python路径> <chromium路径> [题号 ...]
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const fs = require('fs');
const net = require('net');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const [py, chrome, ...want] = process.argv.slice(2);

const portOf = (num) => (num >= 11 && num <= 16 ? 8611 : 8000 + num);
const up = (port) => new Promise((res) => {
  const s = net.connect(port, '127.0.0.1');
  s.on('connect', () => { s.destroy(); res(true); });
  s.on('error', () => res(false));
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch({ executablePath: chrome });
  const dirs = fs.readdirSync(path.join(ROOT, 'orders')).filter((d) => fs.existsSync(path.join(ROOT, 'orders', d, 'backend', 'app.py'))).sort();
  for (const d of dirs) {
    const num = parseInt(d.slice(0, 2), 10);
    if (want.length && !want.includes(d.slice(0, 2))) continue;
    const port = portOf(num);
    if (await up(port)) { console.log(`跳过 #${d.slice(0, 2)}：端口 ${port} 已被占用`); continue; }
    const env = { ...process.env, SAIG_NO_BROWSER: '1', TUNTUN_NO_BROWSER: '1', SHOP_NO_BROWSER: '1', BROWSER: 'none', PYTHONIOENCODING: 'utf-8' };
    const proc = spawn(py, ['run.py', d.slice(0, 2)], { cwd: ROOT, env, stdio: 'ignore' });
    let ready = false;
    for (let i = 0; i < 300 && !ready; i++) { ready = await up(port); if (!ready) await sleep(200); }
    if (ready) {
      const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
      await page.goto(`http://127.0.0.1:${port}/docs`, { waitUntil: 'networkidle' });
      await page.waitForSelector('.opblock', { timeout: 15000 });
      const out = path.join(ROOT, 'orders', d, 'screenshots', '6_后台接口文档.png');
      fs.mkdirSync(path.dirname(out), { recursive: true });
      await page.screenshot({ path: out });
      await page.close();
      console.log(`#${d.slice(0, 2)} OK`);
    } else {
      console.log(`#${d.slice(0, 2)} 启动失败`);
    }
    proc.kill();
    for (let i = 0; i < 50 && (await up(port)); i++) await sleep(100);
  }
  await browser.close();
})();
