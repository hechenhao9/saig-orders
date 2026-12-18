const {chromium}=require('playwright');const fs=require('fs');const R='/home/user/saig-orders/orders/16-persona-diary/samples/';
(async()=>{const b=await chromium.launch();const pg=await (await b.newContext({viewport:{width:1400,height:900},deviceScaleFactor:1,locale:'zh-CN',timezoneId:'Asia/Shanghai'})).newPage();
await pg.goto('http://127.0.0.1:8611/diary');await pg.waitForTimeout(1500);
const o=await pg.$$eval('#tasks option',os=>os.map(o=>o.value));
const plan=[[o[0],'hlp',2,'日记样例1_酷酷豚_接单方_蓝色极简.png'],[o[1],'req',0,'日记样例2_元气豚_发单方_暖橙便签.png'],[o[1],'hlp',1,'日记样例3_温柔豚_接单方_粉色手帐.png']];
for(const [v,s,t,n] of plan){await pg.selectOption('#tasks',v);await pg.selectOption('#side',s);await pg.waitForTimeout(1200);await pg.click(`#tpl [data-t="${t}"]`);await pg.waitForTimeout(800);
const d=await pg.$eval('#cv',c=>c.toDataURL('image/png'));fs.writeFileSync(R+n,Buffer.from(d.split(',')[1],'base64'));}
await b.close()})()
