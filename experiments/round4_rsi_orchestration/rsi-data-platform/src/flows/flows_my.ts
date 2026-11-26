import { load, register, run } from "@horsecoder/flow";

export const memoryStages = [
  { id: "N1", label: "理解题意", icon: "◎" },
  { id: "N2", label: "查证据", icon: "⊞" },
  { id: "N3", label: "匹配记忆", icon: "◇" },
  { id: "N4", label: "生成 SQL", icon: "⌘" },
  { id: "N5", label: "只读执行", icon: "▷" },
  { id: "N6", label: "交付结果", icon: "✓" },
] as const;

type StageId = (typeof memoryStages)[number]["id"];
export type FlowPoint = "start" | StageId | "end";
export type FlowEdge = { source: FlowPoint; target: FlowPoint };
const route = ["start", ...memoryStages.map(({ id }) => id), "end"] as FlowPoint[];
export const defaultMemoryEdges: FlowEdge[] = route.slice(1).map((target, index) => ({ source: route[index], target }));
const requiredStages = memoryStages.map(({ id }) => id).filter((id) => id !== "N3");

export function compileMemoryGraph(edges: readonly FlowEdge[]) {
  const next = new Map<FlowPoint, FlowPoint>();
  const incoming = new Set<FlowPoint>();
  for (const { source, target } of edges) {
    if (!route.includes(source) || !route.includes(target) || source === "end" || target === "start" ||
        source === target || next.has(source) || incoming.has(target)) {
      throw new Error("每个节点只允许一条入线和一条出线。请检查重复连线和环路。");
    }
    next.set(source, target);
    incoming.add(target);
  }
  const chain: FlowPoint[] = ["start"];
  while (chain.at(-1) !== "end") {
    const target = next.get(chain.at(-1)!);
    if (!target || chain.includes(target)) throw new Error("请把流程从开始连续连到结束，避免断线和环路。");
    chain.push(target);
  }
  const stages = chain.slice(1, -1) as StageId[];
  if (chain.length !== edges.length + 1 || stages.filter((id) => id !== "N3").join() !== requiredStages.join() ||
      (stages.includes("N3") && stages.indexOf("N3") !== 2)) {
    throw new Error("必须保留 N1、N2、N4、N5、N6 的依赖顺序。N3 可接在 N2 与 N4 之间，也可旁路。");
  }
  return {
    stages,
    routes: chain.slice(1).map((target, index) => ({ source: chain[index], target })),
  };
}

export type MemoryStep = {
  id: StageId;
  label: string;
  status: "running" | "done" | "failed" | "skipped";
  duration_ms?: number;
  details: Record<string, unknown>;
};

export type DemoResult = {
  status: "verified" | "blocked";
  deliverable_sql: string | null;
  repair_enabled: boolean;
  result?: {
    rows: [number, number][];
    verified: boolean;
    description: string;
  };
};

type RunStart = {
  run_id: string;
  run_token: string;
  envelope_ref: string;
  model: string;
};

type RunContext = {
  runId: string;
  token: string;
  ref: string;
  onStep: (step: MemoryStep) => void;
};

const flowId = "rsi.memory-demo.sqlite.v1";
const contexts = new Map<string, RunContext>();
let loaded = false;
const loadedFlows = new Set<string>();

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/rsi-memory-api${path}`, {
    ...init,
    cache: "no-store",
    signal: AbortSignal.timeout(65000),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok || !payload) {
    throw new Error(payload?.error ?? "无法连接本地 RSI 边车。");
  }
  return payload as T;
}

async function runStage(stage: StageId, label: string, envelopeRef: string) {
  const context = contexts.get(envelopeRef);
  if (!context) throw new Error("当前流程引用没有对应的运行上下文。");
  context.onStep({ id: stage, label, status: "running", details: {} });
  try {
    const next = await request<{ envelope_ref: string; step: MemoryStep }>(
      `/runs/${context.runId}/stages/${stage}`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${context.token}`,
          "Idempotency-Key": `${context.runId}:${stage}`,
        },
        body: JSON.stringify({ envelope_ref: envelopeRef }),
      },
    );
    contexts.delete(envelopeRef);
    context.ref = next.envelope_ref;
    contexts.set(context.ref, context);
    context.onStep(next.step);
    return { envelope_ref: next.envelope_ref, result: next.step.details };
  } catch (error) {
    const message = error instanceof Error ? error.message : "本地阶段请求失败。";
    context.onStep({ id: stage, label, status: "failed", details: { message } });
    throw error;
  }
}

export const loadMy = async (graph = compileMemoryGraph(defaultMemoryEdges)) => {
  if (!loaded) {
    for (const { id, label } of memoryStages) {
      register(`${flowId}.${id}`, ({ envelope_ref }: { envelope_ref: string }) => runStage(id, label, envelope_ref));
    }
    loaded = true;
  }
  const configId = `${flowId}.${graph.stages.join("-")}`;
  if (loadedFlows.has(configId)) return configId;
  const reference = { name: "envelope_ref", type: "string", notnull: true };
  const result = { name: "result", type: "any" };
  const nodes = memoryStages.filter(({ id }) => graph.stages.includes(id)).map(({ id, label }) => {
    const code = `${flowId}.${id}`;
    return {
      id, title: label, type: "event", reference: code,
      params: [reference], results: id === "N6" ? [reference, result] : [reference],
    };
  });
  load(configId, JSON.parse(JSON.stringify({
    id: configId, title: "RSI 人工记忆单题演示", type: "flow", platform: "frontend", async: true,
    params: [reference], results: [reference, result], nodes,
    routes: graph.routes,
  })));
  loadedFlows.add(configId);
  return configId;
};

export function getMemoryDemoHealth() {
  return request<{ model: string; bundle_version: string }>("/health");
}

export async function runMemoryDemo(
  date: string,
  onStep: RunContext["onStep"],
  onStart: (model: string, runId: string) => void,
  edges: readonly FlowEdge[] = defaultMemoryEdges,
) {
  const graph = compileMemoryGraph(edges);
  const configId = await loadMy(graph);
  const start = await request<RunStart>("/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ date, stages: graph.stages }),
  });
  const context = { runId: start.run_id, token: start.run_token, ref: start.envelope_ref, onStep };
  contexts.set(context.ref, context);
  try {
    onStart(start.model, start.run_id);
    const outcome = await run(configId, { envelope_ref: start.envelope_ref });
    if (!outcome?.result) throw new Error("RSI Flow 未交付终节点结果。");
    return outcome.result as DemoResult;
  } finally {
    contexts.delete(context.ref);
  }
}
