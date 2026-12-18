// 店铺小助手（浏览器版）：和 engine.py 的 answer() 同一套规则，导出的静态网页离线使用。
// 只用店铺数据回答，查不到如实说"店主没有提供"。tests/test_30.py 会用 node 核对两边答案一致。
(function (root) {
  const CN_DIG = {零: 0, 〇: 0, 一: 1, 二: 2, 两: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9};
  const WEEK = {一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 日: 7, 天: 7, 七: 7, 末: 0};
  const WEEK_NAME = {1: '周一', 2: '周二', 3: '周三', 4: '周四', 5: '周五', 6: '周六', 7: '周日'};
  const UNKNOWN = '店主没有提供这项信息，我不能乱说。可以点「留言给店主」，店主看到会回复你。';
  const STOP = new Set('的了吗呢吧啊呀么嘛请问你们这个那个有没有是不是可以能不能一下多少怎么什么哪里哪个几');
  const CAT_RX = [  // 与 engine.CATEGORIES 相同
    /咖啡|拿铁|冷萃|手冲|美式|澳白|浓缩|挂耳/,
    /奶茶|柠檬茶|果茶|茶饮|凉茶|酸梅汤|豆浆|鲜榨/,
    /面包|蛋糕|曲奇|饼干|甜品|蛋挞|司康|可颂|布丁|麻薯|吐司|小贝|贝果|欧包/,
    /热干面|欢喜坨|豆皮|蛋酒|面窝|烧麦|糊汤粉|鸭脖|小吃|早点|烧烤|烤肠|烤串|玉米|煎饺|汤包|米酒|糍粑|粉|面(?!包)/,
    /银饰|银戒|戒指|耳钉|耳环|手链|项链|吊坠|饰品|胸针|发夹|S925|银/,
    /多肉|植物|仙人掌|绿植|鲜花|花束|盆栽|苔藓|花艺|种子/,
    /帆布|古着|衬衫|T恤|卫衣|手绘|钥匙扣|明信片|贴纸|帽子|包|布艺|编织|陶|蜡烛|香薰|手工皂|皂/];

  function cn2num(s) {
    if (/^\d+$/.test(s)) return parseInt(s, 10);
    let total = 0, cur = 0;
    for (const ch of s) {
      if (ch in CN_DIG) cur = CN_DIG[ch];
      else if (ch === '十') { total += (cur || 1) * 10; cur = 0; }
      else if (ch === '百') { total += (cur || 1) * 100; cur = 0; }
      else return null;
    }
    return total + cur;
  }

  function normalize(text) {
    let t = (text || '').trim();
    t = t.replace(/：/g, ':').replace(/（/g, '(').replace(/）/g, ')').replace(/～/g, '~').replace(/—/g, '-');
    t = t.replace(/[“”"『』]/g, m => ('“『'.includes(m) ? '「' : '」'));
    t = t.replace(/\s+/g, ' ');
    t = t.replace(/(元|块|块钱)(一|每)块/g, '$1每块');
    t = t.replace(/([一二两三四五六七八九十百]+|\d+)(块|元)([一二三四五六七八九])(?=[一每，,。；;、\s]|$)/g,
      (m, a, b, c) => `${cn2num(a)}.${CN_DIG[c]}元`);
    t = t.replace(/([零一二两三四五六七八九十百]+)(?=(块|元|点|毛|公里|岁))/g, m => String(cn2num(m)));
    t = t.replace(/(\d+)块钱/g, '$1元');
    t = t.replace(/(\d+)块(?=[一每]?[杯碗份个盆条对件只袋盒斤串瓶束张副枚根支罐包把顶双套次位片])/g, '$1元');
    t = t.replace(/(\d+)块(?![一二三四五六七八九\d钱])/g, '$1元');
    t = t.replace(/[¥￥]/g, '');
    return t;
  }

  function matchProducts(q, products) {
    const hits = [];
    for (const p of products) {
      const n = p.name;
      let score = 0;
      if (q.includes(n)) score = 10 + n.length;
      else {
        for (const k of [4, 3, 2]) {
          if (n.length >= k && q.includes(n.slice(-k))) { score = Math.max(score, k + 1); break; }
        }
        for (const k of [3, 2]) {
          const pre = n.slice(0, k);
          if (n.length >= k && q.includes(pre) && !['手工', '手作', '现做', '桌面', '小盆'].includes(pre)) { score = Math.max(score, k); break; }
        }
      }
      if (score) hits.push([score, p]);
    }
    hits.sort((a, b) => b[0] - a[0]);
    if (!hits.length) return [];
    const top = hits[0][0];
    return hits.filter(([s]) => s === top || s >= 10).map(([, p]) => p);
  }

  const fmtPrice = p => (p.price_max ? `${p.price}–${p.price_max} 元/${p.unit}` : `${p.price} 元/${p.unit}`);
  const plist = (ps, n = 8) => ps.slice(0, n).map(p => `${p.name} ${fmtPrice(p)}`).join('、');
  function hours(shop) {
    let s = '';
    if (shop.days_text) s += shop.days_text;
    if (shop.time_start) s += ` ${shop.time_start}–${shop.time_end}`;
    return s.trim();
  }

  const INTENTS = [
    ['greet', /^(你好|您好|hi|hello|在吗|老板好|哈喽)[!！。？?]*$/i],
    ['pay', /付款|支付|付钱|微信付|支付宝|现金|刷卡|扫码|转账|怎么付|能付|收不收|收.{0,2}(微信|支付宝|现金)|结账|买单/i],
    ['delivery', /外卖|外送|配送|送货|送到|能送|可以送|快递|邮寄|寄吗|包邮|同城|闪送|上门|送不送/i],
    ['reserve', /预订|预定|预约|定制|提前订|留一|留个|留货|订一|订做|帮我留/i],
    ['promo', /优惠|打折|折扣|便宜点|便宜一点|砍价|讲价|满减|会员|活动|送不送(东西|小礼物)/i],
    ['compare', /哪个(更)?(便宜|贵|实惠)|(便宜|贵)的?是哪|最(便宜|贵|实惠)|价格(最)?(低|高)|最低价|最高价|多少钱以内|\d+元?以[内下]/i],
    ['free_of', /里有|里面|不含|没有[\u4e00-\u9fa5]{1,3}的|不加|过敏|乳糖|素食|吃素|忌口|不辣|无糖|没糖|含不含|有没有[\u4e00-\u9fa5]{1,3}(成分|过敏)|含[\u4e00-\u9fa5]{1,3}吗|是素的|放了|用的什么|什么做的|材料|原料|配料|成分|材质|是什么银|什么豆/i],
    ['hours', /几点|什么时候|啥时候|时间|营业|出摊|开门|收摊|周[一二三四五六日天末]|星期|今天|明天|礼拜|哪天|下雨/i],
    ['where', /在哪|哪里|地址|位置|怎么走|怎么找|摊位在|地点|地方|定位|导航/i],
    ['contact', /微信号|加微信|微信(是|多少)|联系|电话|手机号|怎么找到店主|店主是谁|vx|wx/i],
    ['story', /故事|店主.{0,4}(介绍|是谁|什么人)|你们家.{0,3}(特色|特点)|特色|有什么特别|介绍一下|了解一下|做了多久|多少年/i],
    ['recommend', /推荐|招牌|必点|值得买|买什么好|选哪个/i],
    ['menu', /卖不卖|有没有卖|有卖|卖吗|卖不|^有没有[\u4e00-\u9fa5]{2,5}[吗呢？?]?$|卖什么|有什么|有啥|菜单|价目|商品|都有|有哪些|卖啥|产品|东西|价格表/i],
    ['price', /多少钱|价格|几块|几元|贵不贵|贵吗|怎么卖|单价|售价|啥价|什么价/i],
  ];
  function classifyIntent(q) {
    for (const [name, rx] of INTENTS) if (rx.test(q)) return name;
    return 'other';
  }
  function dayOf(q) {
    const m = q.match(/(?:周|星期|礼拜)([一二三四五六日天七])/);
    return m ? WEEK[m[1]] : null;
  }
  function askedItem(q) {
    const m = q.match(/(?:有没有|有|卖不卖|卖|还有|想买|买)([\u4e00-\u9fa5A-Za-z]{2,8}?)(?:吗|呢|卖|吧|？|\?|$|多少|的价格|怎么)/);
    if (!m) return '';
    const w = m[1];
    if (/^(?:什么|啥|哪些|东西|商品|的|没有|多少|优惠|活动)$/.test(w)) return '';
    return w;
  }
  function productish(w) {
    if (CAT_RX.some(rx => rx.test(w))) return true;
    return /(茶|奶|酒|饮|汁|水|面|粉|饭|饼|糕|包|衣|衫|裤|帽|鞋|戒|链|钉|环|花|草|盆|杯|糖|果|糕|球|扣|子|萝|兰|竹|菊|植|肉|酱|蛋|豆)$/.test(w);
  }
  function quote(shop, q) {
    const chars = new Set([...q].filter(ch => ch >= '\u4e00' && ch <= '\u9fa5' && !STOP.has(ch) && !'店主老板摊位家问吃买卖要会好用'.includes(ch)));
    const bigrams = new Set();
    for (let i = 0; i < q.length - 1; i++) {
      const b = q.slice(i, i + 2);
      if (![...b].some(c => STOP.has(c))) bigrams.add(b);
    }
    let best = '', score = 0;
    for (const f of shop.facts || []) {
      if (/\d+\s*元/.test(f) && !/满\d+元/.test(f)) continue;
      let s = 0;
      chars.forEach(ch => { if (f.includes(ch)) s += 1; });
      bigrams.forEach(b => { if (f.includes(b)) s += 2; });
      if (s > score) { best = f; score = s; }
    }
    return score >= 3 ? best : '';
  }
  const facts2 = p => (p.facts || []).slice(0, 2).join('；');

  function answer(shop, question) {
    const q = normalize(question).trim();
    const products = shop.products || [];
    let intent = classifyIntent(q);
    const hit = matchProducts(q, products);
    if (hit.length && ['other', 'menu', 'recommend'].includes(intent) && /有没有|有吗|卖不卖|卖吗|还有|多少|价|钱/.test(q)) intent = 'price';
    if (hit.length && intent === 'free_of' && /多少钱|价格|几块|怎么卖/.test(q)) intent = 'price';
    const out = (text, grounded, unknown = false) => ({answer: text, intent, grounded, unknown});

    if (!hit.length && ['where', 'other', 'free_of', 'story'].includes(intent)) {
      for (const f of shop.facts || []) {
        const mm = f.match(/^([\u4e00-\u9fa5A-Za-z0-9]{2,4}?)(?:是|都是|用的是|来自|产自)/);
        if (mm && q.includes(mm[1]) && !['我们', '我', '每件', '每个', '每盆', '每杯'].includes(mm[1])) return out(`店主原话：「${f}」。`, ['facts']);
      }
    }
    if (intent === 'free_of' && /材质|什么银|什么料|用料|原料|材料|什么做的/.test(q)) {
      const fs = [...(shop.facts || [])].sort((a, b) => (/料|材|S925/.test(a) ? 0 : 1) - (/料|材|S925/.test(b) ? 0 : 1));
      for (const f of fs) {
        if (/料|材|S925|银/.test(f) && !f.includes('「') && !/\d+\s*元/.test(f)) return out(`店主原话：「${f}」。`, ['facts']);
      }
    }
    const unknown = () => {
      const qu = quote(shop, q);
      if (qu) return out(`店主原话：「${qu}」。更多细节店主没有提供，可以留言问店主。`, ['facts']);
      return out(UNKNOWN, [], true);
    };

    if (intent === 'greet') return out(`你好，这里是「${shop.name}」的店铺小助手。可以问我卖什么、多少钱、几点出摊、在哪里、能不能微信付。`, ['name']);

    if (intent === 'price') {
      if (hit.length) return out(hit.slice(0, 3).map(p => `${p.name}：${fmtPrice(p)}`).join('；') + '。', ['products']);
      const ask = askedItem(q);
      if (ask && productish(ask)) return out(`店里的商品列表里没有「${ask}」。目前在售：${plist(products)}。`, ['products']);
      return out(`目前在售：${plist(products)}。`, ['products']);
    }
    if (intent === 'menu') {
      const ask = askedItem(q);
      if (ask && !hit.length && /有没有|有吗|卖不卖|卖吗|有卖/.test(q)) {
        if (!productish(ask)) return unknown();
        return out(`店里的商品列表里没有「${ask}」。目前在售：${plist(products)}。`, ['products']);
      }
      if (!products.length) return unknown();
      return out(`「${shop.name}」目前在售 ${products.length} 样：${plist(products)}。`, ['products']);
    }
    if (intent === 'compare') {
      if (!products.length) return unknown();
      const cands = hit.length >= 2 ? hit : products;
      const m = q.match(/(\d+)\s*元?以[内下]/);
      if (m) {
        const lim = parseFloat(m[1]);
        const ok = products.filter(p => p.price <= lim);
        if (!ok.length) return out(`${m[1]} 元以内的商品没有。目前价格从 ${Math.min(...products.map(p => p.price))} 元起。`, ['products']);
        return out(`${m[1]} 元以内的有：${plist(ok)}。`, ['products']);
      }
      const asc = [...cands].sort((a, b) => a.price - b.price);
      if (/贵|高/.test(q) && !/便宜|实惠|低/.test(q)) {
        const p = asc[asc.length - 1];
        return out(`价格高的是${p.name}，${fmtPrice(p)}。按价格从高到低：${plist([...asc].reverse())}。`, ['products']);
      }
      const p = asc[0];
      return out(`价格低的是${p.name}，${fmtPrice(p)}。按价格从低到高：${plist(asc)}。`, ['products']);
    }
    if (intent === 'free_of') {
      let rest = q;
      for (const p of hit) rest = rest.split(p.name).join('');
      let m = rest.match(/(?:不含|不加|不放)([\u4e00-\u9fa5]{1,3}?)(?:的|吗|成分|过敏|呢|？|\?|$)/)
        || rest.match(/(?:含不含|没有)([\u4e00-\u9fa5]{1,3}?)(?:的|吗|成分|过敏|呢|？|\?|$)/)
        || rest.match(/(?:含有?|有没有|对|放了|加了|放|加|里有|里面有|有)([\u4e00-\u9fa5]{1,3}?)(?:的|吗|成分|过敏|呢|没|不|？|\?|$)/);
      if (m && /^(?:什么|啥|哪些|没有|什|料)$/.test(m[1])) m = null;
      let item = m ? m[1] : (/乳糖|牛奶|奶制品/.test(q) ? '奶' : q.includes('辣') ? '辣' : q.includes('糖') ? '糖' : '');
      item = item.replace(/^不+/, '');
      item = {牛奶: '奶', 乳制品: '奶', 乳糖: '奶', 奶制品: '奶'}[item] || item;
      const scope = hit.length ? hit : products;
      if (item) {
        const yes = scope.filter(p => (p.free_of || []).some(f => item.includes(f) || f.includes(item)) || (p.options || []).some(o => o.includes(item) && /不|无|去/.test(o)));
        const has = scope.filter(p => (p.contains || []).some(c => item.includes(c) || c.includes(item)));
        if (hit.length === 1) {
          const p = hit[0];
          if (yes.includes(p)) return out(`${p.name}：店主写明「${facts2(p)}」。`, ['products.free_of']);
          if (has.includes(p)) return out(`${p.name}含${item}（店主写明：「${facts2(p)}」）。`, ['products.contains']);
          if ((p.facts || []).length) return out(`关于${p.name}，店主只写了：「${facts2(p)}」，没有提供是否含${item}的信息，建议留言问店主。`, ['products.facts'], true);
          return out(`店主没有提供${p.name}的成分或用料信息，我不能乱说。可以点「留言给店主」问清楚。`, [], true);
        }
        if (yes.length) return out(`${item === '辣' ? '不辣' : '不含' + item}的，店主写明的有：` + yes.map(p => `${p.name}（${(p.facts || []).slice(0, 1).join('；')}）`).join('；') + '。', ['products.free_of']);
        if (has.length) return out(`店主写明含${item}的有：${has.map(p => p.name).join('、')}。其它商品店主没有提供配料信息。`, ['products.contains'], true);
        return out(`店主没有提供商品是否含${item}的信息，我不能乱说。可以点「留言给店主」问清楚。`, [], true);
      }
      if (hit.length && (hit[0].facts || []).length) return out(`${hit[0].name}：店主写明「${facts2(hit[0])}」。`, ['products.facts']);
      if (hit.length) return out(`店主没有提供${hit[0].name}的成分或用料信息，我不能乱说。可以点「留言给店主」问清楚。`, [], true);
      return unknown();
    }
    if (intent === 'hours') {
      const h = hours(shop);
      if (!h) return unknown();
      if (q.includes('下雨') || q.includes('天气')) {
        if (shop.time_note) return out(`店主说：${shop.time_note}。平时出摊时间：${h}。`, ['time_note']);
        return out(`店主没有提供下雨天是否出摊的信息。平时出摊时间：${h}，出发前可以留言问店主。`, ['days'], true);
      }
      let d = dayOf(q);
      if (/收摊|几点(结束|关|走)/.test(q) && shop.time_end) {
        let pre = '';
        if (d !== null && shop.days) pre = `${WEEK_NAME[d]}${shop.days.includes(d) ? '出摊' : '不出摊'}。`;
        return out(`${pre}收摊时间是 ${shop.time_end}（${h}）。`, ['time_end']);
      }
      if (d === null && /周末/.test(q)) d = 6;
      if (d !== null && shop.days) {
        let on = shop.days.includes(d);
        const word = /周末/.test(q) ? '周末' : WEEK_NAME[d];
        if (/周末/.test(q)) on = shop.days.includes(6) || shop.days.includes(7);
        return out(`${word}${on ? '出摊' : '不出摊'}。出摊时间：${h}。`, ['days']);
      }
      return out(`出摊时间：${h}` + (shop.location ? `，地点：${shop.location}` : '') + '。', ['days', 'time']);
    }
    if (intent === 'where') {
      if (!shop.location) return unknown();
      return out(`摊位在${shop.location}` + (hours(shop) ? `，出摊时间 ${hours(shop)}` : '') + '。', ['location']);
    }
    if (intent === 'pay') {
      const pay = shop.payment || {};
      if (!Object.keys(pay).length) return unknown();
      const okList = Object.entries(pay).filter(([, v]) => v).map(([k]) => k).join('、');
      for (const [k, rx] of [['微信', /微信/], ['支付宝', /支付宝/], ['现金', /现金/], ['银行卡', /银行卡|刷卡/]]) {
        if (rx.test(q)) {
          if (k in pay) return out(`${pay[k] ? '可以' : '不支持'}${k}付款。店主写的付款方式：${okList}。`, ['payment']);
          return out(`店主没有说能不能用${k}，写明可以用的是：${okList}。`, ['payment'], true);
        }
      }
      return out(`付款方式：${okList}。`, ['payment']);
    }
    if (intent === 'delivery') {
      if (shop.delivery === null || shop.delivery === undefined) return unknown();
      if (shop.delivery) return out(`可以送。店主说：${shop.delivery_note || '可以配送'}。`, ['delivery']);
      return out(`不送，需要到摊位购买（店主说：${shop.delivery_note}）。摊位在${shop.location || '店主未写明'}。`, ['delivery']);
    }
    if (intent === 'reserve') {
      if (shop.reservation === null || shop.reservation === undefined) return unknown();
      if (shop.reservation) return out(`可以。店主说：${shop.reservation_note}${shop.wechat ? `，微信 ${shop.wechat}` : ''}。`, ['reservation']);
      return out(`不接受预订（店主说：${shop.reservation_note}），出摊时现场购买。`, ['reservation']);
    }
    if (intent === 'promo') {
      if (shop.promo) return out(`店主写的优惠：${shop.promo}。其它优惠店主没有提供。`, ['promo']);
      return out('店主没有提供优惠或议价信息，价格按标价。可以留言问店主。', [], true);
    }
    if (intent === 'contact') {
      if (shop.wechat) return out(`店主微信：${shop.wechat}（虚构示例）。也可以点「留言给店主」。`, ['wechat']);
      if (shop.phone) return out(`店主电话：${shop.phone}。`, ['phone']);
      return unknown();
    }
    if (intent === 'story') {
      if (shop.story) return out(`店主说：${shop.story}`, ['story']);
      return unknown();
    }
    if (intent === 'recommend') {
      if (shop.signature) {
        const sp = matchProducts(shop.signature, products);
        return out(`店主写的招牌是${shop.signature}${sp.length ? `，${fmtPrice(sp[0])}` : ''}。全部商品：${plist(products)}。`, ['signature']);
      }
      return out(`店主没有指定推荐款，我不替店主推荐。目前在售：${plist(products)}。`, ['products']);
    }
    if (hit.length) {
      const p = hit[0];
      if ((p.facts || []).length) return out(`${p.name}：${fmtPrice(p)}。店主写明：「${facts2(p)}」。其它情况店主没有提供。`, ['products']);
      return out(`${p.name}：${fmtPrice(p)}。你问的这一点店主没有提供，可以留言问店主。`, ['products'], true);
    }
    return unknown();
  }

  const api = {answer, normalize, matchProducts, fmtPrice, UNKNOWN};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.ShopAgent = api;
})(typeof window !== 'undefined' ? window : globalThis);
