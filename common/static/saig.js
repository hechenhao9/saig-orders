// Shared front-end helpers: image stage with polygon / line drawing, and a tiny line chart.
const SAIG = {};

SAIG.$ = (s, r = document) => r.querySelector(s);

SAIG.api = async (url, opts = {}) => {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
};

SAIG.postJSON = (url, body) => SAIG.api(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

// Stage: draws an image and overlays (polygons, lines) in image-pixel coordinates.
SAIG.Stage = class {
  constructor(canvas) {
    this.c = canvas; this.ctx = canvas.getContext('2d');
    this.img = null; this.mode = null; this.draft = [];
    this.shapes = {};       // name -> {type:'poly'|'line', pts:[[x,y]], color, label}
    this.onShape = null;    // callback(name, pts)
    canvas.addEventListener('click', e => this.click(e));
    canvas.addEventListener('dblclick', e => this.finish());
    canvas.addEventListener('mousemove', e => { if (this.mode) { this.hover = this.pt(e); this.draw(); } });
  }
  pt(e) {
    const r = this.c.getBoundingClientRect();
    return [Math.round((e.clientX - r.left) * this.c.width / r.width), Math.round((e.clientY - r.top) * this.c.height / r.height)];
  }
  setImage(src) {
    return new Promise(res => {
      const im = new Image();
      im.onload = () => { this.img = im; this.c.width = im.naturalWidth; this.c.height = im.naturalHeight; this.draw(); res(im); };
      im.src = src;
    });
  }
  start(name, type, color, label) { this.mode = {name, type, color, label}; this.draft = []; this.draw(); }
  click(e) {
    if (!this.mode) return;
    this.draft.push(this.pt(e));
    if (this.mode.type === 'line' && this.draft.length === 2) this.finish();
    else this.draw();
  }
  finish() {
    if (!this.mode) return;
    const m = this.mode;
    // a dblclick adds a duplicate point: drop it
    if (this.draft.length > 1) { const a = this.draft.at(-1), b = this.draft.at(-2); if (Math.abs(a[0] - b[0]) < 3 && Math.abs(a[1] - b[1]) < 3) this.draft.pop(); }
    if ((m.type === 'poly' && this.draft.length >= 3) || (m.type === 'line' && this.draft.length === 2)) {
      this.shapes[m.name] = {type: m.type, pts: this.draft, color: m.color, label: m.label};
      this.onShape && this.onShape(m.name, this.draft);
    }
    this.mode = null; this.draft = []; this.draw();
  }
  set(name, type, pts, color, label) {
    if (!pts || !pts.length) { delete this.shapes[name]; } else { this.shapes[name] = {type, pts, color, label}; }
    this.draw();
  }
  draw() {
    const g = this.ctx;
    if (!this.img) return;
    g.drawImage(this.img, 0, 0);
    const lw = Math.max(2, this.c.width / 400), fs = Math.max(14, this.c.width / 60);
    const path = (pts, close, color, fill) => {
      g.beginPath(); pts.forEach((p, i) => i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]));
      if (close) g.closePath();
      if (fill) { g.fillStyle = fill; g.fill(); }
      g.strokeStyle = color; g.lineWidth = lw * 1.5; g.stroke();
    };
    for (const s of Object.values(this.shapes)) {
      path(s.pts, s.type === 'poly', s.color, s.type === 'poly' ? s.color + '22' : null);
      if (s.type === 'line') { // arrow showing the "in" direction (left side of A->B)
        const [a, b] = s.pts, mx = (a[0] + b[0]) / 2, my = (a[1] + b[1]) / 2;
        const dx = b[0] - a[0], dy = b[1] - a[1], L = Math.hypot(dx, dy) || 1;
        const nx = -dy / L * 40, ny = dx / L * 40;
        path([[mx, my], [mx - nx, my - ny]], false, s.color);
      }
      if (s.label) { g.font = `${fs}px sans-serif`; g.fillStyle = s.color; g.fillText(s.label, s.pts[0][0] + 6, s.pts[0][1] + fs + 4); }
    }
    if (this.mode && this.draft.length) {
      const pts = this.hover ? [...this.draft, this.hover] : this.draft;
      path(pts, false, this.mode.color);
    }
  }
};

// Minimal line chart on a canvas. series: [{name, color, pts:[[x,y]], dash}]
SAIG.chart = (canvas, series, opt = {}) => {
  const g = canvas.getContext('2d'), W = canvas.width, H = canvas.height, P = 34;
  g.clearRect(0, 0, W, H);
  const all = series.flatMap(s => s.pts);
  if (!all.length) return;
  const xs = all.map(p => p[0]), ys = all.map(p => p[1]).concat(opt.hlines ? opt.hlines.map(h => h.y) : []);
  const x0 = Math.min(...xs), x1 = Math.max(...xs) || 1, y0 = 0, y1 = Math.max(...ys) * 1.15 || 1;
  const X = x => P + (x - x0) / ((x1 - x0) || 1) * (W - P - 10), Y = y => H - 22 - (y - y0) / (y1 - y0) * (H - 32);
  g.strokeStyle = '#e5e7eb'; g.fillStyle = '#6b7280'; g.font = '11px sans-serif';
  for (let i = 0; i <= 4; i++) { const v = y0 + (y1 - y0) * i / 4; g.beginPath(); g.moveTo(P, Y(v)); g.lineTo(W - 8, Y(v)); g.stroke(); g.fillText(v.toFixed(v < 10 ? 1 : 0), 2, Y(v) + 4); }
  g.fillText(opt.xlabel || '', W - 70, H - 6);
  g.fillText(String(x0), P, H - 6); g.fillText(String(x1), X(x1) - 16, H - 6);
  for (const h of opt.hlines || []) { g.setLineDash([3, 3]); g.strokeStyle = h.color; g.beginPath(); g.moveTo(P, Y(h.y)); g.lineTo(W - 8, Y(h.y)); g.stroke(); g.setLineDash([]); }
  for (const s of series) {
    g.strokeStyle = s.color; g.lineWidth = 2; g.setLineDash(s.dash ? [6, 4] : []);
    g.beginPath(); s.pts.forEach((p, i) => i ? g.lineTo(X(p[0]), Y(p[1])) : g.moveTo(X(p[0]), Y(p[1]))); g.stroke();
    g.setLineDash([]); g.fillStyle = s.color;
    if (!s.dash) s.pts.forEach(p => { g.beginPath(); g.arc(X(p[0]), Y(p[1]), 2.5, 0, 7); g.fill(); });
  }
  let lx = P + 4; for (const s of series) { g.fillStyle = s.color; g.fillRect(lx, 4, 10, 3); g.fillStyle = '#374151'; g.fillText(s.name, lx + 14, 9); lx += g.measureText(s.name).width + 30; }
};

SAIG.fileToDataURL = f => new Promise(res => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(f); });
