/** 按住说话：用浏览器自带的语音识别（Chrome、Edge、Safari 支持）。识别结果只填进输入框，由主人看过再发。 */

type Recognition = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  start: () => void;
  stop: () => void;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
};

type Ctor = new () => Recognition;

const ctor: Ctor | undefined =
  typeof window === "undefined"
    ? undefined
    : ((window as unknown as { SpeechRecognition?: Ctor; webkitSpeechRecognition?: Ctor }).SpeechRecognition ??
      (window as unknown as { webkitSpeechRecognition?: Ctor }).webkitSpeechRecognition);

export const canListen = !!ctor;

/** 开始听。每有新结果调 onText（含还没说完的）；结束或出错调 onEnd。返回“停止”的函数。 */
export function listen(onText: (text: string) => void, onEnd: (error?: string) => void): () => void {
  if (!ctor) {
    onEnd("这个浏览器不支持语音输入");
    return () => undefined;
  }
  const recognition = new ctor();
  recognition.lang = "zh-CN";
  recognition.interimResults = true;
  recognition.continuous = false;
  let failed: string | undefined;
  recognition.onresult = (event) => {
    let text = "";
    for (let i = 0; i < event.results.length; i++) text += event.results[i]![0]!.transcript;
    onText(text);
  };
  recognition.onerror = (event) => {
    failed = event.error === "not-allowed" ? "没有麦克风权限" : event.error === "no-speech" ? "没听到声音" : "语音识别出错了";
  };
  recognition.onend = () => onEnd(failed);
  recognition.start();
  return () => recognition.stop();
}
