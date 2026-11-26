"use client";

import Link from "next/link";
import { useEffect, useState, type ChangeEvent } from "react";
import flowGraph from "@/src/flows/n0_experiment_graph.json";
import styles from "../page.module.css";

type StageStatus = "done" | "failed" | "skipped" | "running" | "missing" | "not_applicable";
type Finding = { code: string; severity: string; detail: unknown };

type N0Payload = {
  status?: StageStatus;
  reason?: string;
  degraded?: boolean;
  degraded_reason?: string;
  diagnostics?: Record<string, unknown>[];
  deterministic_constraints?: {
    output_mappings?: Record<string, unknown>[];
    formula_constraints?: Record<string, unknown>[];
    locked_output_columns?: string[];
  };
  intent?: {
    working_interpretation_id?: string;
    alternative_interpretation_ids?: string[];
    interpretations?: { interp_id: string; summary?: string }[];
    pending_ambiguities?: { amb_id: string; kind?: string; reason?: string }[];
  } | null;
};

type ArmPayload = {
  stages: Record<string, StageStatus>;
  n0?: N0Payload;
  n1_status?: string;
  n1_error?: string | null;
  n1_output_bindings?: { table: string; column: string; req_ids?: string[] }[];
  n2_status?: string;
  n2_pending?: { kind: string; target: string }[];
  n3?: {
    status_code?: string;
    reason_codes?: string[];
    verified_target_binding_diagnostics?: Record<string, unknown>[];
  };
  first_attempt_sql?: string | null;
  first_attempt_ex?: number | null;
  sql: string | null;
  outputs: string[];
  n4_status?: string;
  n4_error?: string | null;
  n4_attempts: number;
  n4_findings: Finding[];
  n4_attempt_findings?: Finding[][];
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
};

type CaseReport = {
  case_id: string;
  db_id: string;
  db_version?: string;
  question: string;
  evidence_text: string;
  gold_reference?: {
    sql: string;
    sample_rows: unknown[][] | null;
    distinct_tuple_count: number | null;
    error?: string | null;
  };
  arms: {
    no_n0: ArmPayload;
    with_n0: ArmPayload;
  };
};

type N0LabReport = {
  report_version: string;
  generated_at: string;
  dev_replay_disclaimer: string;
  comparison_scope_note: string;
  experiment: {
    model: string;
    bundle_version: string;
    release_id: string;
    db_version?: string;
    metric: string;
    timeout_seconds: number;
    cohort_size: number;
  };
  summary: Record<string, number>;
  transitions_no_n0_to_with_n0: Record<string, number>;
  cases: Record<string, CaseReport>;
};

const statusLabel: Record<string, string> = {
  done: "已完成",
  failed: "失败",
  skipped: "已跳过",
  running: "运行中",
  missing: "未记录",
  not_applicable: "未启用",
};

export default function N0ExperimentLabView() {
  const [report, setReport] = useState<N0LabReport | null>(null);
  const [loadState, setLoadState] = useState<"loading" | "ready" | "missing" | "error">("loading");
  const [loadError, setLoadError] = useState("");
  const [selectedCaseId, setSelectedCaseId] = useState<string>("");
  const [selectedStage, setSelectedStage] = useState<string>("N0");

  useEffect(() => {
    let active = true;
    fetch("/query-memory-lab/n0-report.json", { cache: "no-store" })
      .then(async (res) => {
        if (res.status === 404) {
          if (active) setLoadState("missing");
          return;
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = (await res.json()) as N0LabReport;
        if (!active) return;
        setReport(data);
        const ids = Object.keys(data.cases || {});
        if (ids.length) setSelectedCaseId(ids[0]);
        setLoadState("ready");
      })
      .catch((err) => {
        if (!active) return;
        setLoadError(err instanceof Error ? err.message : "读取 N0 离线报告失败");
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
        const parsed = JSON.parse(text) as N0LabReport;
        if (!parsed.cases || !parsed.experiment) {
          throw new Error("所选 JSON 不符合 N0 实验报告格式。");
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

  return (
    <main className={styles.page}>
      <div className={styles.shell}>
        <header className={styles.top}>
          <div className={styles.brand}>
            <span className={styles.brandMark}>◈</span>
            RSI <span>/</span> N0 意图提取单候选实验台
          </div>
          <nav className={styles.navLinks}>
            <Link className={styles.textLink} href="/query-memory-lab">
              旧 N1–N6 对照页 ↗
            </Link>
            <Link className={styles.textLink} href="/memory-flow">
              单题演示 /memory-flow ↗
            </Link>
            <label className={styles.fileBtn}>
              载入本地 N0 报告 JSON
              <input type="file" accept="application/json,.json" onChange={onFileSelect} />
            </label>
          </nav>
        </header>

        <section className={styles.hero}>
          <div>
            <p className={styles.context}>SINGLE-CANDIDATE N0 EXPERIMENT · @horsecoder/flow · STATIC REPORT VIEWER</p>
            <h1>N0 意图提取对照回放（no_n0 vs with_n0）</h1>
            <p className={styles.subtitle}>
              本页静态读取独立报告（<code>/query-memory-lab/n0-report.json</code>），<strong>不会触发模型调用</strong>。
              两组均现场重跑 N1/N2 并隔离 N2 事实缓存，保留旧版 N1–N6 图与报告不变。
            </p>
          </div>
          <div className={styles.badgeBox}>
            <span>图 ID</span>
            <code>{flowGraph.id}</code>
            {report && (
              <>
                <span>BM25 影子版本</span>
                <code>{report.experiment.release_id}</code>
              </>
            )}
          </div>
        </section>

        {/* 7-node N0->N6 paired graph (visible even without report) */}
        <section className={styles.panel}>
          <div className={styles.panelHeader}>
            <h2>实验编排图（N0 → N1 → N2 → N3 → N4 → N5 → N6）</h2>
            <span>
              来源：<code>src/flows/n0_experiment_graph.json</code> · 驱动：<code>n3_query_memory_flow.cjs</code>
            </span>
          </div>
          <div className={styles.graphWrap}>
            <div className={styles.branchesGrid}>
              {(["no_n0", "with_n0"] as const).map((armKey) => {
                const armMeta = flowGraph.arms.find((a) => a.id === armKey)!;
                return (
                  <div key={armKey} className={styles.branchLane}>
                    <div className={styles.laneLabel}>
                      {armMeta.label} (<code>{armKey}</code>)
                    </div>
                    <div className={styles.branchRow}>
                      {flowGraph.stages.map((stage) => {
                        const fallback: StageStatus =
                          armKey === "no_n0" && stage.id === "N0" ? "not_applicable" : "missing";
                        const st = activeCase?.arms[armKey]?.stages[stage.id] ?? fallback;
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
                              <small>{report ? statusLabel[st] ?? st : armKey === "no_n0" && stage.id === "N0" ? "跳过 N0" : "固定节点"}</small>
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
          <section className={styles.emptyPanel}>
            正在读取本地静态报告 <code>/query-memory-lab/n0-report.json</code>…
          </section>
        )}

        {loadState === "missing" && (
          <section className={styles.emptyPanel}>
            <h2>尚未生成 N0 离线配对回放报告</h2>
            <p>
              当前工作区尚无 <code>RSI/rsi-data-platform/public/query-memory-lab/n0-report.json</code>。
              可由复审方运行 N0 回放脚本生成报告，或点击右上角直接载入本地报告 JSON。
            </p>
            <pre className={styles.codeBlock}>
{`python RSI/services/rsi-memory-agent/n0_experiment_replay.py \\
  --release-id n3-qm-shadow-2026-r3 \\
  --report RSI/rsi-data-platform/public/query-memory-lab/n0-report.json`}
            </pre>
          </section>
        )}

        {loadState === "error" && (
          <section className={styles.errorPanel} role="alert">
            读取 N0 报告失败：{loadError}
          </section>
        )}

        {report && activeCase && (
          <>
            <div className={styles.noticeBanner}>
              <strong>实验说明：</strong> {report.dev_replay_disclaimer}
              <div className={styles.subNotice}>{report.comparison_scope_note}</div>
            </div>

            <section className={styles.kpiGrid}>
              <div className={styles.kpiCard}>
                <span>固定分母</span>
                <strong>{report.summary.denominator ?? 10}</strong>
                <small>旧 N1 失败题保留在分母</small>
              </div>
              <div className={styles.kpiCard}>
                <span>no_n0 EX</span>
                <strong>
                  {report.summary.no_n0_ex ?? 0} / {report.summary.denominator ?? 10}
                </strong>
                <small>交付 {report.summary.no_n0_delivered ?? 0} 题</small>
              </div>
              <div className={styles.kpiCard}>
                <span>with_n0 EX</span>
                <strong>
                  {report.summary.with_n0_ex ?? 0} / {report.summary.denominator ?? 10}
                </strong>
                <small>
                  降级 {report.summary.with_n0_degraded_cases ?? 0} 题 · 多解释{" "}
                  {report.summary.with_n0_multi_interp_cases ?? 0} 题
                </small>
              </div>
              <div className={styles.kpiCard}>
                <span>配对变化 (no_n0 → with_n0)</span>
                <strong>
                  +{report.transitions_no_n0_to_with_n0["0_to_1"] ?? 0} / -
                  {report.transitions_no_n0_to_with_n0["1_to_0"] ?? 0}
                </strong>
                <small>
                  同对 {report.transitions_no_n0_to_with_n0["1_to_1"] ?? 0} · 同错{" "}
                  {report.transitions_no_n0_to_with_n0["0_to_0"] ?? 0}
                </small>
              </div>
            </section>

            <div className={styles.workspace}>
              <aside className={styles.caseListPanel}>
                <div className={styles.panelHeader}>
                  <h2>固定队列</h2>
                  <span>按题查看</span>
                </div>
                <div className={styles.caseList}>
                  {caseIds.map((cid) => {
                    const row = report.cases[cid];
                    const cEx = row.arms.no_n0.scoring.ex;
                    const tEx = row.arms.with_n0.scoring.ex;
                    const degraded = Boolean(row.arms.with_n0.n0?.degraded);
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
                          <span className={cEx ? styles.badgePass : styles.badgeMiss}>no_n0 {cEx}</span>
                          <span className={tEx ? styles.badgePass : styles.badgeMiss}>with_n0 {tEx}</span>
                          {degraded && <span className={styles.badgeWarn}>N0 降级</span>}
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
                    <span>当前聚焦节点：{selectedStage}</span>
                  </div>
                  <div className={styles.caseHeaderBody}>
                    <p className={styles.questionText}>{activeCase.question}</p>
                    {activeCase.evidence_text && (
                      <p className={styles.evidenceText}>
                        <strong>题面证据：</strong> {activeCase.evidence_text}
                      </p>
                    )}
                  </div>
                </div>

                <div className={styles.armsGrid}>
                  {(["no_n0", "with_n0"] as const).map((armKey) => {
                    const arm = activeCase.arms[armKey];
                    const title = armKey === "no_n0" ? "无 N0 对照臂 (no_n0)" : "接入 N0 实验臂 (with_n0)";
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
                            <span>首条 EX：{arm.first_attempt_ex ?? "无"}</span>
                            <span>去重元组：{arm.execution.distinct_tuple_count ?? "无"}</span>
                          </div>
                          <h3>最终 SQL</h3>
                          {arm.sql ? (
                            <pre className={styles.sqlBlock}>{arm.sql}</pre>
                          ) : (
                            <div className={styles.errorInline}>{arm.n4_error || arm.n1_error || "未生成 SQL"}</div>
                          )}
                          {arm.first_attempt_sql && arm.first_attempt_sql !== arm.sql && (
                            <>
                              <h3>首条尝试 SQL</h3>
                              <pre className={styles.sqlBlock}>{arm.first_attempt_sql}</pre>
                            </>
                          )}
                          <h3>SQLite 评分执行结果</h3>
                          {arm.execution.n5_error && (
                            <div className={styles.errorInline}>N5 未交付（{arm.execution.n5_error}）</div>
                          )}
                          {arm.execution.error ? (
                            <div className={styles.errorInline}>{arm.execution.error}</div>
                          ) : (
                            <pre className={styles.jsonBlock}>{JSON.stringify(arm.execution.sample_rows ?? [], null, 2)}</pre>
                          )}
                          {arm.n1_output_bindings && (
                            <details>
                              <summary>N1 输出列绑定</summary>
                              <pre className={styles.jsonBlock}>{JSON.stringify(arm.n1_output_bindings, null, 2)}</pre>
                            </details>
                          )}
                          {armKey === "with_n0" && arm.n0 && (
                            <>
                              <h3>N0 意图、独立约束与待核解释</h3>
                              <pre className={styles.jsonBlock}>{JSON.stringify(arm.n0, null, 2)}</pre>
                            </>
                          )}
                          {(arm.n4_attempt_findings ?? [arm.n4_findings]).some((findings) => findings.length > 0) && (
                            <>
                              <h3>N4 逐次校验记录</h3>
                              <pre className={styles.jsonBlock}>{JSON.stringify(arm.n4_attempt_findings ?? [arm.n4_findings], null, 2)}</pre>
                            </>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
