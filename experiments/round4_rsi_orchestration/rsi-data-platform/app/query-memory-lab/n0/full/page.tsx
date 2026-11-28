"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import styles from "../../page.module.css";

const assetPath = "/query-memory-lab/n0-full-";

type Progress = {
  phase: "generating" | "scoring" | "done" | "paused";
  denominator: number;
  terminal: number;
  scored?: number;
  has_sql?: number;
  delivered?: number;
  message?: string;
  partial_ready?: boolean;
};

type CaseResult = {
  case_id: string;
  db_id: string;
  question: string;
  sql: string | null;
  ex: number;
  execution_error?: string | null;
  gold_error?: string | null;
  n5_error?: string | null;
  workflow_error?: string | null;
  first_failed_stage?: string | null;
};

type Report = {
  model: string;
  summary: { questions: number; ex: number; has_sql: number; delivered: number };
  cases: Record<string, CaseResult>;
  coverage?: { full_cohort: number; scored: number; unscored: number };
};

async function readAsset<T>(name: string, signal: AbortSignal): Promise<T | null> {
  const response = await fetch(`${assetPath}${name}.json`, { cache: "no-store", signal });
  return response.ok ? await response.json() as T : null;
}

export default function FullN0Page() {
  const [progress, setProgress] = useState<Progress | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState("");
  const [statusError, setStatusError] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let partialLoaded = false;
    async function refresh() {
      try {
        const data = await readAsset<Progress>("progress", controller.signal);
        if (controller.signal.aborted) return;
        setProgress(data);
        setStatusError(false);
        if (data?.phase === "done") {
          const result = await readAsset<Report>("report", controller.signal);
          if (controller.signal.aborted) return;
          if (result) {
            setReport(result);
            return;
          }
        } else if (data?.phase === "paused" && data.partial_ready && !partialLoaded) {
          const partial = await readAsset<Report>("partial", controller.signal);
          if (partial && !controller.signal.aborted) {
            partialLoaded = true;
            setReport(partial);
          }
        } else if (data?.phase !== "paused" && partialLoaded) {
          partialLoaded = false;
          setReport(null);
        }
      } catch {
        if (!controller.signal.aborted) setStatusError(true);
      }
      if (!controller.signal.aborted) timer = setTimeout(refresh, 10000);
    }
    void refresh();
    return () => { controller.abort(); clearTimeout(timer); };
  }, []);

  const matches = useMemo(() => {
    const term = search.trim().toLowerCase();
    return Object.values(report?.cases ?? {}).filter((row) =>
      `${row.case_id} ${row.db_id} ${row.question}`.toLowerCase().includes(term));
  }, [report, search]);
  const active = matches.find((row) => row.case_id === selected) ?? matches[0];
  const scoring = progress?.phase === "scoring" || progress?.phase === "done";
  const total = progress?.denominator ?? 1534;
  const completed = scoring ? progress?.scored ?? 0 : progress?.terminal ?? 0;

  return (
    <main className={styles.page}>
      <div className={styles.shell}>
        <header className={styles.top}>
          <span className={styles.brand}>BIRD Dev 2024</span>
          <nav className={styles.navLinks}>
            <Link className={styles.textLink} href="/query-memory-lab/n0">返回 10 题配对实验</Link>
            {report && <a className={styles.textLink} href={`${assetPath}${report.coverage ? "partial" : "report"}.json`} download>{report.coverage ? "下载已评分结果" : "下载全部结果"}</a>}
          </nav>
        </header>
        <div className={styles.hero}>
          <div>
            <h1>全量 N0 评测</h1>
            <p className={styles.subtitle}>启用 N0 的单组工作流 · {total} 题</p>
          </div>
        </div>
        {statusError && <div className={styles.errorPanel} role="status">暂时无法读取进度，正在重试。</div>}
        {(!report || progress?.phase === "paused") && (
          <section className={styles.emptyPanel} aria-live="polite">
            <h2>{progress?.phase === "paused" ? "运行暂停" : progress?.phase === "done" ? "正在加载评分报告" : scoring ? "正在计算 EX" : progress ? "正在生成 SQL" : "等待读取进度"}</h2>
            <progress value={completed} max={total} aria-label="全量评测进度" />
            <p>{completed} / {total} 题{scoring ? "已评分" : "已结束流程"}</p>
            {progress?.has_sql !== undefined && <p>{progress.has_sql} 题已生成 SQL，{progress.delivered ?? 0} 题已交付结果</p>}
            {progress?.message && <p>{progress.message}</p>}
          </section>
        )}
        {report && (
          <>
            <section className={styles.kpiGrid}>
              <div className={styles.kpiCard}><span>{report.coverage ? "已评分子集 EX" : "EX"}</span><strong>{report.summary.ex} / {report.summary.questions}</strong><small>{(100 * report.summary.ex / report.summary.questions).toFixed(2)}%</small></div>
              <div className={styles.kpiCard}><span>生成 SQL</span><strong>{report.summary.has_sql}</strong></div>
              <div className={styles.kpiCard}><span>工作流交付</span><strong>{report.summary.delivered}</strong></div>
              <div className={styles.kpiCard}><span>模型</span><strong>{report.model}</strong></div>
            </section>
            <section className={styles.emptyPanel}>
              <h2>精选案例明细</h2>
              <p>统计覆盖 {report.summary.questions} 题，此处随仓提供 10 道案例。</p>
              <div className={styles.metaRow}>
                <label>搜索题号、数据库或题目 <input value={search} onChange={(event) => { setSearch(event.target.value); setSelected(""); }} /></label>
                {active && (
                  <label>选择题目 <select value={active.case_id} onChange={(event) => setSelected(event.target.value)}>
                    {matches.slice(0, 60).map((row) => <option value={row.case_id} key={row.case_id}>{row.case_id} · {row.db_id}</option>)}
                  </select></label>
                )}
                <span>{matches.length > 60 ? `找到 ${matches.length} 题，显示前 60 题` : `找到 ${matches.length} 题`}</span>
              </div>
              {active && (
                <>
                  <h3>{active.case_id} · EX {active.ex}</h3>
                  <p>{active.question}</p>
                  {active.sql ? <pre className={styles.sqlBlock}>{active.sql}</pre> : <p>未生成最终 SQL。</p>}
                  {active.workflow_error && <p>流程在 {active.first_failed_stage} 失败（{active.workflow_error}）</p>}
                  {active.execution_error && <p>评分执行错误（{active.execution_error}）</p>}
                  {active.gold_error && <p>参考 SQL 执行错误（{active.gold_error}）</p>}
                </>
              )}
            </section>
          </>
        )}
      </div>
    </main>
  );
}
