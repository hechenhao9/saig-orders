// Screenshots for #28 (app on 127.0.0.1:8028, demo data from orders/28-site-checkin/backend/seed_demo.py).
// usage: node tools/shot28.js <photo.jpg> <point code> <site token>
const {chromium, devices} = require('playwright');
const path = require('path');
const OUT = path.join(__dirname, '..', 'orders', '28-site-checkin', 'screenshots');
const BASE = 'http://127.0.0.1:8028', PID = 'demo-saig-hall';
const [photo, code, token, photo2, code2] = process.argv.slice(2);
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const b = await chromium.launch();
  // 1 desktop progress board
  const d = await b.newPage({viewport: {width: 1500, height: 1050}, deviceScaleFactor: 1});
  await d.goto(`${BASE}/site?p=${PID}`);
  await d.waitForSelector('#plan .pt');
  await sleep(1200);
  await d.screenshot({path: path.join(OUT, '1_施工进度看板和点位图.png')});
  // 2 + 3 phone: scan QR -> point page, then take photo -> result
  const ctx = await b.newContext({...devices['iPhone 13']});
  const m = await ctx.newPage();
  await m.goto(`${BASE}/m?p=${PID}&k=${token}&pt=${code}`);
  await m.evaluate(() => localStorage.setItem('fn_worker', '王师傅'));
  await m.reload();
  await m.waitForSelector('#go');
  await m.waitForFunction(() => { const i = document.querySelector('.ref'); return i && i.complete && i.naturalWidth > 0; }, null, {timeout: 30000});
  await sleep(500);
  const shotA = await m.screenshot();
  await m.setInputFiles('#cam', photo);
  await m.waitForSelector('.result', {timeout: 60000});
  await m.waitForFunction(() => [...document.querySelectorAll('img')].every(i => i.complete && i.naturalWidth > 0), null, {timeout: 30000});
  await sleep(1200);
  const shotB = await m.screenshot();
  // put the two phone screens side by side on one image
  const pair = await b.newPage({viewport: {width: 1000, height: 920}});
  const toData = buf => 'data:image/png;base64,' + buf.toString('base64');
  await pair.setContent(`<body style="margin:0;background:#e2e8f0;display:flex;gap:30px;justify-content:center;align-items:flex-start;padding:20px;font-family:sans-serif">
    <figure style="margin:0;text-align:center"><img src="${toData(shotA)}" style="width:420px;border-radius:24px;box-shadow:0 8px 30px #0003"><figcaption>① 扫点位码进入</figcaption></figure>
    <figure style="margin:0;text-align:center"><img src="${toData(shotB)}" style="width:420px;border-radius:24px;box-shadow:0 8px 30px #0003"><figcaption>② 拍照后自动比对</figcaption></figure></body>`);
  await sleep(500);
  await pair.screenshot({path: path.join(OUT, '2_手机扫码拍照两步打卡.png'), fullPage: true});
  // 3 phone: a wrong-colour print at the next point is caught on the spot
  await m.goto(`${BASE}/m?p=${PID}&k=${token}&pt=${code2}`);
  await m.waitForSelector('#go');
  await m.setInputFiles('#cam', photo2);
  await m.waitForSelector('.result', {timeout: 60000});
  await m.waitForFunction(() => [...document.querySelectorAll('img')].every(i => i.complete && i.naturalWidth > 0), null, {timeout: 30000});
  await m.evaluate(() => { document.querySelector('.result').scrollIntoView({block: 'start'}); window.scrollBy(0, -140); });
  await sleep(700);
  await m.screenshot({path: path.join(OUT, '3_手机当场识别颜色不符.png')});
  // 4 mismatch on the desktop: wrong material named, outline drawn
  await d.reload();
  await d.waitForSelector('#plan .pt');
  const bad = await d.evaluate(() => S.progress.points.find(p => p.verdict === '装错物料').code);
  await d.evaluate(c => openPoint(c), bad);
  await d.waitForSelector('#drawer.open .hist img');
  await sleep(1500);
  await d.screenshot({path: path.join(OUT, '4_识别装错物料和颜色不符.png')});
  // 5 daily report image for the person in charge + cutoff marks missing
  await d.evaluate(() => document.querySelector('#drawer').classList.remove('open'));
  await d.click('#b-cutoff');
  await sleep(1500);
  const rep = await b.newPage({viewport: {width: 1500, height: 1000}});
  await rep.goto(`${BASE}/site?p=${PID}`);
  await rep.waitForSelector('#plan .pt');
  await sleep(800);
  const board = await rep.screenshot({clip: {x: 0, y: 0, width: 1500, height: 1000}});
  const img = await (await rep.request.get(`${BASE}/api/site/${PID}/report.png`)).body();
  const pair2 = await b.newPage({viewport: {width: 1500, height: 1000}});
  await pair2.setContent(`<body style="margin:0;background:#e2e8f0;display:flex;gap:20px;padding:16px;font-family:sans-serif;align-items:flex-start">
    <figure style="margin:0;flex:1"><img src="${toData(board)}" style="width:100%;border-radius:10px;box-shadow:0 6px 20px #0003"><figcaption style="text-align:center">截止核对后：未打卡记为缺项</figcaption></figure>
    <figure style="margin:0;width:400px"><img src="data:image/png;base64,${img.toString('base64')}" style="width:100%;border-radius:10px;box-shadow:0 6px 20px #0003"><figcaption style="text-align:center">一键生成的日报图片</figcaption></figure></body>`);
  await sleep(600);
  await pair2.screenshot({path: path.join(OUT, '5_截止核对缺项和日报.png'), fullPage: true});
  await d.click('#b-cutoff'); // undo cutoff so the demo starts clean
  await b.close();
  console.log('ok');
})();
