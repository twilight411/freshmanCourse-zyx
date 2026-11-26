"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

const CASES = ["D24-0440", "D24-1475"] as const;
const STAGES = [
  ["N1", "Schema 绑定"],
  ["N2", "查库证据"],
  ["N3", "Memory"],
  ["N4", "SQL 与 AST"],
  ["N5", "查询结果"],
  ["N6", "交付"],
] as const;
const API = "/rsi-spring/bird-workflow/runs";
const LABEL: Record<string, string> = {
  pending: "等待", running: "执行中", done: "完成", failed: "失败",
  skipped: "已跳过", delivered: "已交付", blocked: "已阻断",
};
const BADGE: Record<string, string> = {
  pending: "bg-slate-100 text-slate-600", running: "bg-sky-100 text-sky-900",
  done: "bg-emerald-100 text-emerald-900", delivered: "bg-emerald-100 text-emerald-900",
  failed: "bg-red-100 text-red-900", blocked: "bg-red-100 text-red-900", skipped: "bg-slate-100 text-slate-600",
};

type CaseId = (typeof CASES)[number];
type Arm = "off" | "on";
type Rule = { id?: string; rule_id?: string };
type Cell = string | number | null;
type Details = {
  question?: string; db_id?: string; sql?: string; columns?: string[]; rows?: Cell[][];
  active_rules?: Rule[]; activated_recovery_rules?: Rule[];
};
type Stage = { status: string; elapsedMs?: number; details: Details };
type Run = {
  runId: string; caseId: CaseId; memoryEnabled: boolean; status: string; error?: string; stages: Record<string, Stage>;
  benchmark?: { ex?: number | null; error?: string; goldError?: string | null; executionError?: string | null };
};
type ArmView = { busy: boolean; run?: Run; error?: string };

async function request(path: string, init?: RequestInit): Promise<Run> {
  const response = await fetch(path, { ...init, cache: "no-store", signal: AbortSignal.timeout(8000) });
  if (!response.ok) {
    throw new Error(`请求失败（HTTP ${response.status}）`);
  }
  return response.json();
}

function ArmPanel({ arm, view, start }: { arm: Arm; view?: ArmView; start: () => void }) {
  const run = view?.run;
  const n3 = run?.stages.N3;
  const n4 = run?.stages.N4.details;
  const n5 = run?.stages.N5.details;
  const rules = [
    ...(n3?.details.active_rules ?? []),
    ...(n3?.details.activated_recovery_rules ?? []),
  ].map(rule => rule.id ?? rule.rule_id).filter(Boolean);
  const ex = run?.benchmark?.ex;

  return (
    <article className="min-w-0 rounded-xl border border-slate-200 bg-white p-5 shadow-sm" data-arm={arm}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">N3 {arm === "on" ? "开启" : "关闭"}</h2>
        <button type="button" aria-label={arm === "on" ? "运行 N3 开启组" : "运行 N3 关闭组"}
          onClick={start} disabled={view?.busy}
          className="rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium hover:bg-slate-50 disabled:opacity-50">
          {view?.busy ? "运行中" : "运行此组"}
        </button>
      </div>
      {view?.error && <p role="alert" className="mt-3 text-sm text-red-700">{view.error}</p>}
      {run && (
        <>
          <div className="mt-3 flex flex-wrap items-center gap-2" aria-live="polite">
            <span className={`rounded px-2 py-1 text-xs ${BADGE[run.status]}`} data-run-status={run.status}>
              {LABEL[run.status]}
            </span>
            <span data-ex={ex} className="rounded bg-slate-900 px-2 py-1 text-xs font-semibold text-white">
              {typeof ex === "number" ? `独立 EX ${ex}` : run.status === "running" ? "EX 待评分" : "EX 未出分"}
            </span>
            <span className="text-xs text-red-700">
              {run.error ?? run.benchmark?.error ?? run.benchmark?.goldError ?? run.benchmark?.executionError}
            </span>
          </div>
          <div className="mt-4 space-y-2">
            {STAGES.map(([id, name]) => {
              const stage = run.stages[id];
              return (
                <details key={id} data-stage={id} data-status={stage.status} className="rounded-md border border-slate-200">
                  <summary className="cursor-pointer px-3 py-2 text-sm">
                    <span className="font-medium">{id} {name}</span>
                    <span className={`ml-2 rounded px-1.5 py-0.5 text-xs ${BADGE[stage.status]}`}>{LABEL[stage.status]}</span>
                    {typeof stage.elapsedMs === "number" &&
                      <span className="ml-2 text-xs text-slate-500">{stage.elapsedMs} ms</span>}
                  </summary>
                  <pre className="max-h-64 overflow-auto border-t border-slate-200 bg-slate-50 p-3 text-xs">
                    {JSON.stringify(stage.details, null, 2)}
                  </pre>
                </details>
              );
            })}
          </div>
          {n3?.status === "done" && (
            <p className="mt-4 break-words text-sm" data-memory-rules={rules.join(",")}>
              <span className="font-semibold">命中规则</span> {rules.join(" · ") || "无"}
            </p>
          )}
          {n4?.sql && (
            <section className="mt-4">
              <h3 className="mb-1 text-sm font-semibold">N4 候选 SQL</h3>
              <pre data-n4-sql className="whitespace-pre-wrap break-words rounded bg-slate-900 p-3 text-xs text-slate-50">
                {n4.sql}
              </pre>
            </section>
          )}
          {n5?.rows && (
            <section className="mt-4">
              <h3 className="mb-1 text-sm font-semibold">N5 SQLite 实际结果</h3>
              <div data-n5-result className="overflow-x-auto">
                {n5.rows.length === 0 ? <p className="text-sm text-slate-600">空结果（0 行）</p> : (
                  <table className="w-full border-collapse text-left text-sm">
                    <thead className="bg-slate-100"><tr>
                      {n5.columns?.map((column, index) => <th key={index} className="p-2">{column}</th>)}
                    </tr></thead>
                    <tbody>{n5.rows.map((row, i) => <tr key={i} className="border-b border-slate-200">
                      {row.map((cell, j) => <td key={j} className="p-2">{cell ?? "NULL"}</td>)}
                    </tr>)}</tbody>
                  </table>
                )}
              </div>
            </section>
          )}
        </>
      )}
    </article>
  );
}

export default function DevExamplesBirdPage() {
  const [selected, setSelected] = useState<CaseId>(CASES[0]);
  const [views, setViews] = useState<Partial<Record<string, ArmView>>>({});
  const off = views[`${selected}:off`];
  const on = views[`${selected}:on`];
  const offPrompt = off?.run?.stages.N1.details;
  const prompt = offPrompt?.question ? offPrompt : on?.run?.stages.N1.details;

  useEffect(() => {
    const link = new URLSearchParams(window.location.search);
    const caseId = CASES.find(item => item === link.get("caseId"));
    if (!caseId) return;
    setSelected(caseId);
    let mounted = true;
    (["off", "on"] as const).forEach(async arm => {
      const id = link.get(arm);
      if (!id || !/^[a-f0-9-]{36}$/.test(id)) return;
      const key = `${caseId}:${arm}`;
      setViews(previous => ({ ...previous, [key]: { busy: true } }));
      let view: ArmView;
      try {
        const run = await request(`${API}/${id}`);
        if (run.caseId !== caseId || run.memoryEnabled !== (arm === "on") || run.status === "running") {
          throw new Error("链接未指向这一组已完成的运行");
        }
        view = { busy: false, run };
      } catch (error) {
        view = { busy: false, error: error instanceof Error ? error.message : String(error) };
      }
      if (mounted) setViews(previous => ({ ...previous, [key]: view }));
    });
    return () => { mounted = false; };
  }, []);

  async function start(arm: Arm) {
    const key = `${selected}:${arm}`;
    const update = (view: ArmView) => setViews(previous => ({ ...previous, [key]: view }));
    update({ busy: true });
    let run: Run | undefined;
    try {
      run = await request(API, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ caseId: selected, memoryEnabled: arm === "on" }),
      });
      const url = `${API}/${encodeURIComponent(run.runId)}`;
      const deadline = Date.now() + 210000;
      let errors = 0;
      while (run.status === "running") {
        update({ busy: true, run });
        if (Date.now() >= deadline) {
          throw new Error("等待进度超时");
        }
        await new Promise(resolve => setTimeout(resolve, 350));
        try {
          run = await request(url);
          errors = 0;
        } catch (error) {
          if (++errors >= 3) throw error;
        }
      }
      update({ busy: false, run });
    } catch (error) {
      update({ busy: false, run, error: error instanceof Error ? error.message : String(error) });
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 p-5 text-slate-900 sm:p-8">
      <div className="mx-auto max-w-6xl">
        <header className="border-b border-slate-200 pb-5">
          <Link href="/" className="text-sm text-slate-600 hover:underline">返回 RSI</Link>
          <h1 className="mt-2 text-2xl font-semibold sm:text-3xl">BIRD · dev_examples 工作流</h1>
          <p className="mt-2 text-sm text-slate-600">
            Java 推进 N1–N6，Python 执行节点。N1/N2 使用共同的冻结输入，N4 回放各组已保存的模型候选，N5 现场查库，N6 后独立计算 EX。
          </p>
        </header>
        <div className="my-5 flex flex-wrap items-center gap-3">
          <label className="text-sm font-medium" htmlFor="bird-case">题号</label>
          <select id="bird-case" value={selected} onChange={e => setSelected(e.target.value as CaseId)}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm">
            {CASES.map(caseId => <option key={caseId}>{caseId}</option>)}
          </select>
          <button type="button" onClick={() => { void start("off"); void start("on"); }}
            disabled={off?.busy || on?.busy}
            className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50">
            运行两组对照
          </button>
        </div>
        {prompt?.question && <p className="mb-5 text-sm">
          <span className="mr-2 inline-block rounded bg-slate-200 px-2 py-0.5 font-mono text-xs">{prompt.db_id}</span>
          {prompt.question}
        </p>}
        <div className="grid gap-4 lg:grid-cols-2">
          <ArmPanel arm="off" view={off} start={() => void start("off")} />
          <ArmPanel arm="on" view={on} start={() => void start("on")} />
        </div>
      </div>
    </main>
  );
}
