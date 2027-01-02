import { ApiError } from "@saig/ui";

/**
 * 这台设备认领了哪位同学。认领时服务器发一个凭据，只发这一次，存在这台设备上；
 * 之后替这位同学做的每件事都带着它。别的设备没有这个凭据，就替他做不了任何事。
 */

const KEY = (studentId: string) => `tuntun-session:${studentId}`;

export function sessionOf(studentId: string): string | null {
  try {
    return window.localStorage.getItem(KEY(studentId));
  } catch {
    return null; // 隐私模式下存不了：这次打开期间要重新认领
  }
}

function remember(studentId: string, secret: string | null): void {
  try {
    if (secret === null) window.localStorage.removeItem(KEY(studentId));
    else window.localStorage.setItem(KEY(studentId), secret);
  } catch {
    // 存不了就算了，见上
  }
  window.dispatchEvent(new CustomEvent("tuntun-session", { detail: studentId }));
}

/** 这台设备上认领着的所有同学。 */
export function claimedHere(): string[] {
  try {
    return Object.keys(window.localStorage)
      .filter((key) => key.startsWith("tuntun-session:"))
      .map((key) => key.slice("tuntun-session:".length));
  } catch {
    return [];
  }
}

async function toError(resp: Response): Promise<ApiError> {
  try {
    const body = (await resp.json()) as { code?: string; message?: string; detail?: string };
    return new ApiError(resp.status, body.code ?? `http_${resp.status}`, body.message ?? body.detail ?? resp.statusText);
  } catch {
    return new ApiError(resp.status, `http_${resp.status}`, resp.statusText || "服务器出错了");
  }
}

async function send<T>(method: string, path: string, body: unknown, secret: string | null): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (secret) headers.Authorization = `Bearer ${secret}`;
  let resp: Response;
  try {
    resp = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "offline", "连不上服务器，请检查网络后重试");
  }
  if (!resp.ok) throw await toError(resp);
  return (await resp.json()) as T;
}

/** 不用认领就能看的公开内容：地图、名片、看板、平台公钥。 */
export const open = {
  get: <T>(path: string) => send<T>("GET", path, undefined, null),
};

export type Phone = {
  studentId: string;
  get: <T>(path: string) => Promise<T>;
  post: <T>(path: string, body?: unknown) => Promise<T>;
  put: <T>(path: string, body: unknown) => Promise<T>;
};

/** 以某位同学的身份调接口。凭据失效（被别的设备接手、或者交还了）时忘掉它，页面会回到认领那一步。 */
export function phoneOf(studentId: string): Phone {
  const call = async <T>(method: string, path: string, body?: unknown): Promise<T> => {
    try {
      return await send<T>(method, path, body, sessionOf(studentId));
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) remember(studentId, null);
      throw err;
    }
  };
  return {
    studentId,
    get: (path) => call("GET", path),
    post: (path, body) => call("POST", path, body ?? {}),
    put: (path, body) => call("PUT", path, body),
  };
}

/** 在这台设备上认领一位同学。已经有别的设备在当他时会失败（409）。 */
export async function claim(studentId: string): Promise<void> {
  const reply = await send<{ session: string }>("POST", `api/students/${studentId}/claim`, {}, null);
  remember(studentId, reply.session);
}

/** 交还：之后由模拟主人回答，这台设备上的凭据作废。 */
export async function release(studentId: string): Promise<void> {
  await phoneOf(studentId).post("api/me/release");
  remember(studentId, null);
}
