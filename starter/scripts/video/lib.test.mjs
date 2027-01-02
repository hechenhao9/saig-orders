import { describe, expect, it } from "vitest";
import { fill, holdMs, missingNumbers, toSrt } from "./lib.mjs";

describe("旁白", () => {
  it("fills placeholders from values read off the page", () => {
    expect(fill("共 {count} 张工单，最新一张是“{title}”", { count: " 3 ", title: "电梯困人" })).toBe(
      "共 3 张工单，最新一张是“电梯困人”",
    );
  });

  it("refuses a placeholder nobody read", () => {
    expect(() => fill("准确率 {acc}", {})).toThrow(/acc/);
  });
});

describe("数字核对", () => {
  const page = "3 号楼电梯困人 紧急 mock-fast · 0.8 秒 共 12 条";

  it("passes when every number in the narration is on the page", () => {
    expect(missingNumbers("大模型用了 0.8 秒，整理出 3 号楼的工单，库里共 12 条。", page)).toEqual([]);
  });

  it("catches a number the page does not show, even a near miss", () => {
    expect(missingNumbers("准确率 95%，用时 0.9 秒", page)).toEqual(["95", "0.9"]);
    expect(missingNumbers("共 1 条", page)).toEqual(["1"]); // 12 里的 1 不算
  });

  it("lets through numbers the step explicitly allows", () => {
    expect(missingNumbers("第 2 步，共 12 条", page, [2])).toEqual([]);
  });
});

describe("时间", () => {
  it("holds long enough to read the line aloud, never under 2.5 seconds", () => {
    expect(holdMs("好")).toBe(2500);
    expect(holdMs("字".repeat(45))).toBe(10000);
  });

  it("writes SRT cues", () => {
    expect(toSrt([{ start: 0, end: 2500, text: "第一句" }, { start: 61001, end: 3661000, text: "第二句" }])).toBe(
      "1\n00:00:00,000 --> 00:00:02,500\n第一句\n\n2\n00:01:01,001 --> 01:01:01,000\n第二句\n",
    );
  });
});
