const { load, register, run } = require("../../rsi-data-platform/node_horsecoder/@horsecoder/flow/dist/index.js");

const base = `http://127.0.0.1:${process.env.RSI_BATCH_PORT || 8766}`;
const stageTimeoutMs = Number(process.env.RSI_BATCH_STAGE_TIMEOUT_MS || 90000);
const stages = ["N1", "N2", "N3", "N4", "N5", "N6"];
const values = [
  { name: "book", type: "string" },
  { name: "arm", type: "string" },
  { name: "last", type: "any" },
];
const flowId = "rsi.bird-dev.confirmed-wrong";
const nodes = stages.map((id) => {
  const reference = `${flowId}.${id}`;
  register(reference, async ({ book, arm }) => {
    const address = `${base}/stage/${book}/${arm}/${id}`;
    for (let attempt = 0; attempt < 4; attempt++) {
      let response;
      try {
        response = await fetch(address, { method: "POST", signal: AbortSignal.timeout(stageTimeoutMs) });
      } catch (error) {
        if (attempt === 3) throw new Error(`${book}/${arm}/${id}: ${error.message}`);
      }
      if (response) {
        if (!response.ok) throw new Error(`${book}/${arm}/${id} HTTP ${response.status}`);
        const value = await response.json();
        if (value.status !== "running") return { last: value };
      }
      await new Promise((resolve) => setTimeout(resolve, 800 * (attempt + 1)));
    }
    throw new Error(`${book}/${arm}/${id} has no confirmed stage result.`);
  });
  return { id, title: id, type: "event", reference, params: values.slice(0, 2), results: [values[2]] };
});
const route = ["start", ...stages, "end"];
load(flowId, {
  id: flowId, title: "BIRD Dev confirmed errors", type: "flow", platform: "frontend",
  async: true, params: values.slice(0, 2), results: [values[2]], nodes,
  routes: route.slice(1).map((target, i) => ({ source: route[i], target })),
});

async function main() {
  const response = await fetch(`${base}/progress`);
  if (!response.ok) throw new Error(`Progress HTTP ${response.status}`);
  const { cases, model, bundle_version: version, arms = ["B1", "M1"] } = await response.json();
  const terminal = new Set(["done", "failed", "skipped"]);
  const remaining = cases.filter(item => arms.some(arm => !terminal.has(item[arm]?.stages.N6)));
  console.log(`Processing ${remaining.length} remaining of ${cases.length} with ${model} / ${version}`);
  let nextIndex = 0;
  let completed = cases.length - remaining.length;
  const worker = async () => {
    while (nextIndex < remaining.length) {
      const { book_id: book } = remaining[nextIndex++];
      const outcomes = [];
      for (const arm of arms) {
        const outcome = await run(flowId, { book, arm });
        outcomes.push(outcome.last.outcome ?? outcome.last.status);
      }
      console.log(`${++completed}/${cases.length} ${book} ${outcomes.join(" -> ")}`);
    }
  };
  const count = Number(process.env.RSI_BATCH_WORKERS) || 2;
  const results = await Promise.allSettled(Array.from({ length: count }, worker));
  for (const result of results) {
    if (result.status === "rejected") {
      console.error(result.reason.message);
      process.exitCode = 1;
    }
  }
  if (completed !== cases.length) process.exitCode = 1;
  await fetch(`${base}/finish`, { method: "POST" });
}
main().catch((error) => { console.error(error.message); process.exitCode = 1; });
