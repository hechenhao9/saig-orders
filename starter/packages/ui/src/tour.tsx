import { useRef, useState } from "react";
import { Spinner } from "./shell";
import { describeError } from "./toast";

export type TourStep<T> = {
  /** 这一步在做什么，写成评委能对上评分点的一句话。 */
  title: string;
  /** 真的去做这一步：调真实接口、走真实大模型，不许放录好的结果。拿到上一步的产物，返回给下一步。 */
  run: (previous: T) => Promise<T>;
};

type Phase =
  | { kind: "idle" }
  | { kind: "running"; index: number }
  | { kind: "failed"; index: number; message: string }
  | { kind: "done" };

/**
 * “评委体验”：一键用样例数据把主流程走一遍，每一步都走真实接口。
 * 评委不用想该输入什么，一分钟内看到每个评分点。
 * 出错就停在那一步，原因留在卡片上（不是一闪而过的提示），可以从这一步重试。
 * 放在页面最上面、各栏之外：手机上切到详情页时它也一直看得见。
 */
export function JudgeTour<T>({ steps, initial }: { steps: TourStep<T>[]; initial: T }) {
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const carried = useRef(initial); // 上一步的产物；失败后重试要接着用

  const runFrom = async (from: number) => {
    if (from === 0) carried.current = initial;
    for (let index = from; index < steps.length; index++) {
      setPhase({ kind: "running", index });
      try {
        carried.current = await steps[index]!.run(carried.current);
      } catch (err) {
        setPhase({ kind: "failed", index, message: describeError(err) });
        return;
      }
    }
    setPhase({ kind: "done" });
  };

  const running = phase.kind === "running";
  const stateOf = (index: number) => {
    if (phase.kind === "done") return "done";
    if (phase.kind === "idle") return "todo";
    if (index < phase.index) return "done";
    if (index > phase.index) return "todo";
    return phase.kind === "failed" ? "failed" : "now";
  };

  return (
    <section className="card tour" aria-label="评委体验">
      <div className="row tour-head">
        <div>
          <h2>评委体验</h2>
          <p className="muted tour-hint">一键用样例走完主流程，每一步都是真实调用。</p>
        </div>
        <button className="btn btn-primary" onClick={() => void runFrom(0)} disabled={running}>
          {running ? (
            <>
              <Spinner /> 第 {phase.index + 1}/{steps.length} 步
            </>
          ) : phase.kind === "idle" ? (
            "开始"
          ) : (
            "从头再走一遍"
          )}
        </button>
      </div>
      {phase.kind !== "idle" && (
        <ol className="tour-steps" aria-live="polite">
          {steps.map((step, index) => {
            const state = stateOf(index);
            return (
              <li key={index} className={`tour-${state}`} aria-current={state === "now" ? "step" : undefined}>
                <span className="tour-mark" aria-hidden>
                  {{ done: "✓", now: "…", failed: "✕", todo: "" }[state]}
                </span>
                <span>
                  {step.title}
                  {state === "failed" && phase.kind === "failed" && (
                    <span className="tour-error" role="alert">
                      这一步没走通：{phase.message}
                      <button className="btn" onClick={() => void runFrom(index)}>
                        从这一步重试
                      </button>
                    </span>
                  )}
                </span>
              </li>
            );
          })}
        </ol>
      )}
      {phase.kind === "done" && <p className="tour-finish">走完了，上面每一步的结果都已经留在页面里，可以逐个点开核对。</p>}
    </section>
  );
}
