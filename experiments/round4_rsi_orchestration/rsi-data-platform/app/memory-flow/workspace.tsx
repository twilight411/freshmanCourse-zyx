"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  compileMemoryGraph,
  defaultMemoryEdges,
  type DemoResult,
  type MemoryStep,
  getMemoryDemoHealth,
  memoryStages,
  runMemoryDemo,
} from "@/src/flows/flows_my";
import { FlowCanvas, type FlowDraft, defaultDraft, readDraft } from "./flow-canvas";
import styles from "./page.module.css";

const statusText = {
  waiting: "待运行", running: "运行中", done: "已完成", failed: "失败", skipped: "已跳过",
};

const descriptions = ["模型计划", "SQLite 快照", "人工规则", "模型与校验", "验证结果", "最终 SQL"];

export default function MemoryWorkspace({ editable = false }: { editable?: boolean }) {
  const [date, setDate] = useState("2012-08-25");
  const [health, setHealth] = useState<{ model: string; bundle_version: string }>();
  const [steps, setSteps] = useState<Partial<Record<MemoryStep["id"], MemoryStep>>>({});
  const [selected, setSelected] = useState<MemoryStep["id"]>("N3");
  const [result, setResult] = useState<DemoResult>();
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);
  const [runId, setRunId] = useState("");
  const busy = useRef(false);
  const [draft, setDraft] = useState<FlowDraft>(defaultDraft);
  useEffect(() => {
    if (!editable) return;
    const frame = requestAnimationFrame(() => setDraft(readDraft()));
    return () => cancelAnimationFrame(frame);
  }, [editable]);
  const edges = editable ? draft.edges : defaultMemoryEdges;
  let graphError = "";
  let useMemory = true;
  try {
    useMemory = compileMemoryGraph(edges).stages.includes("N3");
  } catch (problem) {
    graphError = problem instanceof Error ? problem.message : "流程配置无效。";
  }

  useEffect(() => {
    let active = true;
    getMemoryDemoHealth()
      .then((value) => { if (active) setHealth(value); })
      .catch(() => { if (active) setError("本地 RSI 边车未响应，检查服务后可重试。"); });
    return () => { active = false; };
  }, []);

  async function start() {
    if (busy.current || !date || graphError) return;
    busy.current = true;
    setRunning(true);
    setError("");
    setSteps({});
    setResult(undefined);
    setRunId("");
    try {
      setHealth(await getMemoryDemoHealth());
      const output = await runMemoryDemo(date, (step) => {
        setSteps((previous) => ({ ...previous, [step.id]: step }));
        if (step.status === "failed") setSelected(step.id);
      }, (_, id) => setRunId(id), edges);
      setResult(output);
      if (output.status === "verified") setSelected(useMemory ? "N3" : "N6");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "工作流连接失败。");
    } finally {
      busy.current = false;
      setRunning(false);
    }
  }

  const detail = steps[selected];
  const n3 = steps.N3?.details;
  const hits = (n3?.active_rules ?? []) as { rule_id: string; guidance: string; evidence_ids: string[] }[];
  const [count, total] = result?.result?.rows[0] ?? [];
  const elapsed = Object.values(steps).reduce((sum, step) => sum + (step?.duration_ms ?? 0), 0);
  const sql = result?.deliverable_sql;

  return (
    <main className={styles.page}>
      <div className={styles.shell}>
        <header className={styles.top}>
          <div className={styles.brand}><span className={styles.brandMark}>↳</span> RSI <span> / </span> 工作流实验台</div>
          <Link className={styles.textLink} href={editable ? "/memory-flow" : "/memory-flow/editor"}>{editable ? "执行轨迹页 ↗" : "编辑 Memory 流程 ↗"}</Link>
        </header>

        <section className={styles.hero}>
          <div>
            <p className={styles.context}>BIRD SQLite · 单题验证</p>
            <h1>{editable ? "Memory 流程编辑器" : "人工 Memory 工作流"}</h1>
            <p className={styles.subtitle}>{editable ? "拖动节点调整布局，修改连线后，直接运行画布上的流程。" : "追踪模型如何把计量口径落实到 SQL，并用本地交易数据核验。"}</p>
          </div>
          <div className={styles.connection}>
            <span className={health ? styles.liveDot : styles.idleDot} />
            <span>{health?.model ?? "等待本地连接"}</span>
          </div>
        </section>

        <form className={styles.query} onSubmit={(event) => { event.preventDefault(); void start(); }}>
          <div>
            <div className={styles.fieldCaption}>演示问题</div>
            <p>统计当天交易样本的交易笔数与总实付金额。</p>
            <code>debit_card_specializing</code>
          </div>
          <label className={styles.date}>
            <span className={styles.fieldCaption}>交易日期</span>
            <input type="date" aria-label="交易日期" value={date} onChange={(event) => setDate(event.target.value)} disabled={running} required />
          </label>
          <button className={styles.run} type="submit" disabled={running || !date || !!graphError}>{running ? "运行中…" : "运行工作流"} {!running && <span aria-hidden>→</span>}</button>
        </form>
        {error && <div className={styles.error} role="alert">{error}</div>}

        <section className={styles.panel}>
          <div className={styles.panelHeader}>
            <h2>执行路径</h2>
            <span role="status">{running ? "正在运行" : result?.status === "verified" ? `验证通过 · ${(elapsed / 1000).toFixed(1)} 秒` : result ? "运行未通过" : "点击节点查看详情"}</span>
          </div>
          {editable ? <FlowCanvas draft={draft} setDraft={setDraft} selected={selected} onSelect={setSelected} steps={steps}
            running={running} graphError={graphError} useMemory={useMemory} /> : <div className={styles.track}>
            {memoryStages.map((stage, index) => {
              const status = steps[stage.id]?.status ?? "waiting";
              return (
                <button type="button" key={stage.id} className={`${styles.node} ${selected === stage.id ? styles.selected : ""}`}
                  data-status={status} aria-pressed={selected === stage.id} onClick={() => setSelected(stage.id)}>
                  <span className={styles.nodeTop}><span className={styles.nodeIcon} aria-hidden>{stage.icon}</span><code>{stage.id}</code></span>
                  <span className={styles.nodeTitle}>{stage.label}</span>
                  <span className={styles.nodeMeta}>{descriptions[index]}<small>{statusText[status]}</small></span>
                </button>
              );
            })}
          </div>}
        </section>

        <div className={styles.lower}>
          <section className={styles.panel}>
            <div className={styles.panelHeader}><h2>{selected} · {memoryStages.find((stage) => stage.id === selected)?.label}</h2>
              {detail?.duration_ms !== undefined && <span>{detail.duration_ms.toLocaleString()} ms</span>}
            </div>
            <div className={styles.content}>
              {selected === "N3" && hits.length ? hits.map((rule) => (
                <div className={styles.rule} key={rule.rule_id}>
                  <span className={styles.hit}>已触发</span>
                  <code>{rule.rule_id}</code>
                  <p>{rule.guidance}</p>
                  <span className={styles.footnote}>证据 · {rule.evidence_ids.join("、")}</span>
                </div>
              )) : detail && Object.keys(detail.details).length ? (
                <pre className={styles.trace}>{JSON.stringify(detail.details, null, 2)}</pre>
              ) : <p className={styles.empty}>{detail?.status === "running" ? "当前节点正在处理。" : "运行后，这里会显示该节点的输入判定、证据或输出。"}</p>}
            </div>
          </section>
          <section className={styles.panel}>
            <div className={styles.panelHeader}><h2>结果与 SQL</h2>{result?.result?.verified && <span className={styles.verified}>✓ 独立核对通过</span>}</div>
            <div className={styles.content}>
              {count !== undefined && total !== undefined && (
                <div className={styles.metrics}>
                  <div><span>交易笔数</span><strong>{count.toLocaleString()}</strong></div>
                  <div><span>总实付金额</span><strong>{total.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></div>
                </div>
              )}
              {sql ? <pre className={styles.sql}>{sql}</pre> : <p className={styles.empty}>{result ? "本次没有可交付的 SQL，请查看失败节点。" : "生成的 SQL 和本地核验结果将在这里显示。"}</p>}
            </div>
          </section>
        </div>

        <footer className={styles.footer}><span>{health?.bundle_version ?? "RSI Memory"} · 执行反馈修复关闭</span>{runId && <code>RUN {runId.slice(0, 8)}</code>}</footer>
      </div>
    </main>
  );
}
