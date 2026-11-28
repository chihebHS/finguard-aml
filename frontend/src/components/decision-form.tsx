"use client";

import clsx from "clsx";
import { useActionState } from "react";

import { recordDecision, type DecisionState } from "@/app/actions";

const OPTIONS = [
  { value: "escalate", label: "Escalate", hint: "enhanced due diligence" },
  { value: "dismiss", label: "Dismiss", hint: "activity explained" },
  { value: "sar_filed", label: "File SAR", hint: "report to the FIU" },
];

export function DecisionForm({ alertId, current }: { alertId: string; current: string | null }) {
  const [state, action, pending] = useActionState<DecisionState, FormData>(recordDecision, null);
  return (
    <form action={action} className="space-y-4">
      <input type="hidden" name="alert_id" value={alertId} />
      <fieldset className="grid gap-2 sm:grid-cols-3">
        <legend className="sr-only">Outcome</legend>
        {OPTIONS.map((o) => (
          <label
            key={o.value}
            className="flex cursor-pointer flex-col rounded-lg border border-slate-200 p-3 text-sm has-[:checked]:border-blue-600 has-[:checked]:bg-blue-50"
          >
            <span className="flex items-center gap-2 font-medium text-slate-900">
              <input type="radio" name="decision" value={o.value} defaultChecked={o.value === (current ?? "escalate")} className="accent-blue-600" />
              {o.label}
            </span>
            <span className="mt-0.5 pl-5 text-xs text-slate-500">{o.hint}</span>
          </label>
        ))}
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-3">
        <input
          name="analyst"
          defaultValue="analyst-1"
          aria-label="Analyst"
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
        />
        <input
          name="comment"
          placeholder="Comment (optional)"
          aria-label="Comment"
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none sm:col-span-2"
        />
      </div>
      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={pending}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
        >
          {pending ? "Recording…" : "Record decision"}
        </button>
        {state && <p className={clsx("text-sm", state.ok ? "text-emerald-700" : "text-red-600")}>{state.message}</p>}
      </div>
    </form>
  );
}
