// #26 screenshots + the two finished example runs. Needs the app on 127.0.0.1:8026.
//   node tools/shot26.js
const {chromium} = require('playwright');
const fs = require('fs'), path = require('path');
const ROOT = path.resolve(__dirname, '..'), O = path.join(ROOT, 'orders/26-event-plan');
const SHOT = path.join(O, 'screenshots'); fs.mkdirSync(SHOT, {recursive: true});
const URL = 'http://127.0.0.1:8026';
const file = (p, mime) => ({name: path.basename(p), mimeType: mime, buffer: fs.readFileSync(p)});

(async () => {
  const b = await chromium.launch({args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist']});
  const pg = await b.newPage({viewport: {width: 1500, height: 1080}});
  pg.on('pageerror', e => console.log('PAGEERR', e.message));
  const done = () => pg.waitForFunction(() => document.querySelector('#timer').textContent.includes('出齐'), null, {timeout: 300000});
  const tab = async t => { await pg.click(`#tabs button[data-t=${t}]`); await pg.waitForTimeout(700); };
  const pid = () => pg.evaluate(() => window.__fn.P.id);
  const runs = [];

  // ---- run 1: SAIG 主会场 开幕式 (built-in plan)
  await pg.goto(URL + '/plan'); await pg.waitForTimeout(2500);
  await pg.click('#ex1'); await pg.waitForTimeout(600);
  await pg.click('#go'); await done();
  runs.push(await pid());
  await tab('plan');
  await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.screenshot({path: path.join(SHOT, '1_一段话需求到四样出齐计时.png')});
  // drag the photo wall 1.5 m and show live re-check
  const el = await pg.$('#svgbox [data-code="C02"]');
  const bb = await el.boundingBox();
  await pg.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2); await pg.mouse.down();
  await pg.mouse.move(bb.x + bb.width / 2 - 60, bb.y + bb.height / 2, {steps: 8}); await pg.mouse.up();
  await pg.waitForTimeout(1500);
  await tab('chk'); await pg.waitForTimeout(300);
  await tab('plan');
  await pg.evaluate(() => document.querySelector('#planWarn').scrollIntoView({block: 'start'})); await pg.evaluate(() => window.scrollBy(0, -60));
  await pg.screenshot({path: path.join(SHOT, '2_点位图按毫米对位拖动后自动重新校验.png')});
  // put it back where the agent had it
  const el2 = await pg.$('#svgbox [data-code="C02"]'); const b2 = await el2.boundingBox();
  await pg.mouse.move(b2.x + b2.width / 2, b2.y + b2.height / 2); await pg.mouse.down();
  await pg.mouse.move(b2.x + b2.width / 2 + 60, b2.y + b2.height / 2, {steps: 8}); await pg.mouse.up();
  await pg.waitForTimeout(1500);
  // photo composite on a public venue photo
  await tab('r3d');
  await pg.setInputFiles('#vphoto', file(path.join(O, 'samples/现场照片_多功能厅.jpg'), 'image/jpeg'));
  await pg.waitForTimeout(1500);
  // corners of the projection screen wall area, in photo pixels (photo is enlarged to 1200 px wide)
  await pg.evaluate(() => {
    const cv = document.querySelector('#photoCv'), r = cv.getBoundingClientRect();
    const pts = [[0.255, 0.145], [0.745, 0.145], [0.745, 0.43], [0.255, 0.43]];
    for (const [x, y] of pts) cv.dispatchEvent(new MouseEvent('click', {clientX: r.left + x * r.width, clientY: r.top + y * r.height, bubbles: true}));
  });
  await pg.click('#comp'); await pg.waitForTimeout(2500);
  await pg.evaluate(() => document.querySelector('#gallery').scrollIntoView({block: 'end'}));
  await pg.evaluate(() => { const imgs = document.querySelectorAll('#gallery img'); imgs[imgs.length - 1].click(); });
  await pg.waitForTimeout(800);
  await pg.screenshot({path: path.join(SHOT, '4_客户现场照片合成背景板效果示意.png')});
  await pg.click('#zoom');
  await tab('quote'); await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.screenshot({path: path.join(SHOT, '5_按价格表报价精确到分含大写和预算.png'), fullPage: true});

  // ---- run 2: 滨江多功能厅 答谢晚宴 from an uploaded floor plan image
  await pg.goto(URL + '/plan'); await pg.waitForTimeout(2500);
  await pg.selectOption('#vsrc', 'upload'); await pg.dispatchEvent('#vsrc', 'change');
  await pg.setInputFiles('#planfile', file(path.join(O, 'samples/平面图_滨江多功能厅.png'), 'image/png'));
  await pg.fill('#realw', '20'); await pg.click('#detect'); await pg.waitForTimeout(1500);
  await pg.fill('#vh', '4.2');
  await pg.evaluate(() => { const v = document.querySelector('#vsrc'); });
  const brief = await pg.evaluate(async () => (await (await fetch('/api/venues')).json())[1].brief);
  await pg.fill('#brief', brief); await pg.dispatchEvent('#brief', 'input'); await pg.waitForTimeout(600);
  await pg.click('#go'); await done();
  runs.push(await pid());
  await tab('r3d'); await pg.evaluate(() => window.scrollTo(0, 0));
  await pg.screenshot({path: path.join(SHOT, '3_上传平面图自动识别后出三维效果图.png')});
  fs.writeFileSync('/tmp/shot26_runs.json', JSON.stringify(runs));
  console.log('runs', runs);
  await b.close();
})();
