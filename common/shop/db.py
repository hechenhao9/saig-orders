"""陶仙居小店后台的共享数据：菜单、订单、会员、记账都在同一个本地 SQLite 文件里（data/shop.db）。

#17 扫码点单、#18 语音记账、#19 评价回复、#20 海报、#21 复购助手共用这一份数据：
改一次菜单价格，点单页、海报、记账单价同时变；扫码下的单自动进账、自动给会员积分。
金额一律用"分"（整数）存，避免小数误差。数据只在店主自己的电脑上，不上传任何服务器。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("SHOP_DATA", ROOT / "data"))
DB = DATA / "shop.db"
LOCK = threading.RLock()
_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS menu_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, category TEXT, price INTEGER, unit TEXT DEFAULT '份',
  descr TEXT DEFAULT '', spicy INTEGER DEFAULT 0, veg INTEGER DEFAULT 0, signature INTEGER DEFAULT 0,
  allergens TEXT DEFAULT '', aliases TEXT DEFAULT '', sold_out INTEGER DEFAULT 0, active INTEGER DEFAULT 1,
  sort INTEGER DEFAULT 0, updated_ts REAL);
CREATE TABLE IF NOT EXISTS price_history(item_id INTEGER, old_price INTEGER, new_price INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS tables_(name TEXT PRIMARY KEY, seats INTEGER DEFAULT 4, sort INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT, no TEXT, table_name TEXT, mode TEXT, status TEXT DEFAULT '待制作',
  total INTEGER, discount INTEGER DEFAULT 0, pay INTEGER, note TEXT DEFAULT '', member_id INTEGER, coupon_id INTEGER,
  points_used INTEGER DEFAULT 0, paid INTEGER DEFAULT 0, source TEXT DEFAULT '扫码',
  scan_ts REAL, created_ts REAL, kitchen_ack_ts REAL, done_ts REAL, demo INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS order_items(order_id INTEGER, item_id INTEGER, name TEXT, price INTEGER, qty INTEGER);
CREATE TABLE IF NOT EXISTS members(
  id INTEGER PRIMARY KEY AUTOINCREMENT, nickname TEXT, phone TEXT DEFAULT '', birthday TEXT DEFAULT '',
  consent TEXT DEFAULT '{}', token TEXT UNIQUE, points INTEGER DEFAULT 0, status TEXT DEFAULT '会员',
  join_ts REAL, quit_ts REAL, demo INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS points_log(member_id INTEGER, delta INTEGER, reason TEXT, order_id INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS coupons(
  id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER, kind TEXT, value INTEGER, min_spend INTEGER DEFAULT 0,
  code TEXT UNIQUE, issued_ts REAL, expires_ts REAL, used_ts REAL, order_id INTEGER, status TEXT DEFAULT '未使用');
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, member_id INTEGER, channel TEXT, kind TEXT, content TEXT,
  status TEXT, reason TEXT DEFAULT '', ts REAL);
CREATE TABLE IF NOT EXISTS visits(member_id INTEGER, order_id INTEGER, ts REAL, amount INTEGER);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS weather(date TEXT PRIMARY KEY, kind TEXT, tmax REAL, tmin REAL, precip REAL, source TEXT);
"""


def conn() -> sqlite3.Connection:
    """One connection per thread; WAL so the kitchen screen and the phones can read while an order is written."""
    c = getattr(_local, "c", None)
    if c is not None and getattr(_local, "path", None) == str(DB):
        return c
    DATA.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, check_same_thread=False, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    c.executescript(SCHEMA)
    _local.c, _local.path = c, str(DB)
    return c


def use(path: Path) -> None:
    """Point the module at another database file (tests, demo copies)."""
    global DB, DATA
    DB, DATA = Path(path), Path(path).parent
    _local.c = None


def q(sql: str, *args) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def q1(sql: str, *args) -> dict | None:
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def x(sql: str, *args) -> int:
    with LOCK:
        c = conn()
        cur = c.execute(sql, args)
        c.commit()
        return cur.lastrowid


def get(key: str, default=None):
    r = q1("SELECT value FROM settings WHERE key=?", key)
    return json.loads(r["value"]) if r else default


def put(key: str, value) -> None:
    x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      key, json.dumps(value, ensure_ascii=False))


def yuan(cents: int) -> str:
    """1800 -> '18', 1850 -> '18.5'."""
    s = f"{cents / 100:.2f}".rstrip("0").rstrip(".")
    return s


# ---------- shop profile & owner account ----------

SHOP_DEFAULT = {
    "name": "陶仙居鱼籽炸酱面",
    "slogan": "一碗现拌的鱼籽炸酱面",
    "address": "江岸区老街（示例地址，请在后台改成门店真实地址）",
    "hours": "10:30–14:00　16:30–20:30",
    "phone": "",
    "city": "武汉",
    "lat": 30.60,
    "lon": 114.30,
    "points_per_yuan": 1,          # 每消费 1 元积 1 分
    "points_value": 100,            # 100 积分抵 1 元
    "birthday_coupon": 800,         # 生日券 8 元
    "birthday_min_spend": 2000,     # 满 20 元可用
    "coupon_days": 30,
}


def shop() -> dict:
    s = dict(SHOP_DEFAULT)
    s.update(get("shop", {}) or {})
    return s


def _hash(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()


def owner_exists() -> bool:
    return get("owner") is not None


def set_owner_password(pw: str) -> None:
    if len(pw) < 4:
        raise ValueError("密码至少 4 位")
    salt = secrets.token_hex(8)
    put("owner", {"salt": salt, "hash": _hash(pw, salt)})


def check_owner_password(pw: str) -> bool:
    o = get("owner")
    return bool(o) and hmac.compare_digest(o["hash"], _hash(pw, o["salt"]))


def secret() -> str:
    s = get("secret")
    if not s:
        s = secrets.token_hex(16)
        put("secret", s)
    return s


def sign(value: str) -> str:
    return value + "." + hmac.new(secret().encode(), value.encode(), "sha256").hexdigest()[:24]


def unsign(token: str) -> str | None:
    if not token or "." not in token:
        return None
    value = token.rsplit(".", 1)[0]
    return value if hmac.compare_digest(sign(value), token) else None


# ---------- events (server-sent to kitchen screens and open phones) ----------

_subs: list = []
_subs_lock = threading.Lock()


def subscribe():
    import queue
    qu = queue.Queue(maxsize=200)
    with _subs_lock:
        _subs.append(qu)
    return qu


def unsubscribe(qu) -> None:
    with _subs_lock:
        if qu in _subs:
            _subs.remove(qu)


def publish(kind: str, body: dict) -> None:
    msg = {"kind": kind, "ts": time.time(), **body}
    with _subs_lock:
        for qu in list(_subs):
            try:
                qu.put_nowait(msg)
            except Exception:
                pass


# ---------- hooks between modules ----------
# #17 calls emit("order_created", order) / emit("order_cancelled", order) / emit("order_paid", order);
# #18 listens to write income into the ledger, #21 to add member points.
# #21 registers HOOKS["price_adjust"](member, coupon_code, use_points, subtotal) -> dict
#   {"discount": 分, "coupon_id": id|None, "points_used": n, "lines": ["生日券 -8 元", ...]}  (raise ValueError to refuse)

HOOKS: dict = {}
_listeners: dict[str, list] = {}


def on(event: str, fn) -> None:
    lst = _listeners.setdefault(event, [])
    if fn.__name__ not in {f.__name__ for f in lst}:
        lst.append(fn)


def emit(event: str, payload: dict) -> list[str]:
    errors = []
    for fn in _listeners.get(event, []):
        try:
            fn(payload)
        except Exception as e:  # one module failing must not lose the order
            errors.append(f"{fn.__name__}: {e}")
            import traceback
            traceback.print_exc()
    return errors


def order_full(oid: int) -> dict | None:
    o = q1("SELECT * FROM orders WHERE id=?", oid)
    if o:
        o["items"] = q("SELECT * FROM order_items WHERE order_id=?", oid)
    return o


# ---------- menu ----------

MENU_SEED = [
    # name, category, price(分), unit, descr, spicy(0-2), veg, signature, allergens, aliases
    ("鱼籽炸酱面", "面", 1800, "碗", "手工碱水面，现炒肉末炸酱拌鲜鱼籽，配黄瓜丝、豆芽", 0, 0, 1, "小麦,鱼,大豆", "鱼子炸酱面,鱼籽面,炸酱面"),
    ("双份鱼籽炸酱面", "面", 2600, "碗", "鱼籽加倍，面量不变", 0, 0, 1, "小麦,鱼,大豆", "双份鱼籽,双鱼籽"),
    ("牛肉炸酱面", "面", 2200, "碗", "卤牛肉片配炸酱", 1, 0, 0, "小麦,大豆", "牛肉面"),
    ("素炸酱面", "面", 1400, "碗", "香菇豆干素酱，不含肉和鱼籽", 0, 1, 0, "小麦,大豆", "素面"),
    ("儿童小份炸酱面", "面", 1000, "碗", "面量约为常规的六成，不放辣", 0, 0, 0, "小麦,鱼,大豆", "小份,儿童面"),
    ("单人套餐", "套餐", 2400, "份", "鱼籽炸酱面 + 卤蛋 + 酸梅汤", 0, 0, 1, "小麦,鱼,大豆,蛋", "套餐,单人餐"),
    ("双人套餐", "套餐", 4600, "份", "鱼籽炸酱面×2 + 凉拌黄瓜 + 卤豆干 + 酸梅汤×2", 0, 0, 0, "小麦,鱼,大豆", "两人套餐"),
    ("凉拌黄瓜", "小菜", 800, "份", "拍黄瓜，蒜汁香醋，可选辣", 1, 1, 0, "", "拍黄瓜,黄瓜"),
    ("卤蛋", "小菜", 300, "个", "店里自卤", 0, 0, 0, "蛋", "鸡蛋,卤鸡蛋"),
    ("卤豆干", "小菜", 500, "份", "五香卤豆干", 0, 1, 0, "大豆", "豆干,豆腐干"),
    ("凉拌海带丝", "小菜", 600, "份", "酸辣口", 1, 1, 0, "", "海带丝,海带"),
    ("加鱼籽", "加料", 600, "份", "多加一份鱼籽", 0, 0, 0, "鱼", "鱼籽,鱼子"),
    ("加面", "加料", 300, "份", "多加半份面", 0, 1, 0, "小麦", "加个面"),
    ("加煎蛋", "加料", 300, "个", "单面煎蛋", 0, 0, 0, "蛋", "煎蛋,荷包蛋"),
    ("酸梅汤", "饮品", 500, "杯", "店里熬的乌梅山楂汤，冰或常温", 0, 1, 0, "", "酸梅,酸梅汁"),
    ("绿豆汤", "饮品", 400, "碗", "常温或冰", 0, 1, 0, "", "绿豆"),
    ("豆奶", "饮品", 500, "瓶", "瓶装", 0, 1, 0, "大豆", "豆浆"),
]

TABLES_SEED = [("A1", 2), ("A2", 2), ("A3", 4), ("A4", 4), ("B1", 4), ("B2", 6), ("外卖窗口", 0)]


def seed_menu(force: bool = False) -> None:
    if q1("SELECT 1 FROM menu_items LIMIT 1") and not force:
        return
    now = time.time()
    for i, m in enumerate(MENU_SEED):
        x("""INSERT OR IGNORE INTO menu_items(name,category,price,unit,descr,spicy,veg,signature,allergens,aliases,sort,updated_ts)
             VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", *m, i, now)
    for i, (t, s) in enumerate(TABLES_SEED):
        x("INSERT OR IGNORE INTO tables_(name,seats,sort) VALUES(?,?,?)", t, s, i)


def menu(include_inactive: bool = False) -> list[dict]:
    rows = q("SELECT * FROM menu_items " + ("" if include_inactive else "WHERE active=1 ") + "ORDER BY sort, id")
    return rows


def menu_version() -> str:
    """Changes whenever any price, sold-out flag or item changes: phones compare it before ordering."""
    r = q1("SELECT COUNT(*) n, COALESCE(MAX(updated_ts),0) t, COALESCE(SUM(price*(1+sold_out)),0) s FROM menu_items WHERE active=1")
    return f"{r['n']}-{int(r['t'] * 1000)}-{r['s']}"


def update_item(item_id: int, **fields) -> dict:
    allowed = {"name", "category", "price", "unit", "descr", "spicy", "veg", "signature", "allergens", "aliases",
               "sold_out", "active", "sort"}
    old = q1("SELECT * FROM menu_items WHERE id=?", item_id)
    if not old:
        raise KeyError(item_id)
    sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if "price" in sets:
        sets["price"] = int(sets["price"])
        if sets["price"] <= 0 or sets["price"] > 100000:
            raise ValueError("价格要在 0.01–1000 元之间")
        if sets["price"] != old["price"]:
            x("INSERT INTO price_history VALUES(?,?,?,?)", item_id, old["price"], sets["price"], time.time())
    if not sets:
        return old
    sets["updated_ts"] = time.time()
    x("UPDATE menu_items SET " + ",".join(f"{k}=?" for k in sets) + " WHERE id=?", *sets.values(), item_id)
    new = q1("SELECT * FROM menu_items WHERE id=?", item_id)
    publish("menu", {"item": new, "version": menu_version()})
    return new


def add_item(**f) -> dict:
    if not f.get("name") or not f.get("price"):
        raise ValueError("菜名和价格必填")
    iid = x("""INSERT INTO menu_items(name,category,price,unit,descr,spicy,veg,signature,allergens,aliases,sort,updated_ts)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            f["name"].strip(), f.get("category") or "面", int(f["price"]), f.get("unit") or "份", f.get("descr", ""),
            int(f.get("spicy") or 0), int(f.get("veg") or 0), int(f.get("signature") or 0), f.get("allergens", ""),
            f.get("aliases", ""), 999, time.time())
    new = q1("SELECT * FROM menu_items WHERE id=?", iid)
    publish("menu", {"item": new, "version": menu_version()})
    return new


def tables() -> list[dict]:
    return q("SELECT * FROM tables_ ORDER BY sort, name")


# ---------- members (shared by #17 ordering and #21 loyalty) ----------

CHANNELS = ["店内消息", "短信", "微信服务通知"]


def member_by_token(token: str) -> dict | None:
    if not token:
        return None
    m = q1("SELECT * FROM members WHERE token=?", token)
    if m:
        m["consent"] = json.loads(m["consent"] or "{}")
    return m


def member(mid: int) -> dict | None:
    m = q1("SELECT * FROM members WHERE id=?", mid)
    if m:
        m["consent"] = json.loads(m["consent"] or "{}")
    return m


def init(seed: bool = True) -> None:
    conn()
    if seed:
        seed_menu()
