import { describe, expect, it } from "vitest";
import sample from "./fixtures/receipt.json";
import { canonical, digest, keyId } from "./keys";
import type { Ask, Card, Jwks, Receipt } from "./types";
import { cardFingerprint, checkBeforeSigning, termsFromOffer, termsSealed, verifyReceipt } from "./verify";

// fixtures/receipt.json 是后端真跑一单签出来的（tools/gen_receipt_fixture.py）。
// 这里用页面的代码去验它：两种语言对规范 JSON、指纹、签名的理解必须逐字节一致。
const receipt = sample.receipt as unknown as Receipt;
const jwks = sample.jwks as unknown as Jwks;
const copy = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T;
const failed = async (changed: Receipt, keys: Jwks = jwks) => (await verifyReceipt(changed, keys)).filter((c) => !c.ok).map((c) => c.label);

describe("规范 JSON", () => {
  it("每一层的键都排序，没有空格，中文和引号原样", () => {
    expect(canonical({ b: 1, a: { d: [2, { z: 1, y: "“饭”" }], c: null } })).toBe('{"a":{"c":null,"d":[2,{"y":"“饭”","z":1}]},"b":1}');
  });

  it("指纹是 64 位十六进制", async () => {
    expect(await digest({ a: 1 })).toMatch(/^[0-9a-f]{64}$/);
  });
});

describe("后端签出来的回执，页面验得过", () => {
  it("每一项都通过，四次点头都在", async () => {
    const checks = await verifyReceipt(receipt, jwks);
    expect(checks.filter((c) => !c.ok)).toEqual([]);
    expect(checks.length).toBeGreaterThanOrEqual(20);
    expect(receipt.mandates.map((m) => m.in)).toEqual(["errand.offer", "errand.accept", "errand.confirm", "errand.receipt"]);
  });

  it("主人钥匙的编号和后端算的一样（RFC 7638）", async () => {
    const mine = receipt.mandates.find((m) => m.custody === "device")!;
    const enrolled = receipt.keyEvents![mine.owner]!.find((event) => event.what === "enrolled")!;
    expect(await keyId(mine.jwk!)).toBe(enrolled.keyId);
  });

  it("接单那一步的约定，手机自己拼出来算的指纹和后端签进授权书的一样", async () => {
    const accept = receipt.mandates.find((m) => m.in === "errand.accept")!;
    const signed = JSON.parse(accept.signingInput!) as { subject: string };
    const terms = receipt.terms as { fee: number };
    const mine = await termsFromOffer(receipt.errandId, receipt.from, receipt.to, receipt.card, terms.fee);
    expect(mine.hash).toBe(signed.subject);
    const other = await termsFromOffer(receipt.errandId, receipt.from, receipt.to, { ...receipt.card, item: "两份黄焖鸡" }, terms.fee);
    expect(other.hash).not.toBe(signed.subject);
  });

  it("约定和任务卡的指纹和后端算的一样", async () => {
    expect(await termsSealed(receipt.terms)).toBe(true);
    const signed = JSON.parse(receipt.mandates[0]!.signingInput!) as { subject: string };
    expect(await cardFingerprint(receipt.errandId, receipt.from, receipt.card)).toBe(signed.subject);
  });
});

describe("动过手脚的回执，页面验不过", () => {
  it("改了实付金额", async () => {
    const changed = copy(receipt);
    changed.paid += 1;
    expect(await failed(changed)).toContain("回执由平台签名，内容没被改过");
  });

  it("改了约定里的跑腿费", async () => {
    const changed = copy(receipt);
    changed.terms.fee = 1;
    const labels = await failed(changed);
    expect(labels).toContain("约定的指纹和内容一致");
  });

  it("拿别的钥匙冒充平台", async () => {
    const other = copy(jwks);
    const x = other.keys[0]!.x!;
    other.keys[0]!.x = other.keys[0]!.y!;
    other.keys[0]!.y = x;
    expect(await failed(receipt, other)).toContain("回执由平台签名，内容没被改过");
  });

  it("把主人的授权书换成自带公钥的另一把（自证）", async () => {
    const changed = copy(receipt);
    const platform = changed.mandates.find((m) => m.custody === "simulated")!;
    const mine = changed.mandates.find((m) => m.custody === "device")!;
    mine.jwk = jwks.keys.find((k) => k.kid === platform.kid)!; // 一把真实存在、但不是这位主人登记的钥匙
    const labels = await failed(changed);
    expect(labels.some((label) => label.includes("登记在这位主人名下"))).toBe(true);
  });

  it("把一份授权书挪到另一步", async () => {
    const changed = copy(receipt);
    changed.mandates[3] = { ...changed.mandates[2]!, in: "errand.receipt" };
    const labels = await failed(changed);
    expect(labels.some((label) => label.includes("签的就是这一单、这一步"))).toBe(true);
  });
});

describe("签名之前，手机先核对要签的原文", () => {
  const card: Card = { item: "黄焖鸡米饭", pickup: "二食堂", dropoff: "东3舍", deadline: "12:30", fee: 3, goods: 15, note: "" };
  const ask = { id: 1, student_id: "s05", errand_id: "e1", kind: "confirm_card", scope: ["spend", "meet"], payload: { card } } as unknown as Ask;
  const text = async (patch: Record<string, unknown> = {}) =>
    canonical({
      typ: "tuntun.errand.mandate",
      v: 2,
      owner: "s05",
      errandId: "e1",
      kind: "offer",
      scope: ["meet", "spend"],
      amount: 18,
      subject: await cardFingerprint("e1", "s05", card),
      at: new Date().toISOString().slice(0, 19) + "Z",
      ...patch,
    });
  const shown = { amount: 18, card, requester: "s05" };

  it("原文就是屏幕上这件事：可以签", async () => {
    expect(await checkBeforeSigning(ask, await text(), shown)).toEqual([]);
  });

  it.each([
    [{ amount: 48 }, "原文写的是 48 分，屏幕上是 18 分"],
    [{ errandId: "e2" }, "不是这一单"],
    [{ owner: "s06" }, "签名的人不是我"],
    [{ kind: "receipt" }, "不是这一步"],
    [{ scope: ["spend"] }, "同意的范围（花钱、见面）对不上"],
    [{ at: "2020-01-01T00:00:00Z" }, "原文上的时间不是现在"],
    [{ subject: "0".repeat(64) }, "原文里的任务卡和屏幕上的不一样"],
  ])("服务器想让我签别的：%j", async (patch, problem) => {
    expect(await checkBeforeSigning(ask, await text(patch), shown)).toContain(problem);
  });

  it("屏幕上的任务卡被改过一个字，指纹就对不上", async () => {
    const problems = await checkBeforeSigning(ask, await text(), { ...shown, card: { ...card, dropoff: "东2舍" } });
    expect(problems).toEqual(["原文里的任务卡和屏幕上的不一样"]);
  });
});
