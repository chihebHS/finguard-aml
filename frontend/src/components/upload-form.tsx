"use client";

import clsx from "clsx";
import { CheckCircle2, FileUp, TriangleAlert } from "lucide-react";
import { startTransition, useActionState } from "react";

import { uploadFile, type UploadState } from "@/app/actions";

export function UploadForm() {
  const [state, action, pending] = useActionState<UploadState, FormData>(uploadFile, null);
  const r = state?.report;
  return (
    <div className="space-y-6">
      <form
        // Manual dispatch keeps the chosen file after validation (React resets forms
        // submitted through `action`), so the analyst can click "Ingest" next.
        onSubmit={(e) => {
          e.preventDefault();
          const submitter = (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
          const data = new FormData(e.currentTarget);
          data.set("intent", submitter?.value ?? "validate");
          startTransition(() => action(data));
        }}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-slate-300 p-8 text-center hover:border-blue-500">
          <FileUp className="size-8 text-slate-400" aria-hidden />
          <span className="text-sm font-medium text-slate-700">Choose an AMLworld-format CSV (*_Trans.csv, up to 50 MB)</span>
          <span className="text-xs text-slate-500">Header: Timestamp, From Bank, Account, To Bank, Account, Amount Received, …</span>
          <input type="file" name="file" accept=".csv,text/csv" required className="mt-2 text-sm" />
        </label>
        <div className="flex flex-wrap gap-3">
          <button type="submit" name="intent" value="validate" disabled={pending} className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60">
            {pending ? "Checking…" : "Validate against the data contract"}
          </button>
          <button type="submit" name="intent" value="commit" disabled={pending || !r?.accepted} className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:border-blue-600 disabled:opacity-50">
            Ingest into Bronze
          </button>
        </div>
        <p className="text-xs text-slate-500">Validation writes nothing. Ingestion is idempotent (same file = no duplicate) and audited in bronze/_ingestion_log.</p>
        {state?.error && <p className="text-sm text-red-600">{state.error}</p>}
      </form>

      {r && (
        <div className="space-y-6">
          <div className={clsx("flex items-center gap-3 rounded-xl p-4", r.accepted ? "bg-emerald-50 text-emerald-800" : "bg-red-50 text-red-700")}>
            {r.accepted ? <CheckCircle2 className="size-6" /> : <TriangleAlert className="size-6" />}
            <p className="text-sm font-medium">
              {r.accepted
                ? `Accepted by ${r.contract}: ${r.quarantined} row(s) would go to quarantine.`
                : `Rejected by the circuit breaker: ${(r.quarantine_ratio * 100).toFixed(2)} % invalid rows (max ${(r.max_quarantine_ratio * 100).toFixed(0)} %).`}
            </p>
          </div>
          {state?.committed && r.ingestion && (
            <p className="rounded-xl bg-blue-50 p-4 text-sm text-blue-800">
              Ingestion <strong>{r.ingestion.status}</strong> · batch {r.ingestion.batch_id} · {r.ingestion.rows_valid.toLocaleString()} rows in Bronze {r.ingestion.message && `· ${r.ingestion.message}`}
            </p>
          )}
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            {[
              ["Rows", r.rows.toLocaleString()],
              ["Valid", r.valid.toLocaleString()],
              ["Quarantined", r.quarantined.toLocaleString()],
              ["Laundering-labelled", r.laundering_rows.toLocaleString()],
            ].map(([k, v]) => (
              <div key={k} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{k}</p>
                <p className="mt-2 text-2xl font-semibold tabular-nums">{v}</p>
              </div>
            ))}
          </div>
          {r.errors.length > 0 && (
            <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <h2 className="mb-3 text-sm font-semibold">Broken rules</h2>
              <ul className="space-y-1.5 text-sm">
                {r.errors.map((e) => (
                  <li key={e.rule} className="flex justify-between border-b border-slate-100 pb-1.5 last:border-0">
                    <code className="text-red-700">{e.rule}</code>
                    <span className="tabular-nums text-slate-600">{e.rows.toLocaleString()} rows</span>
                  </li>
                ))}
              </ul>
              <h3 className="mb-2 mt-5 text-xs font-semibold uppercase tracking-wide text-slate-500">Sample quarantined rows</h3>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <tbody>
                    {r.sample_quarantine.map((row, i) => (
                      <tr key={i} className="border-b border-slate-100 last:border-0">
                        <td className="py-1.5 pr-3 text-slate-500">line {String(row._source_seq)}</td>
                        <td className="py-1.5 pr-3 font-mono">{String(row.timestamp ?? "")}</td>
                        <td className="py-1.5 pr-3 font-mono">{String(row.from_account ?? "")}</td>
                        <td className="py-1.5 text-red-700">{String(row._errors)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
          {r.period && <p className="text-xs text-slate-500">Valid rows cover {r.period[0]} → {r.period[1]}.</p>}
        </div>
      )}
    </div>
  );
}
