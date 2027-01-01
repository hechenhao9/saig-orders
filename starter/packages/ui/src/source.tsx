import type { Provenance } from "./api";

/**
 * 来源标注：贴在每一条 AI 产出旁边，如实写明是哪个模型生成的、用了多久；
 * 规则或模板生成的写“规则”；发生过降级的把原因写出来。
 */
export function SourceTag({ provenance }: { provenance: Provenance }) {
  const byModel = provenance.source === "model";
  const label = byModel ? provenance.model : "规则";
  const seconds = byModel && provenance.ms > 0 ? ` · ${(provenance.ms / 1000).toFixed(1)} 秒` : "";
  return (
    <span className="source">
      <span className={`badge ${byModel ? "badge-ai" : ""}`} title={byModel ? "由大模型生成" : "由规则生成，未经大模型"}>
        {byModel ? "AI 生成" : "非 AI"} · {label}
        {seconds}
      </span>
      {provenance.fallback_reason && <span className="muted">{provenance.fallback_reason}</span>}
    </span>
  );
}
