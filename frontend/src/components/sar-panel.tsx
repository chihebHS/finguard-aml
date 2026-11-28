"use client";

import { CheckCircle2, FileText, Sparkles, TriangleAlert } from "lucide-react";
import { Fragment, useActionState } from "react";

import { draftSar, type SarState } from "@/app/actions";

// Render "[F3]" fact citations (blue) and "[K:id]" guidance citations (green) as superscripts.
function Cited({ text }: { text: string }) {
  const parts = text.split(/(\[F\d+\]|\[K:[a-z0-9-]+\])/g);
  return (
    <>
      {parts.map((p, i) =>
        /^\[F\d+\]$/.test(p) ? (
          <sup key={i} className="ml-0.5 font-semibold text-blue-600">{p}</sup>
        ) : /^\[K:/.test(p) ? (
          <sup key={i} className="ml-0.5 font-semibold text-emerald-600">[{p.slice(3, -1)}]</sup>
        ) : (
          <Fragment key={i}>{p}</Fragment>
        ),
      )}
    </>
  );
}

export function SarPanel({ alertId }: { alertId: string }) {
  const [state, action, pending] = useActionState<SarState, FormData>(draftSar, null);
  const r = state?.result;
  const d = r?.draft;
  return (
    <div className="space-y-5">
      <form action={action} className="flex flex-wrap items-center gap-3">
        <input type="hidden" name="alert_id" value={alertId} />
        <button
          type="submit"
          disabled={pending}
          className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
        >
          <Sparkles className="size-4" aria-hidden />
          {pending ? "Assembling facts, retrieving guidance, drafting…" : "Draft SAR narrative"}
        </button>
        <p className="text-xs text-slate-500">
          Facts are pseudonymised before any LLM call. Drafts stay <em>pending review</em> and are never filed automatically.
        </p>
      </form>

      {state?.error && <p className="text-sm text-red-600">{state.error}</p>}

      {r && (
        <div className="space-y-5">
          <div className="grid gap-3 sm:grid-cols-4">
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-slate-500">Validator</p>
              <p className={`mt-1 flex items-center gap-1.5 text-sm font-semibold ${r.valid ? "text-emerald-700" : "text-red-600"}`}>
                {r.valid ? <CheckCircle2 className="size-4" /> : <TriangleAlert className="size-4" />}
                {r.valid ? "Validated" : "Rejected"}
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-slate-500">Typology</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">{d?.typology ?? "n/a"}</p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-slate-500">Recommendation</p>
              <p className="mt-1 text-sm font-semibold text-slate-900">{d?.recommendation.replace("_", " ") ?? "n/a"}</p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-slate-500">Drafter</p>
              <p className="mt-1 truncate text-sm font-semibold text-slate-900">{r.drafter.replace("llm:", "").split("/").pop()}</p>
            </div>
          </div>

          {r.issues.length > 0 && (
            <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">{r.issues.join(" · ")}</p>
          )}

          {d && (
            <article className="space-y-3 text-sm leading-7 text-slate-700">
              <p>
                <span className="font-semibold text-slate-900">Summary. </span>
                <Cited text={d.summary} />
              </p>
              <p><Cited text={d.narrative} /></p>
              <div>
                <p className="font-semibold text-slate-900">Indicators</p>
                <ul className="mt-1 list-disc space-y-1 pl-5">
                  {d.indicators.map((i) => (
                    <li key={i.text}>
                      {i.text} <sup className="font-semibold text-blue-600">{i.facts.join(", ")}</sup>
                    </li>
                  ))}
                </ul>
              </div>
            </article>
          )}

          <details className="rounded-lg border border-slate-200 p-3 text-sm">
            <summary className="flex cursor-pointer items-center gap-2 font-medium text-slate-700">
              <FileText className="size-4" aria-hidden /> Fact sheet given to the drafter ({r.facts.length} facts)
            </summary>
            <ol className="mt-3 space-y-1.5 text-slate-600">
              {r.facts.map((f, i) => (
                <li key={i}>
                  <span className="mr-2 font-mono text-xs text-blue-600">F{i + 1}</span>
                  {f}
                </li>
              ))}
            </ol>
            <p className="mt-3 text-xs text-slate-500">Guidance retrieved: {r.guidance.join(", ")} · attempts: {r.attempts}</p>
          </details>
        </div>
      )}
    </div>
  );
}
