const fs = require("fs");
const path = require("path");
const { load, register, run } = require("../../rsi-data-platform/node_horsecoder/@horsecoder/flow/dist/index.js");

const graphPath = process.env.RSI_FLOW_GRAPH_PATH
  ? path.resolve(process.env.RSI_FLOW_GRAPH_PATH)
  : path.resolve(__dirname, "../../rsi-data-platform/src/flows/query_memory_lab_graph.json");
const graph = JSON.parse(fs.readFileSync(graphPath, "utf-8"));
const defaultArms = Array.isArray(graph.arms) && graph.arms.length ? graph.arms.map((a) => a.id) : ["legacy_n3", "bm25_n3"];
const finalStageId = graph.stages[graph.stages.length - 1].id;

const base = `http://127.0.0.1:${process.env.RSI_BATCH_PORT || 8769}`;
const stageTimeoutMs = Number(process.env.RSI_BATCH_STAGE_TIMEOUT_MS || 240000);
const flowId = graph.id;
const stages = graph.stages.map((s) => s.id);
const params = graph.params;
const results = graph.results;

const nodes = graph.stages.map((stage) => {
  const reference = `${flowId}.${stage.id}`;
  register(reference, async ({ book, arm }) => {
    const address = `${base}/stage/${book}/${arm}/${stage.id}`;
    for (let attempt = 0; attempt < 4; attempt++) {
      let response;
      try {
        response = await fetch(address, { method: "POST", signal: AbortSignal.timeout(stageTimeoutMs) });
      } catch (error) {
        if (attempt === 3) throw new Error(`${book}/${arm}/${stage.id}: ${error.message}`);
      }
      if (response) {
        if (!response.ok) throw new Error(`${book}/${arm}/${stage.id} HTTP ${response.status}`);
        const value = await response.json();
        if (value.status !== "running") return { last: value };
      }
      await new Promise((resolve) => setTimeout(resolve, 800 * (attempt + 1)));
    }
    throw new Error(`${book}/${arm}/${stage.id} has no confirmed stage result.`);
  });
  return {
    id: stage.id,
    title: stage.title,
    type: "event",
    reference,
    params,
    results,
  };
});

load(flowId, {
  id: flowId,
  title: graph.title,
  type: graph.type || "flow",
  platform: graph.platform || "frontend",
  async: graph.async !== false,
  params,
  results,
  nodes,
  routes: graph.routes,
});

async function main() {
  const response = await fetch(`${base}/progress`);
  if (!response.ok) throw new Error(`Progress HTTP ${response.status}`);
  const { cases, model, bundle_version: version, arms = defaultArms } = await response.json();
  const terminal = new Set(["done", "failed", "skipped"]);
  const remaining = cases.filter((item) => arms.some((arm) => !terminal.has(item[arm]?.stages?.[finalStageId])));
  console.log(
    `[flow:${flowId}] Processing ${remaining.length} remaining of ${cases.length} cases (${arms.join(" vs ")}) with ${model} / ${version}`,
  );

  let nextIndex = 0;
  let completed = cases.length - remaining.length;
  const worker = async () => {
    while (nextIndex < remaining.length) {
      const { book_id: book } = remaining[nextIndex++];
      const outcomes = [];
      for (const arm of arms) {
        const outcome = await run(flowId, { book, arm });
        outcomes.push(`${arm}:${outcome.last.outcome ?? outcome.last.status}`);
      }
      console.log(`${++completed}/${cases.length} ${book} ${outcomes.join(" | ")}`);
    }
  };

  const count = Number(process.env.RSI_BATCH_WORKERS) || 2;
  const settled = await Promise.allSettled(Array.from({ length: count }, worker));
  for (const item of settled) {
    if (item.status === "rejected") {
      console.error(item.reason.message);
      process.exitCode = 1;
    }
  }
  if (completed !== cases.length) process.exitCode = 1;
  await fetch(`${base}/finish`, { method: "POST" });
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
