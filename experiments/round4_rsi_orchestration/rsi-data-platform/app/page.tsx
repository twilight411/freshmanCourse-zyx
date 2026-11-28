import { Suspense } from "react";
import Link from "next/link";
import LoginWrapper from "@/src/xpages/Login/wrapper";

export default function Login() {
  return (
    <>
      <nav className="fixed right-5 top-5 z-50 flex gap-2">
        <Link className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm hover:bg-slate-50" href="/visual-editor">
          编排组件演示
        </Link>
        <Link className="rounded-md bg-slate-900 px-3 py-2 text-sm text-white shadow-sm hover:bg-slate-700" href="/memory-flow">
          Memory 工作流
        </Link>
        <Link className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm hover:bg-slate-50" href="/dev-examples-bird">
          BIRD 节点对照
        </Link>
        <Link className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm hover:bg-slate-50" href="/case-workflows">Spider / BIRD / BEAVER 案例工作流</Link>
        <a className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 shadow-sm hover:bg-slate-50" href="/bird-dev-replay.html">
          BIRD Dev 回放
        </a>
      </nav>
      <Suspense fallback={null}>
        <LoginWrapper />
      </Suspense>
    </>
  );
}
