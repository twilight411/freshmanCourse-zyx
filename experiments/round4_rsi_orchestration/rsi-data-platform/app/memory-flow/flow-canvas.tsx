"use client";

import { type Dispatch, type PointerEvent, type SetStateAction, useRef, useState } from "react";
import { defaultMemoryEdges, type FlowEdge, type FlowPoint, memoryStages, type MemoryStep } from "@/src/flows/flows_my";
import styles from "./page.module.css";

type Point = { x: number; y: number };
export type FlowDraft = { positions: Record<FlowPoint, Point>; edges: FlowEdge[] };
type StageId = MemoryStep["id"];
const storageKey = "rsi.memory-flow.draft.v1";
const width = 1040;
const height = 250;
const nodeWidth = 108;
const nodeHeight = 66;
const points = [
  { id: "start", label: "开始" },
  ...memoryStages,
  { id: "end", label: "结束" },
] as const;
const ids: readonly FlowPoint[] = points.map(({ id }) => id);

export function defaultDraft(): FlowDraft {
  return {
    positions: Object.fromEntries(points.map(({ id }, index) => [id, { x: 17 + index * 128, y: 92 }])) as FlowDraft["positions"],
    edges: defaultMemoryEdges,
  };
}

export function readDraft(): FlowDraft {
  try {
    const draft = JSON.parse(localStorage.getItem(storageKey) ?? "null") as FlowDraft | null;
    if (draft && Array.isArray(draft.edges) && draft.edges.length <= 7 &&
        draft.edges.every((edge) => edge && ids.includes(edge.source) && ids.includes(edge.target)) &&
        ids.every((id) => {
          const p = draft.positions?.[id];
          return p && Number.isFinite(p.x) && Number.isFinite(p.y);
        })) return draft;
  } catch {
    // A missing or unreadable draft opens the default graph.
  }
  return defaultDraft();
}

type Props = {
  draft: FlowDraft;
  setDraft: Dispatch<SetStateAction<FlowDraft>>;
  selected: StageId;
  onSelect: (id: StageId) => void;
  steps: Partial<Record<StageId, MemoryStep>>;
  running: boolean;
  graphError: string;
  useMemory: boolean;
};

export function FlowCanvas({ draft, setDraft, selected, onSelect, steps, running, graphError, useMemory }: Props) {
  const [from, setFrom] = useState<FlowPoint>();
  const [edge, setEdge] = useState<FlowEdge>();
  const [notice, setNotice] = useState("");
  const drag = useRef<{ id: FlowPoint; pointer: number; x: number; y: number } | null>(null);
  const canvas = useRef<HTMLDivElement>(null);

  function startDrag(event: PointerEvent<HTMLButtonElement>, id: FlowPoint) {
    if (running || event.button !== 0) return;
    const rect = canvas.current!.getBoundingClientRect();
    drag.current = { id, pointer: event.pointerId, x: event.clientX - rect.left - draft.positions[id].x, y: event.clientY - rect.top - draft.positions[id].y };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const current = drag.current;
    if (!current || current.pointer !== event.pointerId) return;
    const rect = canvas.current!.getBoundingClientRect();
    const x = Math.min(width - nodeWidth - 12, Math.max(12, event.clientX - rect.left - current.x));
    const y = Math.min(height - nodeHeight - 12, Math.max(12, event.clientY - rect.top - current.y));
    setDraft((old) => ({ ...old, positions: { ...old.positions, [current.id]: { x, y } } }));
    setNotice("");
  }

  function connect(target: FlowPoint) {
    if (!from || from === target || running) return;
    setDraft((old) => ({
      ...old,
      edges: [...old.edges.filter((line) => line.source !== from && line.target !== target), { source: from, target }],
    }));
    setFrom(undefined);
    setEdge(undefined);
    setNotice("");
  }

  function reset() {
    setDraft(defaultDraft());
    setFrom(undefined);
    setEdge(undefined);
    setNotice("已恢复默认流程，可保存为草稿。");
  }

  return <div className={styles.editor}>
    <div className={styles.editorTools}>
      <button type="button" disabled={running || !!graphError} onClick={() => {
        setDraft((old) => ({
          ...old,
          edges: useMemory
            ? [...old.edges.filter((line) => line.source !== "N2" && line.source !== "N3"), { source: "N2", target: "N4" }]
            : defaultMemoryEdges,
        }));
        setEdge(undefined);
        setFrom(undefined);
        setNotice("");
      }}>{useMemory ? "旁路 N3" : "接入 N3"}</button>
      <button type="button" disabled={running || !edge} onClick={() => {
        setDraft((old) => ({ ...old, edges: old.edges.filter((line) => line.source !== edge?.source || line.target !== edge?.target) }));
        setEdge(undefined);
        setNotice("");
      }}>删除选中连线</button>
      <button type="button" disabled={running} onClick={() => {
        try {
          localStorage.setItem(storageKey, JSON.stringify(draft));
          setNotice("已保存到当前浏览器。");
        } catch {
          setNotice("当前浏览器无法保存草稿。");
        }
      }}>保存草稿</button>
      <button type="button" disabled={running} onClick={reset}>恢复默认</button>
    </div>
    <div className={styles.canvasScroll}>
      <div ref={canvas} className={styles.canvas}>
        <svg width={width} height={height} className={styles.wires} aria-label="流程连线">
          <defs><marker id="rsi-flow-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3" orient="auto"><path d="M0 0 L6 3 L0 6" fill="#6682a4" /></marker></defs>
          {draft.edges.map((line) => {
            const a = draft.positions[line.source];
            const b = draft.positions[line.target];
            const x = a.x + nodeWidth;
            const y = a.y + nodeHeight / 2;
            const endX = b.x - 5;
            const endY = b.y + nodeHeight / 2;
            const bend = Math.max(26, Math.abs(endX - x) / 2);
            const path = `M ${x} ${y} C ${x + bend} ${y}, ${endX - bend} ${endY}, ${endX} ${endY}`;
            const active = edge?.source === line.source && edge.target === line.target;
            return <g key={line.source + line.target}>
              <path d={path} stroke={active ? "#2259c5" : "#6682a4"} strokeWidth={active ? 3 : 2} fill="none" markerEnd="url(#rsi-flow-arrow)" />
              <path d={path} stroke="transparent" strokeWidth="16" fill="none" className={styles.wireHit}
                role="button" tabIndex={running ? -1 : 0} aria-label={`选中 ${line.source} 到 ${line.target} 的连线`}
                onClick={() => { if (!running) { setEdge(line); setFrom(undefined); } }}
                onKeyDown={(event) => { if (!running && (event.key === "Enter" || event.key === " ")) { event.preventDefault(); setEdge(line); setFrom(undefined); } }} />
            </g>;
          })}
        </svg>
        {points.map(({ id, label }) => {
          const p = draft.positions[id];
          const isStage = id !== "start" && id !== "end";
          const status = isStage ? steps[id]?.status : undefined;
          const bypassed = id === "N3" && !useMemory && !graphError;
          return <div key={id} data-node={id} data-status={status} data-bypassed={bypassed}
            className={`${styles.canvasNode} ${id === selected ? styles.selectedCanvas : ""}`}
            style={{ left: p.x, top: p.y }}>
            {id !== "start" && <button type="button" className={styles.inPort} disabled={!from || from === id || running}
              aria-label={`连到 ${id}`} onClick={() => connect(id)} />}
            <button type="button" className={styles.moveHandle} aria-label={`${id} ${label}`}
              onPointerDown={(event) => startDrag(event, id)} onPointerMove={move}
              onLostPointerCapture={() => { drag.current = null; }}
              onClick={() => { if (isStage) onSelect(id); }}>
              <span>{isStage ? id : "•"} {bypassed ? "· 已旁路" : status === "done" ? "· ✓" : status === "failed" ? "· 失败" : status === "running" ? "· 运行中" : ""}</span>
              <strong>{label}</strong>
            </button>
            {id !== "end" && <button type="button" className={styles.outPort} disabled={running}
              aria-label={`从 ${id} 连出`} aria-pressed={from === id} onClick={() => {
                setFrom(from === id ? undefined : id);
                setEdge(undefined);
              }} />}
          </div>;
        })}
      </div>
    </div>
    <p className={graphError ? styles.graphError : styles.graphHint} role="status">
      {graphError || (from ? `已选 ${from} 的出线，请点击目标节点左侧端口。` : notice || "点击右侧端口，再点目标节点左侧端口连线。点击连线可选中删除。")}
    </p>
  </div>;
}
