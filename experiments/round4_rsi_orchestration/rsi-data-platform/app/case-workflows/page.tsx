"use client";

import { useEffect, useState } from "react";

type Dataset = "spider" | "bird" | "beaver";
type CaseRow = { dataset: Dataset; number: number; case_id: string; title: string };
type FrontendCase = {
  dataset: Dataset;
  number: number;
  case_id: string;
  database: string;
  question: string;
  adjustment: { title: string; reason: string };
  edges: { source: string; target: string }[];
  nodes: { id: string; label: string; detail: string }[];
};
type QueryResult = {
  status: string;
  row_count?: number;
  distinct_rows?: number;
  columns?: string[];
  sample?: unknown[][];
};
type Run = {
  execution: string;
  time: string;
  stages: {
    N5: Record<"baseline" | "adjusted" | "reference", QueryResult>;
    N6: { ex: { baseline: boolean | null; adjusted: boolean | null } };
  };
};
type CaseView = { frontend: FrontendCase; result: Run | null };

const api = "/rsi-case-api";
const roles = { baseline: "原 SQL", adjusted: "调整后 SQL", reference: "参考 SQL" } as const;
const labels = { spider: "Spider 2.0-Lite · SQLite", bird: "BIRD · SQLite", beaver: "BEAVER · MySQL" } as const;
const metric = (value: boolean | null) => value === null ? "待核验" : String(Number(value));

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(api + path, { ...options, cache: "no-store" });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new Error(problem?.error ?? `请求失败（HTTP ${response.status}）`);
  }
  return response.json();
}

export default function CaseWorkflows() {
  const [cases, setCases] = useState<CaseRow[]>([]);
  const [dataset, setDataset] = useState<Dataset>("bird");
  const [number, setNumber] = useState(1);
  const [view, setView] = useState<CaseView | null>(null);
  const [active, setActive] = useState("N3");
  const [error, setError] = useState("");
  const [running, setRunning] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    request<CaseRow[]>("/cases", { signal: controller.signal })
      .then(setCases)
      .catch((problem: Error) => { if (!controller.signal.aborted) setError(problem.message); });
    return () => controller.abort();
  }, []);

  const casePath = `/${dataset}/case${number}`;
  useEffect(() => {
    const controller = new AbortController();
    request<CaseView>(casePath, { signal: controller.signal })
      .then(setView)
      .catch((problem: Error) => { if (!controller.signal.aborted) setError(problem.message); });
    return () => controller.abort();
  }, [casePath]);

  const current = view?.frontend.dataset === dataset && view.frontend.number === number ? view : null;

  function select(nextDataset: Dataset, nextNumber: number) {
    setError("");
    setActive("N3");
    setDataset(nextDataset);
    setNumber(nextNumber);
  }

  async function run() {
    if (!current || running) return;
    setError("");
    setRunning(true);
    try {
      const result = await request<Run>(casePath + "/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ edges: current.frontend.edges }),
      });
      setView({ ...current, result });
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "运行失败");
    } finally {
      setRunning(false);
    }
  }

  const node = current?.frontend.nodes.find(({ id }) => id === active);
  const result = current?.result;
  const visibleCases = cases.filter((item) => item.dataset === dataset);
  return (
    <main className="min-h-screen bg-slate-100 px-5 py-9 text-slate-900">
      <div className="mx-auto max-w-6xl">
        <header className="mb-6">
          <a href="/" className="text-sm font-medium text-teal-800 underline">RSI 数据平台</a>
          <h1 className="mt-2 text-3xl font-semibold">Spider、BIRD 与 BEAVER 工作流案例</h1>
        </header>
        <div className="grid gap-5 lg:grid-cols-[17rem_1fr]">
          <aside aria-label="案例目录" className="rounded-xl border border-slate-200 bg-white p-4 lg:max-h-[80vh] lg:overflow-auto">
            <label className="block text-sm font-medium" htmlFor="dataset">数据集</label>
            <select id="dataset" value={dataset} disabled={running}
              onChange={(event) => select(event.target.value as Dataset, 1)}
              className="mt-2 w-full rounded border border-slate-300 p-2">
              <option value="spider">{labels.spider}</option>
              <option value="bird">{labels.bird}</option>
              <option value="beaver">{labels.beaver}</option>
            </select>
            <p className="mt-2 text-sm text-slate-600">{visibleCases.length} 道案例</p>
            <ol className="mt-3 grid gap-1">
              {visibleCases.map((item) => (
                <li key={item.case_id}>
                  <button type="button" disabled={running} aria-pressed={number === item.number}
                    aria-label={`case${item.number} ${item.case_id}`}
                    onClick={() => select(dataset, item.number)}
                    className="w-full rounded px-2 py-2 text-left text-sm hover:bg-slate-100 aria-pressed:bg-teal-100">
                    <span className="block font-medium">case{item.number} · {item.case_id}</span>
                    <span className="text-slate-600">{item.title}</span>
                  </button>
                </li>
              ))}
            </ol>
          </aside>
          <section aria-label="案例工作流" className="min-w-0 rounded-xl border border-slate-200 bg-white p-5">
            {error && <p role="alert" className="mb-3 text-red-800">{error}</p>}
            {!current && !error && <p role="status">正在读取案例…</p>}
            {current && <>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="text-sm text-teal-800">{labels[dataset]} · {current.frontend.database}</p>
                  <h2 className="text-xl font-semibold">case{number} · {current.frontend.case_id}</h2>
                </div>
                <button type="button" disabled={running} onClick={() => void run()}
                  className="rounded bg-teal-800 px-4 py-2 text-white disabled:opacity-60">
                  {running ? "正在运行…" : "运行此案例"}
                </button>
              </div>
              <p className="my-4 text-sm">{current.frontend.question}</p>
              <nav aria-label="N1–N6 工作流节点" className="grid gap-2 sm:grid-cols-3 xl:grid-cols-6">
                {current.frontend.edges.flatMap(({ target }) => {
                  const item = current.frontend.nodes.find(({ id }) => id === target);
                  return item ? [<button key={item.id} type="button" aria-pressed={active === item.id}
                    onClick={() => setActive(item.id)}
                    className="rounded border border-slate-200 p-2 text-left text-sm aria-pressed:border-teal-600 aria-pressed:bg-teal-50">
                    <strong className="block text-teal-800">{item.id}</strong>{item.label}
                  </button>] : [];
                })}
              </nav>
              {node && <section className="mt-4 rounded bg-slate-50 p-3">
                <h3 className="text-sm font-semibold">{node.id} · {node.label}</h3>
                <pre className="mt-2 whitespace-pre-wrap break-words text-sm">{node.detail}</pre>
              </section>}
              {result && <section className="mt-5 border-t border-slate-200 pt-4" aria-label="运行结果">
                <h3 className="font-semibold">本地数据库运行结果</h3>
                <p data-testid="case-ex" className="mt-1 font-medium text-teal-800">
                  EX {metric(result.stages.N6.ex.baseline)} → {metric(result.stages.N6.ex.adjusted)}
                </p>
                <p className="mb-3 text-sm text-slate-600">{result.time}</p>
                <div className="grid gap-2 sm:grid-cols-3">
                  {Object.entries(roles).map(([key, title]) => {
                    const query = result.stages.N5[key as keyof typeof roles];
                    return <div key={key} className="min-w-0 rounded bg-slate-50 p-3 text-sm">
                      <h4 className="font-medium">{title}</h4>
                      {query.status === "ok" ? <>
                        <p>{query.row_count} 行 · {query.distinct_rows} 个不同元组</p>
                        <pre className="mt-1 overflow-auto text-xs">{JSON.stringify(query.sample, null, 2)}</pre>
                      </> : <p>执行状态 {query.status}</p>}
                    </div>;
                  })}
                </div>
              </section>}
            </>}
          </section>
        </div>
      </div>
    </main>
  );
}
