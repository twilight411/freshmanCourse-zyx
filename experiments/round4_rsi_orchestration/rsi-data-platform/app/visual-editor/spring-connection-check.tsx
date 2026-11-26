"use client";

import { useState } from "react";

type BirdSummary = {
  dataset: string;
  database: string;
  schoolRecords: number;
  counties: number;
};

export default function SpringConnectionCheck() {
  const [result, setResult] = useState("");
  const [checking, setChecking] = useState(false);

  async function checkConnection() {
    setChecking(true);
    setResult("");
    try {
      const response = await fetch("/rsi-spring/bird/summary", { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);

      const summary: BirdSummary = await response.json();
      if (!summary.dataset || !summary.database ||
          !Number.isSafeInteger(summary.schoolRecords) || !Number.isSafeInteger(summary.counties)) {
        throw new Error("后端响应缺少 BIRD 统计");
      }
      setResult(`HTTP ${response.status} · ${summary.dataset} / ${summary.database} · 学校记录 ${summary.schoolRecords.toLocaleString("zh-CN")} 条 · ${summary.counties} 个县`);
    } catch (error) {
      setResult(`连接检查失败 · ${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setChecking(false);
    }
  }

  return (
    <section className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-slate-200 px-4 py-3">
      <h1 className="font-semibold">RSI 数据编排</h1>
      <button
        className="rounded bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-50"
        disabled={checking}
        onClick={() => void checkConnection()}
      >
        {checking ? "查询中…" : "从 Spring Boot 查询 BIRD"}
      </button>
      <span className="text-sm" role="status">{result}</span>
    </section>
  );
}
