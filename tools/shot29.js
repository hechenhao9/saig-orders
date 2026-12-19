// Take the 5 key screenshots for #29 (needs: SAIG_NO_BROWSER=1 python orders/29-print-files/backend/app.py on :8029)
const { chromium } = require('playwright');
const path = require('path');
const ROOT = path.resolve(__dirname, '..');
const O = path.join(ROOT, 'orders/29-print-files');
const OUT = path.join(O, 'screenshots');
const URL = 'http://127.0.0.1:8029';
const S = path.join(O, 'samples');
const fs = require('fs');
// pass files as buffers: this Playwright build drops paths with Chinese characters
const F = p => ({ name: path.basename(p), mimeType: p.endsWith('.xlsx') ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'image/jpeg', buffer: fs.readFileSync(p) });

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch();
  const pg = await b.newPage({ viewport: { width: 1500, height: 1000 } });
  await pg.goto(URL + '/print');
  await pg.evaluate(() => localStorage.setItem('fn_pid', 'demo-saig-hall'));
  await pg.goto(URL + '/print');
  await pg.waitForSelector('tr[data-i]');
  await pg.waitForTimeout(2500);
  await pg.screenshot({ path: path.join(OUT, '1_从活动项目导入尺寸表和设计稿.png') });

  // 2: upload the 10-item size table + designs, generate, read back
  const designs = fs.readdirSync(path.join(S, 'designs')).map(f => path.join(S, 'designs', f));
  await pg.setInputFiles('#f-table', F(path.join(S, '尺寸表.xlsx')));
  await pg.setInputFiles('#f-designs', designs.map(F));
  await pg.click('#b-up');
  await pg.waitForFunction(() => document.querySelectorAll('tr[data-i]').length === 10);
  await pg.click('#b-gen');
  await pg.waitForFunction(() => /全部完成|未生成/.test(document.querySelector('#gen-note').textContent), null, { timeout: 180000 });
  await pg.waitForTimeout(2500);
  await pg.evaluate(() => document.querySelector('#out-card').scrollIntoView({ block: 'start' }));
  await pg.waitForTimeout(800);
  await pg.screenshot({ path: path.join(OUT, '2_一键生成10个PDF并读回校验.png') });

  // 3: zoomed preview of a finished PDF (crop marks, registration, colour bar, slug text)
  const imgs = await pg.$$('#res .it img');
  await imgs[8].click();
  await pg.waitForFunction(() => document.querySelector('#m-img').complete && document.querySelector('#m-img').naturalWidth > 0);
  await pg.waitForTimeout(1200);
  await pg.screenshot({ path: path.join(OUT, '3_成品PDF预览_出血裁切线和版边标注.png') });
  await pg.click('#modal');

  // 5 (taken now, same batch): the read-back verification report
  const rep = await pg.getAttribute('#a-report', 'href');
  const p2 = await b.newPage({ viewport: { width: 1500, height: 1000 } });
  await p2.goto(URL + rep);
  await p2.waitForTimeout(800);
  await p2.screenshot({ path: path.join(OUT, '5_校验报告_读回尺寸出血分辨率命名.png') });

  // 4: problem cases: low resolution blocked, wrong proportions flagged, double-sided pair matched
  const P = path.join(S, '问题示例');
  await pg.setInputFiles('#f-table', F(path.join(P, '尺寸表_问题示例.xlsx')));
  await pg.setInputFiles('#f-designs', fs.readdirSync(P).filter(f => f.endsWith('.jpg')).map(f => F(path.join(P, f))));
  await pg.click('#b-up');
  await pg.waitForFunction(() => document.querySelectorAll('tr[data-i]').length === 3);
  await pg.click('#b-gen');
  await pg.waitForFunction(() => /全部完成|未生成/.test(document.querySelector('#gen-note').textContent), null, { timeout: 120000 });
  await pg.waitForTimeout(2500);
  await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.evaluate(() => document.querySelector('#grid').scrollIntoView({ block: 'start' }));
  await pg.evaluate(() => window.scrollBy(0, -60));
  await pg.waitForTimeout(500);
  await pg.screenshot({ path: path.join(OUT, '4_低分辨率拦截和比例不符提示.png') });
  await b.close();
  console.log('ok');
})();
