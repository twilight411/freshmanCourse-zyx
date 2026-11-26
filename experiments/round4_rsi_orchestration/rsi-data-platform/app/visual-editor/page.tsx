"use client";

import { useEffect, useRef, useState } from "react";
import SpringConnectionCheck from "./spring-connection-check";
import { compileMemoryGraph, defaultMemoryEdges, type DemoResult, type FlowEdge, type FlowPoint, memoryStages, runMemoryDemo } from "@/src/flows/flows_my";

const channel = "rsi-visual";
const viewId = "rsi-memory";
const points = [
  { id: "start", label: "开始" }, ...memoryStages, { id: "end", label: "结束" },
] as const;
type VisualLink = { id: string; fromElementId: FlowPoint; toElementId: FlowPoint; name: string; type: string; points: { x: number; y: number }[] };
type VisualView = {
  id: string;
  elements: { id: FlowPoint; x: number; y: number; name: string; type: string; color: string; select: boolean; locked: boolean }[];
  links: VisualLink[];
};

function visualLink(source: FlowPoint, target: FlowPoint): VisualLink {
  return { id: `${source}-${target}`, fromElementId: source, toElementId: target, name: "", type: "relation", points: [] };
}

function memoryView(): VisualView {
  return {
    id: viewId,
    elements: points.map(({ id, label }, index) => ({
      id, name: `${id === "start" || id === "end" ? "" : `${id} · `}${label}`,
      type: "model", color: id === "N3" ? "#457ad6" : "#41837e",
      x: 25 + (index < 4 ? index : 7 - index) * 195, y: 75 + Math.floor(index / 4) * 175,
      select: false, locked: false,
    })),
    links: defaultMemoryEdges.map(({ source, target }) => visualLink(source, target)),
  };
}

function executableEdges(view: VisualView): FlowEdge[] {
  if (view.id !== viewId || !Array.isArray(view.elements) || !Array.isArray(view.links)) {
    throw new Error("请先加载 Memory 流程。");
  }
  const available = new Set(view.elements.map(({ id }) => id));
  if (available.size !== view.elements.length || Array.from(available).some((id) => !points.some((point) => point.id === id))) {
    throw new Error("画布有未绑定的节点，请移除它们或重新加载 Memory 流程。");
  }
  const edges = view.links.map(({ fromElementId, toElementId }) => ({ source: fromElementId, target: toElementId }));
  if (edges.some(({ source, target }) => !available.has(source) || !available.has(target))) {
    throw new Error("连线指向了已删除节点。");
  }
  return compileMemoryGraph(edges).routes;
}

export default function VisualEditorPage() {
  const frame = useRef<HTMLIFrameElement>(null);
  const pending = useRef<{ id: string; resolve: (view: VisualView) => void }>(null);
  const busy = useRef(false);
  const [ready, setReady] = useState(false);
  const [view, setView] = useState<VisualView>();
  const [source, setSource] = useState<FlowPoint>("N2");
  const [target, setTarget] = useState<FlowPoint>("N3");
  const [day, setDay] = useState("2012-08-25");
  const [running, setRunning] = useState(false);
  const [message, setMessage] = useState("");
  const [result, setResult] = useState<DemoResult>();

  useEffect(() => {
    function receive(event: MessageEvent) {
      if (event.source !== frame.current?.contentWindow || event.origin !== "null" || event.data?.channel !== channel) return;
      if (event.data.type === "ready") setReady(true);
      if (event.data.type === "changed" && event.data.view?.id === viewId) setView(event.data.view);
      if (event.data.type === "snapshot" && pending.current?.id === event.data.requestId) {
        pending.current?.resolve(event.data.view);
      }
    }
    window.addEventListener("message", receive);
    frame.current?.contentWindow?.postMessage({ channel, type: "ping" }, "*");
    return () => window.removeEventListener("message", receive);
  }, []);

  function send(payload: object) {
    // The script-only sandbox gives the iframe an opaque origin.
    frame.current?.contentWindow?.postMessage({ channel, ...payload }, "*");
  }

  async function readView() {
    const id = crypto.randomUUID();
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      return await new Promise<VisualView>((resolve, reject) => {
        pending.current = { id, resolve };
        timer = setTimeout(() => reject(new Error("原画布未返回当前流程。")), 3000);
        send({ type: "read", requestId: id });
      });
    } finally {
      clearTimeout(timer);
      pending.current = null;
    }
  }

  async function changeLinks(edit: (view: VisualView) => VisualLink[]) {
    if (busy.current) return;
    busy.current = true;
    try {
      const current = await readView();
      send({ type: "load", view: { ...current, links: edit(current) } });
      setMessage("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "编辑失败。");
    } finally {
      busy.current = false;
    }
  }

  async function execute() {
    if (busy.current || !day) return;
    busy.current = true;
    setRunning(true);
    setResult(undefined);
    setMessage("正在校验当前画布…");
    try {
      const edges = executableEdges(await readView());
      const output = await runMemoryDemo(day, (step) => {
        setMessage(`${step.id} ${step.label} · ${step.status === "running" ? "运行中" : step.status === "done" ? "完成" : step.status === "failed" ? "失败" : "跳过"}`);
      }, (model) => setMessage(`已启动 · ${model}`), edges);
      setResult(output);
      setMessage(output.status === "verified" ? "运行完成，独立核对通过。" : "运行未通过校验。");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "执行失败。");
    } finally {
      busy.current = false;
      setRunning(false);
    }
  }

  const control = "rounded border border-slate-300 bg-white px-3 py-1.5 text-sm disabled:opacity-50";
  const active = view?.elements.some(({ id }) => id === source) && view.elements.some(({ id }) => id === target);
  const chosenLink = view?.links.some((link) => link.fromElementId === source && link.toElementId === target);
  return (
    <main className="flex min-h-screen flex-col bg-white text-slate-900">
      {process.env.NODE_ENV === "development" &&
        process.env.NEXT_PUBLIC_RSI_SPRING_CHECK === "1" && <SpringConnectionCheck />}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2">
        <button className={control} disabled={!ready || running} onClick={() => {
          send({ type: "load", view: memoryView() });
          setResult(undefined);
          setMessage("");
        }}>加载 Memory 流程</button>
        {view && <>
          <label className="text-sm">起点 <select className={control} value={source} disabled={running} onChange={(event) => setSource(event.target.value as FlowPoint)}>
            {points.filter(({ id }) => id !== "end").map(({ id }) => <option key={id}>{id}</option>)}
          </select></label>
          <label className="text-sm">终点 <select className={control} value={target} disabled={running} onChange={(event) => setTarget(event.target.value as FlowPoint)}>
            {points.filter(({ id }) => id !== "start").map(({ id }) => <option key={id}>{id}</option>)}
          </select></label>
          <button className={control} disabled={running || !active || source === target} onClick={() => void changeLinks((current) => [
            ...current.links.filter((link) => link.fromElementId !== source && link.toElementId !== target),
            visualLink(source, target),
          ])}>连接</button>
          <button className={control} disabled={running || !chosenLink} onClick={() => void changeLinks((current) =>
            current.links.filter((link) => link.fromElementId !== source || link.toElementId !== target),
          )}>断开</button>
          <label className="text-sm">交易日期 <input className={control} type="date" value={day} disabled={running} onChange={(event) => setDay(event.target.value)} /></label>
          <button className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50" disabled={running || !day} onClick={() => void execute()}>
            {running ? "运行中…" : "运行当前流程"}
          </button>
        </>}
        <span className="text-sm" role="status">{message}</span>
      </div>
      {result?.result && <div className="border-b border-slate-200 px-4 py-2 text-sm">
        <strong>交易笔数 {result.result.rows[0][0]} · 总实付 {result.result.rows[0][1].toFixed(2)}</strong>
        <pre className="mt-1 overflow-auto whitespace-pre-wrap">{result.deliverable_sql}</pre>
      </div>}
      <iframe
        ref={frame}
        onLoad={() => send({ type: "ping" })}
        className="block min-h-[530px] w-full flex-1 border-0"
        sandbox="allow-scripts"
        src="/rsi-visual/index.html"
        title="RSI 编排组件演示"
      />
    </main>
  );
}
