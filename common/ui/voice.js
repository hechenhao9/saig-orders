/* SAIG 共用界面层：朗读声音。
   页面里原来用浏览器的 speechSynthesis 朗读（系统自带的机械音）。这里不改各页面代码，只接管 speechSynthesis.speak：
     1. 中文：请求后端 /api/tts（本机 Matcha-TTS 神经网络女声，见 common/ui/tts.py），用 <audio> 播放；
     2. 后端没有语音模型、断开或是外文：退回浏览器语音，并优先挑系统里的神经网络声音（Edge 的 “Natural” 系列等）。
   utterance 的 onstart / onend / onerror、rate 和 speechSynthesis.cancel() / speaking 行为保持不变。 */
(function () {
  var synth = window.speechSynthesis;
  if (!synth || synth.__saigVoice) return;
  var nativeSpeak = synth.speak.bind(synth), nativeCancel = synth.cancel.bind(synth);
  var queue = [], current = null, neural = null;          // neural: null 未知 / true 可用 / false 不可用
  var player = new Audio();

  function fire(u, type) {
    var ev; try { ev = new Event(type); } catch (e) { ev = null; }
    // dispatchEvent 会同时触发 addEventListener 和 on<type> 两种写法的回调；只有派发不了时才直接调 on<type>
    try { if (!ev) throw 0; u.dispatchEvent(ev); }
    catch (e) { if (typeof u["on" + type] === "function") { try { u["on" + type]({ type: type }); } catch (e2) { /* 页面回调出错不影响播放 */ } } }
  }
  function isChinese(u) {
    var lang = (u.lang || document.documentElement.lang || "zh").toLowerCase();
    return lang.indexOf("zh") === 0 && /[\u4e00-\u9fff]/.test(u.text || "");
  }
  // 浏览器语音兜底：按自然度给系统声音打分
  function bestNativeVoice(lang) {
    var p = (lang || "zh-CN").slice(0, 2).toLowerCase(), best = null, bestScore = -1;
    synth.getVoices().forEach(function (v) {
      if (v.lang.replace("_", "-").toLowerCase().indexOf(p) !== 0) return;
      var n = v.name, s = 0;
      if (/natural|neural|online/i.test(n)) s += 10;
      if (/xiaoxiao|xiaoyi|yunxi|yunjian|aria|jenny|guy|sonia/i.test(n)) s += 5;
      if (/google|siri|premium|enhanced/i.test(n)) s += 3;
      if (/zh-cn|en-us/i.test(v.lang.replace("_", "-"))) s += 1;
      if (s > bestScore) { best = v; bestScore = s; }
    });
    return best;
  }
  function speakNative(u) {
    if (!u.voice) { var v = bestNativeVoice(u.lang); if (v) u.voice = v; }
    nativeSpeak(u);
  }
  function next() {
    current = null;
    var u = queue.shift();
    if (!u) return;
    if (neural === false || !isChinese(u)) { speakNative(u); return next(); }
    current = u;
    var speed = Math.min(1.6, Math.max(0.6, u.rate || 1));
    fetch("/api/tts?speed=" + speed.toFixed(2) + "&text=" + encodeURIComponent(u.text))
      .then(function (r) { if (!r.ok) throw new Error(r.status); neural = true; return r.blob(); })
      .then(function (blob) {
        if (current !== u) return;                          // 等待期间被 cancel 了
        player.src = URL.createObjectURL(blob);
        player.volume = u.volume === undefined ? 1 : u.volume;
        player.onplay = function () { fire(u, "start"); };
        player.onended = function () { URL.revokeObjectURL(player.src); fire(u, "end"); next(); };
        player.onerror = function () { fire(u, "error"); next(); };
        return player.play();
      })
      .catch(function (e) {
        if (current !== u) return;
        if (e && e.name === "NotAllowedError") { fire(u, "error"); return next(); }   // 浏览器禁止自动播放：交还页面处理
        neural = false;                                                              // 后端没有语音：以后都用浏览器语音
        current = null; speakNative(u); next();
      });
  }

  synth.speak = function (u) { queue.push(u); if (!current) next(); };
  synth.cancel = function () {
    queue.length = 0;
    if (current) { var u = current; current = null; player.pause(); player.removeAttribute("src"); fire(u, "end"); }
    nativeCancel();
  };
  try {
    var proto = Object.getPrototypeOf(synth), desc = Object.getOwnPropertyDescriptor(proto, "speaking");
    Object.defineProperty(synth, "speaking", { configurable: true, get: function () { return !!current || queue.length > 0 || (desc ? desc.get.call(synth) : false); } });
  } catch (e) { /* 只读属性改不了就保持原样 */ }
  synth.__saigVoice = true;
  if (synth.getVoices().length === 0 && "onvoiceschanged" in synth) synth.onvoiceschanged = function () {};  // 触发声音列表加载
})();
