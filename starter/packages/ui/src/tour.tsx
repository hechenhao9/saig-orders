import { useState } from "react";
import { Spinner } from "./shell";
import { useToast } from "./toast";

export type TourStep<T> = {
  /** 这一步在做什么，写成评委能对上评分点的一句话。 */
  title: string;
  /** 真的去做这一步：调真实接口、走真实大模型，不许放录好的结果。拿到上一步的产物，返回给下一步。 */
  run: (previous: T) => Promise<T>;
};

/**
 * “评委体验”：一键用样例数据把主流程走一遍，每一步都走真实接口。
 * 评委不用想该输入什么，一分钟内看到每个评分点；出错就停在那一步并如实显示。
 */
export function JudgeTour<T>({ steps, initial }: { steps: TourStep<T>[]; initial: T }) {
  const toast = useToast();
  const [current, setCurrent] = useState<number | null>(null);
  const [finished, setFinished] = useState(false);
  const running = current !== null;

  const start = async () => {
    setFinished(false);
    let carried = initial;
    for (const [index, step] of steps.entries()) {
      setCurrent(index);
      try {
        carried = await step.run(carried);
      } catch (err) {
        toast.error(err);
        setCurrent(null);
        return;
      }
    }
    setCurrent(null);
    setFinished(true);
  };

  return (
    <section className="card tour" aria-label="评委体验">
      <div className="row tour-head">
        <div>
          <h2>评委体验</h2>
          <p className="muted">一键用样例走完主流程，每一步都是真实调用。</p>
        </div>
        <button className="btn btn-primary" onClick={start} disabled={running}>
          {running ? <Spinner label="演示中" /> : finished ? "再走一遍" : "开始"}
        </button>
      </div>
      {(running || finished) && (
        <ol className="tour-steps">
          {steps.map((step, index) => {
            const state = finished || (current !== null && index < current) ? "done" : index === current ? "now" : "todo";
            return (
              <li key={step.title} className={`tour-${state}`} aria-current={state === "now" ? "step" : undefined}>
                {step.title}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
