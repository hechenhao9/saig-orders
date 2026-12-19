"""大模型接入层（#11–#34 共用）。

一处配置，所有题通用。配置来源（后者覆盖前者）：
    1. 仓库根目录的 llm.env（双击「配置大模型.cmd」或在任一页面右下角「AI」面板里填写，不入库）
    2. 环境变量 SAIG_LLM_PROVIDER / SAIG_LLM_API_KEY / SAIG_LLM_MODEL / SAIG_LLM_BASE_URL
       / SAIG_LLM_VISION_MODEL / SAIG_LLM_IMAGE_MODEL

默认用比赛方统一接口 https://llm.markyin.com/v1（Qwen / DeepSeek / Kimi / GLM / 通义万相）。
也支持任何 OpenAI 兼容接口：智谱 GLM、DeepSeek、通义千问、Kimi、硅基流动、豆包、本机 Ollama。

设计原则：
    - 大模型负责理解和表达（听懂顾客的话、写回复、讲故事、出方案文字）；
    - 价格、库存、史实、金额等事实仍由各题自己的数据和规则给出，并对模型输出做校验；
    - 调用失败（断网、欠费、超时）自动退回本地规则引擎，页面照常可用，并在页面上标明本次用的是哪种。
    - 每次调用写一行到 data/ai_calls.jsonl（时间、题号、用途、模型、耗时、是否成功），可当场给评委看。
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

try:  # 模块用了延迟注解，路由参数里的 Request 必须在模块级可见，FastAPI 才能生成 /openapi.json 和 /docs
    from fastapi import Request
except ImportError:  # 只用 chat() 等函数、不装路由时不需要 FastAPI
    Request = None  # type: ignore[assignment,misc]

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / "llm.env"
LOG_FILE = ROOT / "data" / "ai_calls.jsonl"

PROVIDERS: dict[str, dict] = {
    # 比赛方统一接口（阿里云百炼 Token Plan 团队版）：https://llm.markyin.com/saig/
    # 选型依据 docs/大模型接入.md「选型实测」：问答解析用最快的 qwen3.8-flash，长文写作和看图用 qwen4-max，
    # 空回复/502/超时时换 deepseek-v4.1-flash，画图用 qwen-image-2.0（20 秒、写实）。
    "saig": {"name": "SAIG 比赛接口", "base": "https://llm.markyin.com/v1", "model": "qwen3.8-flash",
             "write": "qwen4-max", "fallback": "deepseek-v4.1-flash",
             "vision": "qwen4-max", "image": "qwen-image-2.0", "signup": "https://llm.markyin.com/saig/"},
    "zhipu": {"name": "智谱 GLM", "base": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4-flash",
              "vision": "glm-4v-flash", "image": "cogview-3-flash", "signup": "https://open.bigmodel.cn/usercenter/apikeys"},
    "deepseek": {"name": "DeepSeek", "base": "https://api.deepseek.com", "model": "deepseek-chat",
                 "vision": "", "image": "", "signup": "https://platform.deepseek.com/api_keys"},
    "qwen": {"name": "通义千问", "base": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus",
             "vision": "qwen-vl-plus", "image": "", "signup": "https://bailian.console.aliyun.com/?apiKey=1"},
    "kimi": {"name": "Kimi", "base": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k",
             "vision": "moonshot-v1-8k-vision-preview", "image": "", "signup": "https://platform.moonshot.cn/console/api-keys"},
    "siliconflow": {"name": "硅基流动", "base": "https://api.siliconflow.cn/v1", "model": "Qwen/Qwen2.5-7B-Instruct",
                    "vision": "Qwen/Qwen2.5-VL-32B-Instruct", "image": "Kwai-Kolors/Kolors",
                    "signup": "https://cloud.siliconflow.cn/account/ak"},
    "doubao": {"name": "豆包（火山方舟）", "base": "https://ark.cn-beijing.volces.com/api/v3", "model": "",
               "vision": "", "image": "", "signup": "https://console.volcengine.com/ark"},
    "ollama": {"name": "本机 Ollama", "base": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b",
               "vision": "", "image": "", "signup": "https://ollama.com"},
    "custom": {"name": "其他 OpenAI 兼容接口", "base": "", "model": "", "vision": "", "image": "", "signup": ""},
}

KEYS = ("SAIG_LLM_PROVIDER", "SAIG_LLM_API_KEY", "SAIG_LLM_MODEL", "SAIG_LLM_BASE_URL", "SAIG_LLM_WRITE_MODEL",
        "SAIG_LLM_FALLBACK_MODEL",
        "SAIG_LLM_VISION_MODEL", "SAIG_LLM_IMAGE_MODEL")

_lock = threading.Lock()
_file_cache: dict = {"mtime": None, "vals": {}}
_stats = {"calls": 0, "ok": 0, "fail": 0, "last_error": "", "last_ms": None, "last_ts": None}
_resolved_model: dict[str, str] = {}


# ---------------------------------------------------------------- config
def _read_env_file() -> dict:
    try:
        m = ENV_FILE.stat().st_mtime
    except OSError:
        return {}
    if _file_cache["mtime"] != m:
        vals = {}
        for line in ENV_FILE.read_text("utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"').strip("'")
        _file_cache.update(mtime=m, vals=vals)
    return _file_cache["vals"]


def config() -> dict:
    """Effective config: llm.env, overridden by environment variables, filled from provider presets."""
    vals = dict(_read_env_file())
    for k in KEYS:
        if os.environ.get(k):
            vals[k] = os.environ[k]
    # legacy per-team variables still honoured
    for pre in ("SHOP_LLM_", "TUNTUN_LLM_"):
        base = os.environ.get(pre + "BASE_URL") or os.environ.get(pre + "BASE")
        if base and not vals.get("SAIG_LLM_BASE_URL"):
            vals["SAIG_LLM_BASE_URL"] = base
            vals.setdefault("SAIG_LLM_API_KEY", os.environ.get(pre + "API_KEY") or os.environ.get(pre + "KEY", ""))
            vals.setdefault("SAIG_LLM_MODEL", os.environ.get(pre + "MODEL", ""))
    prov = vals.get("SAIG_LLM_PROVIDER") or _guess_provider(vals.get("SAIG_LLM_BASE_URL", ""))
    if not prov and vals.get("SAIG_LLM_API_KEY", "").startswith("sk-cnact-"):
        prov = "saig"
    p = PROVIDERS.get(prov, PROVIDERS["custom"])
    return {
        "provider": prov,
        "provider_name": p["name"],
        "base": (vals.get("SAIG_LLM_BASE_URL") or p["base"]).rstrip("/"),
        "key": vals.get("SAIG_LLM_API_KEY", ""),
        "model": vals.get("SAIG_LLM_MODEL") or p["model"],
        "vision": vals.get("SAIG_LLM_VISION_MODEL") or p["vision"],
        "image": vals.get("SAIG_LLM_IMAGE_MODEL") or p["image"],
        # 长文写作（文案、报告、讲解）可用更强的模型；不填就和 model 一样
        "write": vals.get("SAIG_LLM_WRITE_MODEL") or p.get("write") or "",
        "fallback": vals.get("SAIG_LLM_FALLBACK_MODEL") or p.get("fallback") or "",
    }


def _guess_provider(base: str) -> str:
    for k, p in PROVIDERS.items():
        if p["base"] and base and base.rstrip("/").startswith(p["base"].rstrip("/").rsplit("/", 1)[0]):
            return k
    return "custom" if base else ""


def enabled() -> bool:
    c = config()
    return bool(c["base"] and c["model"] and (c["key"] or c["provider"] == "ollama"))


def vision_enabled() -> bool:
    return enabled() and bool(config()["vision"])


def image_enabled() -> bool:
    return enabled() and bool(config()["image"])


def status() -> dict:
    c = config()
    on = enabled()
    return {
        "enabled": on,
        "provider": c["provider"] if on else None,
        "provider_name": c["provider_name"] if on else None,
        "model": (_resolved_model.get("chat") or c["model"]) if on else None,
        "vision_model": c["vision"] if on else None,
        "write_model": (c["write"] or c["model"]) if on else None,
        "fallback_model": c.get("fallback") if on else None,
        "image_model": c["image"] if on else None,
        "key_hint": (c["key"][:4] + "…" + c["key"][-4:]) if len(c["key"]) > 12 else ("已填" if c["key"] else ""),
        **_stats,
    }


def label() -> str:
    """Short text for a page: '智谱 GLM · glm-4-flash' or '本地规则（未配置大模型）'."""
    s = status()
    return f"{s['provider_name']} · {s['model']}" if s["enabled"] else "本地规则（未配置大模型）"


def save_config(provider: str, key: str, model: str = "", base: str = "", vision: str = "", image: str = "") -> dict:
    if provider not in PROVIDERS:
        raise ValueError("未知的服务商")
    if key.strip() in ("", "__keep__"):
        key = config()["key"]
    lines = ["# 大模型配置（由页面或「配置大模型.cmd」生成；不要提交到 GitHub）",
             f"SAIG_LLM_PROVIDER={provider}", f"SAIG_LLM_API_KEY={key.strip()}"]
    for k, v in (("SAIG_LLM_MODEL", model), ("SAIG_LLM_BASE_URL", base),
                 ("SAIG_LLM_VISION_MODEL", vision), ("SAIG_LLM_IMAGE_MODEL", image)):
        if v and v.strip():
            lines.append(f"{k}={v.strip()}")
    ENV_FILE.write_text("\n".join(lines) + "\n", "utf-8")
    _file_cache["mtime"] = None
    _resolved_model.clear()
    return status()


# ---------------------------------------------------------------- transport
def _log(order: str, purpose: str, model: str, ms: int, ok: bool, err: str = "") -> None:
    with _lock:
        _stats["calls"] += 1
        _stats["ok" if ok else "fail"] += 1
        _stats["last_ms"], _stats["last_ts"] = ms, time.time()
        if not ok:
            _stats["last_error"] = err[:200]
        try:
            LOG_FILE.parent.mkdir(exist_ok=True)
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "order": order, "purpose": purpose,
                                    "model": model, "ms": ms, "ok": ok, "error": err[:200]}, ensure_ascii=False) + "\n")
        except OSError:
            pass


def _post(path: str, body: dict, timeout: float) -> dict:
    c = config()
    req = urllib.request.Request(c["base"] + path, data=json.dumps(body).encode("utf-8"), headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + c["key"]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from None


def list_models(timeout: float = 10) -> list[str]:
    c = config()
    req = urllib.request.Request(c["base"] + "/models", headers={"Authorization": "Bearer " + c["key"]})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("id") for m in data.get("data", []) if m.get("id")]
    except Exception:
        return []


def _model_missing(err: str) -> bool:
    return bool(re.search(r"model|模型", err, re.I) and re.search(r"not.?(exist|found)|不存在|invalid|unknown|1211", err, re.I))


WRITE_PURPOSES = ("文案", "报告", "回复草稿", "提醒", "整改说明")  # 长文写作；页面即时问答仍用快模型


def _floors(c: dict, purpose: str, max_tokens: int, timeout: float) -> tuple[int, float]:
    """比赛方接口的模型多为推理模型：即使关了思考，思考内容仍占输出额度。实测 max_tokens 小于 2000 时
    11/16 组调用被截断成空串（finish_reason=length），所以按用途给下限。"""
    if c["provider"] != "saig":
        return max_tokens, timeout
    writing = any(w in purpose for w in WRITE_PURPOSES)
    # 这里是单次请求的超时（即时问答 20 秒、写作 60 秒）；用户实际等待的上限更短，见 QA_DEADLINE / WRITE_DEADLINE
    return max(max_tokens, 4000 if writing else 2000), (max(timeout, 60) if writing else 20)


def _one(body: dict, timeout: float) -> tuple[str, str]:
    data = _post("/chat/completions", body, timeout)
    ch = data["choices"][0]
    txt = (ch["message"].get("content") or "").strip()
    txt = re.sub(r"^<think>.*?</think>\s*", "", txt, flags=re.S).strip()
    return txt, ch.get("finish_reason") or ""


def chat(messages: list[dict], temperature: float = 0.3, max_tokens: int = 800, timeout: float = 30,
         order: str = "", purpose: str = "chat", json_mode: bool = False, model: str | None = None) -> str | None:
    """Return the model's reply text, or None when disabled or on any error (callers then use their offline engine).

    用途里含「文案/报告/回复…」时用写作模型。主模型迟迟不回就并行问备用模型，谁先到用谁，并有总等待上限（见 _hedged）。"""
    if not enabled():
        return None
    c = config()
    writing = any(w in purpose for w in WRITE_PURPOSES)
    use = model or (c["write"] if writing and c["write"] else None) or _resolved_model.get("chat") or c["model"]
    max_tokens, timeout = _floors(c, purpose, max_tokens, timeout)
    body = {"model": use, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    if json_mode and c["provider"] in ("deepseek", "qwen", "zhipu", "kimi", "saig"):
        body["response_format"] = {"type": "json_object"}
    if c["provider"] in ("saig", "qwen") and re.match(r"qwen\d", use):
        body["enable_thinking"] = False  # 页面问答要快：关掉 Qwen 的思考模式
    fallback = None if model else c.get("fallback")
    if not fallback or fallback == use:
        return _attempts(body, timeout, order, purpose, pinned=bool(model), fallback=None)
    if writing:      # 写作：主模型 10 秒没写完就并行让备用模型也写，最多等 45 秒
        return _hedged(body, min(timeout, WRITE_DEADLINE), order, purpose, fallback, WRITE_HEDGE_AFTER)
    return _hedged(body, min(timeout, QA_DEADLINE), order, purpose, fallback, HEDGE_AFTER)


# 等待上限（秒）。页面上的即时问答最多等 QA_DEADLINE，过了就返回 None，调用方立即用本地引擎回答；
# 可用环境变量调整，例如网络很慢的现场把 SAIG_LLM_QA_DEADLINE 调大。
HEDGE_AFTER = float(os.environ.get("SAIG_LLM_HEDGE_AFTER", "4"))           # 即时问答：主模型 4 秒没回就并行问备用模型
QA_DEADLINE = float(os.environ.get("SAIG_LLM_QA_DEADLINE", "9"))
WRITE_HEDGE_AFTER = float(os.environ.get("SAIG_LLM_WRITE_HEDGE_AFTER", "10"))
WRITE_DEADLINE = float(os.environ.get("SAIG_LLM_WRITE_DEADLINE", "45"))
_pool = None


def _executor():
    global _pool
    if _pool is None:
        from concurrent.futures import ThreadPoolExecutor
        _pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix="llm")   # 超过等待上限被放弃的请求仍占线程到超时，留足余量
    return _pool


def _hedged(body: dict, timeout: float, order: str, purpose: str, fallback: str, hedge_after: float) -> str | None:
    """不让用户干等：主模型先发；hedge_after 秒内没有结果（连接偶发建不起来、排队、写得慢），
    并行向备用模型再发一份，谁先给出非空答案用谁；到 timeout 仍没有就返回 None，调用方走本地引擎。"""
    from concurrent.futures import FIRST_COMPLETED, wait

    deadline = time.time() + timeout
    ex = _executor()
    running = {ex.submit(_attempts, dict(body), timeout, order, purpose, False, None)}
    hedged = False
    while running:
        left = deadline - time.time()
        if left <= 0:
            break
        done, running = wait(running, timeout=left if hedged else min(left, hedge_after), return_when=FIRST_COMPLETED)
        for f in done:
            txt = f.result()
            if txt:
                return txt
        if not hedged:                       # 主模型超过 HEDGE_AFTER 秒或已经失败：发备用
            hedged = True
            alt = dict(body, model=fallback)
            alt.pop("enable_thinking", None)
            running = set(running) | {ex.submit(_attempts, alt, max(1.0, deadline - time.time()), order, purpose, True, None)}
    return None


def _attempts(body: dict, timeout: float, order: str, purpose: str, pinned: bool, fallback: str | None) -> str | None:
    """同步调用一条线路：模型名不对时自动改用可用模型，接口不认的参数去掉重试；给了 fallback 时失败后顺序换备用。"""
    c = config()
    t0 = time.time()
    err = ""
    for attempt in range(3):
        try:
            txt, fin = _one(body, timeout)
            if txt:
                _log(order, purpose, body["model"], int((time.time() - t0) * 1000), True)
                return txt
            err = f"空回复（finish_reason={fin or '?'}）"
        except Exception as e:  # noqa: BLE001
            err = str(e)
            if attempt == 0 and not pinned and _model_missing(err):
                alt = _pick_available(c["model"])
                if alt and alt != body["model"]:
                    _resolved_model["chat"] = body["model"] = alt
                    continue
            if ("response_format" in body or "enable_thinking" in body) and "400" in err:
                body.pop("response_format", None)
                body.pop("enable_thinking", None)
                continue
        if fallback and body["model"] != fallback:  # 空回复 / 502 / 超时：换备用模型再试一次
            _log(order, purpose, body["model"], int((time.time() - t0) * 1000), False, err)
            body["model"] = fallback
            body.pop("enable_thinking", None)
            t0 = time.time()
            continue
        break
    _log(order, purpose, body["model"], int((time.time() - t0) * 1000), False, err)
    return None


def _pick_available(want: str) -> str | None:
    ids = list_models()
    if not ids:
        return None
    stem = re.split(r"[-:/]", want)[0].lower()
    good = [i for i in ids if stem in i.lower() and not re.search(r"embed|rerank|vision|vl|image|tts|asr|audio", i, re.I)]
    return (good or ids)[0]


def chat_json(messages: list[dict], **kw) -> dict | list | None:
    """Ask for JSON and parse it (tolerates ```json fences and leading prose)."""
    txt = chat(messages, json_mode=True, **kw)
    return parse_json(txt)


def parse_json(txt: str | None):
    if not txt:
        return None
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip(), flags=re.S)
    for cand in (t, _first_block(t)):
        if not cand:
            continue
        try:
            return json.loads(cand)
        except Exception:  # noqa: BLE001
            continue
    return None


def _first_block(t: str) -> str | None:
    m = re.search(r"(\{.*\}|\[.*\])", t, re.S)
    return m.group(1) if m else None


def vision(prompt: str, image_bytes: bytes, mime: str = "image/jpeg", order: str = "", purpose: str = "vision",
           max_tokens: int = 600, timeout: float = 45) -> str | None:
    """Ask the vision model about one picture. None when no vision model is configured or on error."""
    max_tokens, timeout = max(max_tokens, 2000), max(timeout, 60)
    if not vision_enabled():
        return None
    c = config()
    b64 = base64.b64encode(image_bytes).decode()
    msgs = [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        {"type": "text", "text": prompt}]}]
    t0 = time.time()
    try:
        data = _post("/chat/completions", {"model": c["vision"], "messages": msgs, "max_tokens": max_tokens,
                                           "temperature": 0.2}, timeout)
        txt = (data["choices"][0]["message"].get("content") or "").strip()
        _log(order, purpose, c["vision"], int((time.time() - t0) * 1000), True)
        return txt
    except Exception as e:  # noqa: BLE001
        _log(order, purpose, c["vision"], int((time.time() - t0) * 1000), False, str(e))
        return None


def image(prompt: str, size: str = "1024x1024", order: str = "", purpose: str = "image", timeout: float = 90) -> bytes | None:
    """Generate one picture; returns PNG/JPEG bytes, or None. Caller must add the AI-generated label."""
    if not image_enabled():
        return None
    c = config()
    body = {"model": c["image"], "prompt": prompt}
    if c["provider"] == "siliconflow":
        body.update(image_size=size, batch_size=1)
    elif c["provider"] == "saig":
        body.update(n=1, stream=False, response_format="url")
    else:
        body["size"] = size
    t0 = time.time()
    try:
        data = _post("/images/generations", body, timeout)
        item = (data.get("data") or data.get("images") or [{}])[0]
        if item.get("b64_json"):
            raw = base64.b64decode(item["b64_json"])
        else:
            with urllib.request.urlopen(item["url"], timeout=timeout) as r:
                raw = r.read()
        _log(order, purpose, c["image"], int((time.time() - t0) * 1000), True)
        return raw
    except Exception as e:  # noqa: BLE001
        _log(order, purpose, c["image"], int((time.time() - t0) * 1000), False, str(e))
        return None


def test(timeout: float = 20) -> dict:
    """One real round-trip, used by the settings panel and 赛前自检."""
    if not enabled():
        return {"ok": False, "error": "还没有填写 API Key"}
    t0 = time.time()
    out = chat([{"role": "user", "content": "只回复两个字：在线"}], max_tokens=10, timeout=timeout,
               order="--", purpose="连接测试")
    ms = int((time.time() - t0) * 1000)
    if out is None:
        return {"ok": False, "error": _stats["last_error"] or "调用失败", "ms": ms}
    return {"ok": True, "reply": out, "ms": ms, "model": status()["model"]}


def recent_calls(n: int = 30) -> list[dict]:
    try:
        lines = LOG_FILE.read_text("utf-8").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for ln in reversed(lines):
        try:
            out.append(json.loads(ln))
        except Exception:  # noqa: BLE001
            pass
    return out


# ---------------------------------------------------------------- web panel
BADGE_JS = (Path(__file__).resolve().parent / "ai_badge.js")


def install(app, order: str = "") -> None:
    """Add /api/ai/* routes and a small 'AI' pill to every HTML page of a FastAPI app."""
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse, Response

    if getattr(app.state, "ai_installed", False):
        return
    app.state.ai_installed = True

    @app.get("/api/ai/status")
    def _ai_status():
        return {**status(), "label": label(), "order": order,
                "providers": {k: {"name": v["name"], "model": v["model"], "signup": v["signup"]} for k, v in PROVIDERS.items()}}

    @app.get("/api/ai/calls")
    def _ai_calls(n: int = 30):
        return recent_calls(min(n, 200))

    def _local(request: Request):
        host = request.client.host if request.client else ""
        if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(403, "只能在运行程序的这台电脑上修改大模型配置")

    @app.post("/api/ai/test")
    def _ai_test(request: Request):
        _local(request)
        return test()

    @app.post("/api/ai/config")
    def _ai_config(body: dict, request: Request):
        _local(request)
        try:
            save_config(str(body.get("provider", "")), str(body.get("key", "")), str(body.get("model", "")),
                        str(body.get("base", "")), str(body.get("vision", "")), str(body.get("image", "")))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {**test(), "status": status()}

    @app.get("/api/ai/badge.js")
    def _ai_badge_js():
        return Response(BADGE_JS.read_text("utf-8"), media_type="application/javascript; charset=utf-8",
                        headers={"Cache-Control": "no-cache"})

    tag = b'<script src="/api/ai/badge.js" defer></script>'

    @app.middleware("http")
    async def _ai_inject(request: Request, call_next):
        resp = await call_next(request)
        ctype = resp.headers.get("content-type", "")
        if resp.status_code != 200 or "text/html" not in ctype or request.url.path.startswith("/api/") \
                or "nobadge" in request.url.query:
            return resp
        body = b"".join([chunk async for chunk in resp.body_iterator])
        i = body.rfind(b"</body>")
        if i >= 0 and tag not in body:
            body = body[:i] + tag + body[i:]
        headers = {k: v for k, v in resp.headers.items() if k.lower() not in ("content-length", "etag")}
        return Response(body, status_code=resp.status_code, headers=headers, media_type=ctype)

    _ = JSONResponse  # keep import for type checkers


# ---------------------------------------------------------------- grounded Q&A (#23 #30 #32 …)
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def numbers_supported(text: str, evidence: str) -> bool:
    """Every number (year, price, count) in the model's answer must appear in the evidence text."""
    ev = set(_NUM_RE.findall(evidence))
    return all(n in ev or len(n) == 1 for n in _NUM_RE.findall(text))


def grounded_answer(question: str, cards: list[dict], role: str, lang: str = "zh", order: str = "",
                    history: list[dict] | None = None, max_chars: int = 220, extra_rules: str = "") -> dict | None:
    """Let the model answer only from the given cards [{id, text}].

    Returns {"status": "answer"|"no_record", "text": str, "ids": [card ids]} or None (disabled / failed / failed checks).
    A reply that cites no valid card, or contains a number not found in the cited cards, is rejected.
    """
    if not enabled() or not cards:
        return None
    en = lang == "en"
    kb = "\n".join(f"[{c['id']}] {c['text']}" for c in cards)
    sysmsg = (f"{role}\n"
              f"只能依据下面编号的资料卡回答，不得补充资料卡以外的任何事实、年份、人名、数字。"
              f"资料卡里没有答案时，status 填 no_record，并在 text 里礼貌说明暂无确切资料。"
              f"{extra_rules}\n"
              f"用{'英文' if en else '中文'}回答，{max_chars}字以内，口语化。"
              "只输出 JSON：{\"status\": \"answer 或 no_record\", \"text\": \"回答\", \"ids\": [\"用到的资料卡编号\"]}\n\n资料卡：\n" + kb)
    msgs = [{"role": "system", "content": sysmsg}]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and isinstance(h.get("content"), str):
            msgs.append({"role": h["role"], "content": h["content"][:400]})
    msgs.append({"role": "user", "content": question[:400]})
    data = chat_json(msgs, temperature=0.3, max_tokens=700, order=order, purpose="资料问答")
    if not isinstance(data, dict) or not isinstance(data.get("text"), str) or not data["text"].strip():
        return None
    valid = {str(c["id"]): c for c in cards}
    ids = [str(i).strip("[] ") for i in (data.get("ids") or []) if str(i).strip("[] ") in valid]
    st = "no_record" if str(data.get("status", "")).startswith("no") else "answer"
    text = data["text"].strip()
    if st == "answer":
        if not ids:
            return None
        if not numbers_supported(text, " ".join(valid[i]["text"] for i in ids)):
            return None
    return {"status": st, "text": text, "ids": list(dict.fromkeys(ids)), "model": status()["model"]}


def image_labeled(prompt: str, order: str = "", purpose: str = "画图", size: str = "1024x1024",
                  max_side: int = 1024) -> bytes | None:
    """生成图片并按《人工智能生成合成内容标识办法》加标识：右下角显式「AI生成」+ PNG 元数据隐式标识。返回 PNG。"""
    raw = image(prompt, size=size, order=order, purpose=purpose)
    if not raw:
        return None
    try:
        import io

        from PIL import Image, ImageDraw, ImageFont
        from PIL.PngImagePlugin import PngInfo
    except Exception:  # noqa: BLE001
        return raw
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    im.thumbnail((max_side, max_side))
    d = ImageDraw.Draw(im, "RGBA")
    fs = max(16, im.width // 28)
    font = None
    for f in ("msyh.ttc", "simhei.ttf", "NotoSansCJK-Regular.ttc", "wqy-microhei.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        try:
            font = ImageFont.truetype(f, fs)
            break
        except Exception:  # noqa: BLE001
            continue
    font = font or ImageFont.load_default()
    label = "AI生成"
    tw = d.textlength(label, font=font)
    pad = fs // 3
    x, y = im.width - tw - 3 * pad, im.height - fs - 3 * pad
    d.rounded_rectangle([x - pad, y - pad, x + tw + pad, y + fs + pad], radius=pad, fill=(0, 0, 0, 150))
    d.text((x, y - fs // 10), label, fill=(255, 255, 255, 255), font=font)
    meta = PngInfo()
    c = config()
    meta.add_text("AIGC", json.dumps({"Label": "1", "ContentProducer": "SAIG-orders", "Model": c["image"],
                                      "Provider": c["provider_name"], "ProduceID": f"{order}-{int(time.time())}"},
                                     ensure_ascii=False))
    out = io.BytesIO()
    im.save(out, "PNG", pnginfo=meta)
    return out.getvalue()
