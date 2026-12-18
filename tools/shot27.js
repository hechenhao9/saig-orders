// Take the 5 key screenshots for #27 (needs the app on 127.0.0.1:8027): node tools/shot27.js
const {chromium} = require('playwright');
const path = require('path');
const fs = require('fs');
const OUT = path.join(__dirname, '..', 'orders', '27-quote-check', 'screenshots');
const S = path.join(__dirname, '..', 'orders', '27-quote-check', 'samples');
const URL = 'http://127.0.0.1:8027/quote';
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  const pg = await b.newPage({viewport: {width: 1500, height: 1000}, deviceScaleFactor: 1});
  await pg.goto(URL);
  await pg.evaluate(() => localStorage.setItem('fn_pid', 'demo-saig-hall'));
  await pg.goto(URL);
  await pg.waitForSelector('#fn-proj option', {state: 'attached'});
  // 1 mentor exam: 5 random errors, all located; answer revealed
  await pg.click('#src button[data-v=exam]');
  await pg.evaluate(() => { const f = window.fetch; window.fetch = (u, o) => { if (String(u).includes('/api/quote/exam')) { const b = JSON.parse(o.body); b.seed = 2026; o = {...o, body: JSON.stringify(b)}; } return f(u, o); }; });
  await pg.click('#go');
  await pg.waitForSelector('#exam-card', {state: 'visible'});
  await pg.click('#show-ans');
  await sleep(800);
  await pg.evaluate(() => { window.scrollTo(0, 0); gotoCell(R.issues.find(i => i.row)); });
  await sleep(900);
  await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.screenshot({path: path.join(OUT, '1_导师随机改错5处全部找出并定位到单元格.png')});
  // 2 clean project quote: totals, tax and 大写 recomputed, 0 errors
  await pg.click('#src button[data-v=project]');
  await pg.click('#go');
  await sleep(1500);
  await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.screenshot({path: path.join(OUT, '2_方案报价单逐项复算合计税额大写全部对上.png')});
  // 3 external layout (two-row header, ¥, 3m×2m) with 6 known errors
  await pg.click('#src button[data-v=upload]');
  await pg.setInputFiles('#file', {name: '外部版式报价单_含错.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer: fs.readFileSync(path.join(S, '外部版式报价单_含错.xlsx'))});
  await pg.click('#go');
  await sleep(1500);
  await pg.evaluate(() => { window.scrollTo(0, 0); gotoCell({row: 17, col: 7}); });
  await sleep(900);
  await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.screenshot({path: path.join(OUT, '3_别家版式报价单也能读出6处错含漏项和税率口径.png')});
  // 4 recheck corrected file -> 0 errors, corrected lines with the added missing item
  await pg.click('#re');
  await sleep(1500);
  await pg.click('#tabs button[data-t=fixed]');
  await pg.evaluate(() => { const w = document.querySelector('#fixed'); w.scrollTop = w.scrollHeight; });
  await sleep(500);
  await pg.screenshot({path: path.join(OUT, '4_一键修正补漏项后复检0错.png')});
  // 5 shared price list editor
  await pg.click('#tabs button[data-t=prices]');
  await sleep(800);
  await pg.screenshot({path: path.join(OUT, '5_价格表与方案共用可现场修改.png')});
  await b.close();
  console.log('ok');
})();
