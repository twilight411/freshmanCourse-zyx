"use client";

import Link from "next/link";
import { useEffect, useState, type ChangeEvent } from "react";
import flowGraph from "@/src/flows/query_memory_lab_graph.json";
import styles from "./page.module.css";

type StageStatus = "done" | "failed" | "skipped" | "running" | "missing";

type N3Decision = {
  entry_id: string;
  decision: "applicable" | "pending" | "skipped";
  reason_code: string;
  bm25_score: number;
  matched_evidence: string[];
  ast_guard_id?: string | null;
};

type AstRuleEvidence = {
  entry_id: string;
  guard_id: string | null;
  verdict: string;
  structural_conformant?: boolean | null;
  target_spec_match?: boolean | null;
  ast_conformant: boolean | null;
  control_ast_conformant: boolean | null;
  target_decision_changed: boolean | null;
  findings: { code: string; detail: string }[];
  details?: Record<string, unknown>;
};

type ArmPayload = {
  stages: Record<string, StageStatus>;
  n3: {
    status_code?: string;
    reason_codes?: string[];
    release_id?: string;
    active_rules?: { rule_id: string }[];
    activated_recovery_rules?: { id: string; guidance?: string }[];
    authoritative_facts?: {
      fact_id: string;
      table?: string;
      column?: string;
      stored_value?: string;
      counts_as_memory_gain?: boolean;
    }[];
    advisory_guidance?: {
      entry_id: string;
      version: string;
      failure_mode: string;
      guidance_text: string;
      bm25_score: number;
      ast_guard_id?: string | null;
    }[];
    recalled_candidates?: {
      entry_id: string;
      status: string;
      bm25_score: number;
    }[];
    decisions?: N3Decision[];
  };
  sql: string | null;
  outputs: string[];
  n4_status?: string;
  n4_error?: string | null;
  n4_attempts: number;
  n4_findings: { code: string; severity: string; detail: unknown }[];
  legacy_scoped_ast_gate_applied?: boolean;
  execution: {
    n5_status?: string;
    n5_error?: string | null;
    error?: string | null;
    seconds: number;
    distinct_tuple_count: number | null;
    sample_rows: unknown[][] | null;
  };
  scoring: {
    ex: number;
    gold_error?: string | null;
    gold_seconds: number;
    gold_distinct_tuple_count: number | null;
  };
  ast_evidence?: {
    per_rule: AstRuleEvidence[];
    output_projection_diff: {
      bm25_projected: string[];
      control_projected: string[];
      added_in_bm25: string[];
      removed_in_bm25: string[];
      changed: boolean;
    };
  };
};

type CaseReport = {
  case_id: string;
  db_id: string;
  db_version?: string;
  difficulty?: string;
  question: string;
  evidence_text: string;
  gold_reference?: {
    sql: string;
    sample_rows: unknown[][] | null;
    distinct_tuple_count: number | null;
    error?: string | null;
    review_status?: string | null;
  };
  upstream: {
    n1_status: string;
    n1_error?: string | null;
    n1_issues?: Record<string, number> | null;
    n2_status: string;
    n2_pending: { kind: string; target: string }[];
    n2_notices: unknown[];
  };
  arms: {
    legacy_n3: ArmPayload;
    bm25_n3: ArmPayload;
  };
  attribution_notes: Record<string, unknown>[];
  historical_direct_reference: {
    source: string;
    sql: string;
    ex: number;
    execution_error?: string | null;
    seconds: number;
    distinct_tuple_count: number | null;
  } | null;
};

type LabReport = {
  report_version: string;
  generated_at: string;
  dev_replay_disclaimer: string;
  comparison_scope_note: string;
  experiment: {
    model: string;
    bundle_version: string;
    release_id: string;
    db_version?: string;
    comparison_mode?: string;
    metric: string;
    timeout_seconds: number;
    cohort_size: number;
    legacy_scoped_ast_gate_enabled: boolean;
  };
  summary: Record<string, number>;
  transitions_legacy_to_bm25: Record<string, number>;
  cases: Record<string, CaseReport>;
  post_run_review_events: {
    case_id: string;
    event_type: string;
    route_target: string;
    detail: Record<string, unknown>;
  }[];
};

const statusLabel: Record<string, string> = {
  done: "已完成",
  failed: "失败",
  skipped: "已跳过",
  running: "运行中",
  missing: "未记录",
};

const decisionLabel: Record<string, string> = {
  applicable: "适用",
  pending: "待核",
  skipped: "跳过",
};

export default function QueryMemoryLabView() {
  const [report, setReport] = useState<LabReport | null>(null);
  const [loadState, setLoadState] = useState<"loading" | "ready" | "missing" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [selectedCaseId, setSelectedCaseId] = useState<string>("");
  const [selectedStage, setSelectedStage] = useState<string>("N3");

  useEffect(() => {
    let active = true;
    fetch("/query-memory-lab/report.json", { cache: "no-store" })
      .then(async (res) => {
        if (res.status === 404) {
          if (active) setLoadState("missing");
          return;
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = (await res.json()) as LabReport;
        if (!active) return;
        setReport(data);
        const ids = Object.keys(data.cases || {});
        if (ids.length) setSelectedCaseId(ids[0]);
        setLoadState("ready");
      })
      .catch((err) => {
        if (!active) return;
        setLoadError(err instanceof Error ? err.message : "读取离线报告失败");
        setLoadState("error");
      });
    return () => {
      active = false;
    };
  }, []);

  function onFileSelect(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    file
      .text()
      .then((text) => {
        const parsed = JSON.parse(text) as LabReport;
        if (!parsed.cases || !parsed.experiment) {
          throw new Error("所选 JSON 不符合 query-memory-lab 报告格式。");
        }
        setReport(parsed);
        const ids = Object.keys(parsed.cases);
        if (ids.length) setSelectedCaseId(ids[0]);
        setLoadError("");
        setLoadState("ready");
      })
      .catch((err) => {
        setLoadError(err instanceof Error ? err.message : "JSON 解析失败");
        setLoadState("error");
      });
  }

  const caseIds = report ? Object.keys(report.cases) : [];
  const activeCase = report && selectedCaseId ? report.cases[selectedCaseId] : null;
  const sharedStages = flowGraph.stages.filter((s) => s.shared);
  const branchStages = flowGraph.stages.filter((s) => !s.shared);

  return (
    <main className={styles.page}>
      <div className={styles.shell}>
        <header className={styles.top}>
          <div className={styles.brand}>
            <span className={styles.brandMark}>↳</span>
            RSI <span>/</span> N3 查询记忆离线实验台
          </div>
          <nav className={styles.navLinks}>
            <Link className={styles.textLink} href="/memory-flow">
              单题演示 /memory-flow ↗
            </Link>
            <label className={styles.fileBtn}>
              载入本地报告 JSON
              <input type="file" accept="application/json,.json" onChange={onFileSelect} />
            </label>
          </nav>
        </header>

        <section className={styles.hero}>
          <div>
            <p className={styles.context}>OFFLINE DEV REPLAY · @horsecoder/flow · STATIC REPORT VIEWER</p>
            <h1>N3 查询记忆对照回放</h1>
            <p className={styles.subtitle}>
              本页仅静态读取本地批量回放报告（<code>/query-memory-lab/report.json</code>），
              <strong>不会重新调用模型</strong>。固定 10 题沿用基线逐字相同的 N1/N2，对照旧 N3 与 BM25 FTS5 影子 N3。
            </p>
          </div>
          <div className={styles.badgeBox}>
            <span>图 ID</span>
            <code>{flowGraph.id}</code>
            {report && (
              <>
                <span>影子发布版本</span>
                <code>{report.experiment.release_id}</code>
              </>
            )}
          </div>
        </section>

        {/* Fixed N1->N6 graph with shared upstream + two branches */}
        <section className={styles.panel}>
          <div className={styles.panelHeader}>
            <h2>固定编排图（N1 → N2 → N3 → N4 → N5 → N6）</h2>
            <span>来源：<code>src/flows/query_memory_lab_graph.json</code> · 驱动：<code>n3_query_memory_flow.cjs</code></span>
          </div>
          <div className={styles.graphWrap}>
            <div className={styles.upstreamRow}>
              <div className={styles.laneLabel}>共享上游（逐字复用）</div>
              <div className={styles.stageRow}>
                {sharedStages.map((stage) => {
                  const st = activeCase?.arms.legacy_n3.stages[stage.id] ?? "missing";
                  return (
                    <button
                      key={stage.id}
                      type="button"
                      className={`${styles.node} ${selectedStage === stage.id ? styles.selectedNode : ""}`}
                      data-status={st}
                      onClick={() => setSelectedStage(stage.id)}
                    >
                      <div className={styles.nodeHead}>
                        <span className={styles.nodeIcon}>{stage.icon}</span>
                        <code>{stage.id}</code>
                        <small>{report ? statusLabel[st] ?? st : "固定节点"}</small>
                      </div>
                      <strong>{stage.title.replace(/^N\d\s*·\s*/, "")}</strong>
                      <span>{stage.subtitle}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className={styles.branchConnector} aria-hidden>
              <span>分叉对照（同 N1/N2、同 DeepSeek Flash thinking、同 N4 通用校验、同 SQLite 快照）</span>
            </div>

            <div className={styles.branchesGrid}>
              {(["legacy_n3", "bm25_n3"] as const).map((armKey) => {
                const armMeta = flowGraph.arms.find((a) => a.id === armKey)!;
                return (
                  <div key={armKey} className={styles.branchLane}>
                    <div className={styles.laneLabel}>
                      {armMeta.label} (<code>{armKey}</code>)
                    </div>
                    <div className={styles.branchRow}>
                      {branchStages.map((stage) => {
                        const st = activeCase?.arms[armKey].stages[stage.id] ?? "missing";
                        return (
                          <button
                            key={`${armKey}-${stage.id}`}
                            type="button"
                            className={`${styles.node} ${selectedStage === stage.id ? styles.selectedNode : ""}`}
                            data-status={st}
                            onClick={() => setSelectedStage(stage.id)}
                          >
                            <div className={styles.nodeHead}>
                              <span className={styles.nodeIcon}>{stage.icon}</span>
                              <code>{stage.id}</code>
                              <small>{report ? statusLabel[st] ?? st : "固定节点"}</small>
                            </div>
                            <strong>{stage.title.replace(/^N\d\s*·\s*/, "")}</strong>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        {loadState === "loading" && (
          <section className={styles.emptyPanel}>正在读取本地静态报告 <code>/query-memory-lab/report.json</code>…</section>
        )}

        {loadState === "missing" && (
          <section className={styles.emptyPanel}>
            <h2>尚未生成本地批量回放报告</h2>
            <p>
              当前工作区尚未运行 10 题离线配对回放，本页不展示硬编码假数据。请先运行影子发布与 10 题回放脚本生成{" "}
              <code>RSI/rsi-data-platform/public/query-memory-lab/report.json</code>，或点击右上角手动载入已生成的报告 JSON。
            </p>
            <pre className={styles.codeBlock}>
{`python RSI/services/rsi-memory-agent/n3_query_memory_replay.py \\
  --build-shadow-release \\
  --release-id n3-qm-shadow-2026-r2 \\
  --report RSI/rsi-data-platform/public/query-memory-lab/report.json`}
            </pre>
          </section>
        )}

        {loadState === "error" && (
          <section className={styles.errorPanel} role="alert">
            读取报告失败：{loadError}
          </section>
        )}

        {report && activeCase && (
          <>
            <div className={styles.noticeBanner}>
              <strong>开发回放声明：</strong> {report.dev_replay_disclaimer}
              <div className={styles.subNotice}>{report.comparison_scope_note}</div>
            </div>

            {/* Summary KPIs */}
            <section className={styles.kpiGrid}>
              <div className={styles.kpiCard}>
                <span>固定分母</span>
                <strong>{report.summary.denominator ?? 10}</strong>
                <small>含 N1 失败 {report.summary.n1_failed ?? 0} 题</small>
              </div>
              <div className={styles.kpiCard}>
                <span>旧 N3 EX</span>
                <strong>
                  {report.summary.legacy_n3_ex ?? 0} / {report.summary.denominator ?? 10}
                </strong>
                <small>工作流交付 {report.summary.legacy_n3_delivered ?? "未记录"} 题</small>
              </div>
              <div className={styles.kpiCard}>
                <span>BM25 N3 EX</span>
                <strong>
                  {report.summary.bm25_n3_ex ?? 0} / {report.summary.denominator ?? 10}
                </strong>
                <small>
                  召回 {report.summary.bm25_recalled_cases ?? 0} 题 · 适用 {report.summary.bm25_applicable_cases ?? 0} 题 · 交付 {report.summary.bm25_n3_delivered ?? "未记录"} 题
                </small>
              </div>
              <div className={styles.kpiCard}>
                <span>配对变化 (旧 → BM25)</span>
                <strong>
                  +{report.transitions_legacy_to_bm25["0_to_1"] ?? 0} / -{report.transitions_legacy_to_bm25["1_to_0"] ?? 0}
                </strong>
                <small>
                  同对 {report.transitions_legacy_to_bm25["1_to_1"] ?? 0} · 同错{" "}
                  {report.transitions_legacy_to_bm25["0_to_0"] ?? 0}
                </small>
              </div>
              {report.summary.historical_direct_available ? (
                <div className={styles.kpiCardMuted}>
                  <span>历史直接生成参照（单列）</span>
                  <strong>
                    {report.summary.historical_direct_ex ?? 0} / {report.summary.historical_direct_available}
                  </strong>
                  <small>仅作历史参照，不计入本次新配对</small>
                </div>
              ) : null}
            </section>

            {/* Case selector + detailed comparison */}
            <div className={styles.workspace}>
              <aside className={styles.caseListPanel}>
                <div className={styles.panelHeader}>
                  <h2>10 题固定队列</h2>
                  <span>按题查看</span>
                </div>
                <div className={styles.caseList}>
                  {caseIds.map((cid) => {
                    const row = report.cases[cid];
                    const lEx = row.arms.legacy_n3.scoring.ex;
                    const bEx = row.arms.bm25_n3.scoring.ex;
                    const n1Fail = row.upstream.n1_status !== "done";
                    return (
                      <button
                        key={cid}
                        type="button"
                        className={`${styles.caseItem} ${cid === selectedCaseId ? styles.caseItemActive : ""}`}
                        onClick={() => setSelectedCaseId(cid)}
                      >
                        <div className={styles.caseItemTop}>
                          <code>{cid}</code>
                          <span className={styles.dbTag}>{row.db_id}</span>
                        </div>
                        <div className={styles.caseItemBadges}>
                          {n1Fail ? (
                            <span className={styles.badgeFail}>N1 失败</span>
                          ) : (
                            <>
                              <span className={lEx ? styles.badgePass : styles.badgeMiss}>旧 {lEx}</span>
                              <span className={bEx ? styles.badgePass : styles.badgeMiss}>BM25 {bEx}</span>
                            </>
                          )}
                          {(row.arms.bm25_n3.n3.advisory_guidance?.length ?? 0) > 0 && (
                            <span className={styles.badgeInfo}>规则适用</span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </aside>

              <section className={styles.detailArea}>
                <div className={styles.panel}>
                  <div className={styles.panelHeader}>
                    <h2>
                      {activeCase.case_id} · <code>{activeCase.db_id}</code>
                    </h2>
                    <span>库版本：{activeCase.db_version ?? report.experiment.db_version ?? "bird-dev-2024-sqlite-v1"}</span>
                  </div>
                  <div className={styles.caseHeaderBody}>
                    <p className={styles.questionText}>{activeCase.question}</p>
                    {activeCase.evidence_text && (
                      <p className={styles.evidenceText}>
                        <strong>题面证据：</strong> {activeCase.evidence_text}
                      </p>
                    )}
                    <div className={styles.upstreamMeta}>
                      <span>
                        N1 状态：<strong>{activeCase.upstream.n1_status}</strong>
                        {activeCase.upstream.n1_error ? ` (${activeCase.upstream.n1_error})` : ""}
                      </span>
                      <span>
                        N2 待核项：<strong>{activeCase.upstream.n2_pending.length}</strong>
                      </span>
                      {activeCase.arms.bm25_n3.scoring.gold_error && (
                        <span className={styles.warnText}>
                          Gold 执行异常：{activeCase.arms.bm25_n3.scoring.gold_error}
                        </span>
                      )}
                    </div>
                    {activeCase.gold_reference && (
                      <details>
                        <summary>BIRD 参考 SQL 与评分结果</summary>
                        {activeCase.gold_reference.review_status === "pending" && (
                          <p className={styles.warnText}>Gold 口径待核，仍按官方答案计算 EX。</p>
                        )}
                        <pre className={styles.sqlBlock}>{activeCase.gold_reference.sql}</pre>
                        {activeCase.gold_reference.error ? (
                          <div className={styles.errorInline}>{activeCase.gold_reference.error}</div>
                        ) : (
                          <>
                            <span>去重元组数 {activeCase.gold_reference.distinct_tuple_count}，最多展示 5 条</span>
                            <pre className={styles.jsonBlock}>{JSON.stringify(activeCase.gold_reference.sample_rows ?? [], null, 2)}</pre>
                          </>
                        )}
                      </details>
                    )}
                  </div>
                </div>

                {/* Side-by-side comparison */}
                <div className={styles.armsGrid}>
                  {(["legacy_n3", "bm25_n3"] as const).map((armKey) => {
                    const arm = activeCase.arms[armKey];
                    const title = armKey === "legacy_n3" ? "旧 N3 对照臂" : "BM25 N3 影子实验臂";
                    return (
                      <div key={armKey} className={styles.panel}>
                        <div className={styles.panelHeader}>
                          <h2>{title}</h2>
                          <span className={arm.scoring.ex ? styles.badgePass : styles.badgeMiss}>
                            EX = {arm.scoring.ex}
                          </span>
                        </div>
                        <div className={styles.armBody}>
                          <div className={styles.metaRow}>
                            <span>N4 尝试：{arm.n4_attempts}</span>
                            <span>执行耗时：{arm.execution.seconds}s</span>
                            <span>
                              去重元组数：{arm.execution.distinct_tuple_count ?? "无"}
                            </span>
                            {armKey === "legacy_n3" && arm.legacy_scoped_ast_gate_applied && (
                              <span className={styles.badgeWarn}>含旧规则专属 AST 门禁</span>
                            )}
                          </div>

                          <h3>生成 SQL</h3>
                          {arm.sql ? (
                            <pre className={styles.sqlBlock}>{arm.sql}</pre>
                          ) : (
                            <div className={styles.errorInline}>
                              未生成 SQL：{arm.n4_error || activeCase.upstream.n1_error || "上游未完成"}
                            </div>
                          )}

                          <h3>SQLite 评分执行结果</h3>
                          {arm.execution.n5_error && (
                            <div className={styles.errorInline}>工作流 N5 未交付（{arm.execution.n5_error}）</div>
                          )}
                          {arm.execution.error ? (
                            <div className={styles.errorInline}>执行错误：{arm.execution.error}</div>
                          ) : (
                            <pre className={styles.jsonBlock}>
                              {JSON.stringify(arm.execution.sample_rows ?? [], null, 2)}
                            </pre>
                          )}

                          <h3>N3 规则与证据</h3>
                          {armKey === "legacy_n3" ? (
                            <pre className={styles.jsonBlock}>
                              {JSON.stringify(
                                {
                                  authoritative_facts: arm.n3.authoritative_facts ?? [],
                                  active_rules: arm.n3.active_rules ?? [],
                                  activated_recovery_rules: arm.n3.activated_recovery_rules ?? [],
                                },
                                null,
                                2,
                              )}
                            </pre>
                          ) : (
                            <div className={styles.n3Details}>
                              <div className={styles.metaRow}>
                                <span>状态码：<code>{arm.n3.status_code ?? "N/A"}</code></span>
                                <span>原因码：{(arm.n3.reason_codes ?? []).join(", ") || "无"}</span>
                              </div>
                              <div>
                                <strong>权威事实通道（不计入经验收益）：</strong>
                                {(arm.n3.authoritative_facts?.length ?? 0) === 0 ? (
                                  <span className={styles.mutedText}> 无</span>
                                ) : (
                                  <ul className={styles.compactList}>
                                    {arm.n3.authoritative_facts!.map((f) => (
                                      <li key={f.fact_id}>
                                        <code>{f.fact_id}</code>{" "}
                                        {f.table && f.column ? `${f.table}.${f.column}` : ""}{" "}
                                        {f.stored_value ? `→ ${f.stored_value}` : ""}
                                      </li>
                                    ))}
                                  </ul>
                                )}
                              </div>
                              <div>
                                <strong>BM25 召回与决策：</strong>
                                {(arm.n3.decisions?.length ?? 0) === 0 ? (
                                  <span className={styles.mutedText}> 无候选召回</span>
                                ) : (
                                  <ul className={styles.compactList}>
                                    {arm.n3.decisions!.map((d) => (
                                      <li key={d.entry_id}>
                                        <code>{d.entry_id}</code> ·{" "}
                                        <strong>{decisionLabel[d.decision] ?? d.decision}</strong> (
                                        <code>{d.reason_code}</code>, bm25={d.bm25_score})
                                        {d.matched_evidence.length > 0 && (
                                          <div className={styles.mutedText}>
                                            依据：{d.matched_evidence.join(" | ")}
                                          </div>
                                        )}
                                      </li>
                                    ))}
                                  </ul>
                                )}
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {/* AST structural evidence & attribution */}
                {activeCase.arms.bm25_n3.ast_evidence && (
                  <div className={styles.panel}>
                    <div className={styles.panelHeader}>
                      <h2>AST 结构证据与归因拆分（规则符合 vs 控制组决策改变 vs 输出列差异）</h2>
                      <span>当前聚焦节点：{selectedStage}</span>
                    </div>
                    <div className={styles.armBody}>
                      <pre className={styles.jsonBlock}>
                        {JSON.stringify(
                          {
                            per_rule: activeCase.arms.bm25_n3.ast_evidence.per_rule,
                            output_projection_diff: activeCase.arms.bm25_n3.ast_evidence.output_projection_diff,
                            attribution_notes: activeCase.attribution_notes,
                          },
                          null,
                          2,
                        )}
                      </pre>
                    </div>
                  </div>
                )}

                {/* Historical direct reference (strictly separated) */}
                {activeCase.historical_direct_reference && (
                  <details className={styles.panel}>
                    <summary className={styles.detailsSummary}>
                      历史直接生成参照（不计入本次新配对）· EX = {activeCase.historical_direct_reference.ex}
                    </summary>
                    <div className={styles.armBody}>
                      <pre className={styles.sqlBlock}>{activeCase.historical_direct_reference.sql}</pre>
                    </div>
                  </details>
                )}
              </section>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
