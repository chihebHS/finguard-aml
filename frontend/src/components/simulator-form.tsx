"use client";

import clsx from "clsx";
import { Gauge, ShieldAlert, ShieldCheck } from "lucide-react";
import { startTransition, useActionState } from "react";

import { runSimulation, type SimState } from "@/app/actions";
import { ReasonsChart } from "@/components/charts";

const FORMATS = ["ACH", "Wire", "Cheque", "Credit Card", "Cash", "Bitcoin", "Reinvestment"];
const CURRENCIES = ["US Dollar", "Euro", "UK Pound", "Yuan", "Yen", "Rupee", "Swiss Franc", "Bitcoin"];

const PRESETS: Record<string, Record<string, string | boolean>> = {
  "Fan-out burst": {
    amount_usd: "18000", payment_format: "ACH", hour: "21", first_payment_to_receiver: true,
    minutes_since_last_payment: "3", sender_payments_24h: "6", sender_new_receivers_24h: "4",
    sender_received_usd_24h: "38000", sender_avg_payment_usd: "2000",
  },
  "Everyday card payment": {
    amount_usd: "45", payment_format: "Credit Card", hour: "13", first_payment_to_receiver: false,
    prior_payments: "40", minutes_since_last_payment: "180", sender_payments_24h: "2",
    sender_new_receivers_24h: "0", sender_received_usd_24h: "0", sender_avg_payment_usd: "60",
  },
};

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

const input = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus:border-blue-600 focus:outline-none";

export function SimulatorForm() {
  const [state, action, pending] = useActionState<SimState, FormData>(runSimulation, null);
  const r = state?.result;

  function applyPreset(name: string) {
    const form = document.getElementById("sim-form") as HTMLFormElement | null;
    if (!form) return;
    for (const [key, value] of Object.entries(PRESETS[name])) {
      const el = form.elements.namedItem(key) as HTMLInputElement | HTMLSelectElement | null;
      if (!el) continue;
      if (el instanceof HTMLInputElement && el.type === "checkbox") el.checked = Boolean(value);
      else el.value = String(value);
    }
    form.requestSubmit();
  }

  return (
    <div className="grid gap-6 xl:grid-cols-[1.1fr_1fr]">
      <form
        id="sim-form"
        // Dispatch manually instead of `action={...}`: React resets forms after an action,
        // and the analyst needs to keep the scenario on screen to tweak it.
        onSubmit={(e) => {
          e.preventDefault();
          const data = new FormData(e.currentTarget);
          startTransition(() => action(data));
        }}
        className="space-y-6 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium uppercase tracking-wide text-slate-500">Try a scenario</span>
          {Object.keys(PRESETS).map((p) => (
            <button key={p} type="button" onClick={() => applyPreset(p)} className="rounded-full border border-slate-300 px-3 py-1 text-xs font-medium text-slate-700 hover:border-blue-600 hover:text-blue-700">
              {p}
            </button>
          ))}
        </div>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-2 text-sm font-semibold text-slate-900">Payment</legend>
          <Field label="Amount (USD)"><input name="amount_usd" type="number" min="0.01" step="0.01" defaultValue="9500" className={input} /></Field>
          <Field label="Payment method">
            <select name="payment_format" defaultValue="ACH" className={input}>{FORMATS.map((f) => <option key={f}>{f}</option>)}</select>
          </Field>
          <Field label="Paid in">
            <select name="payment_currency" defaultValue="US Dollar" className={input}>{CURRENCIES.map((c) => <option key={c}>{c}</option>)}</select>
          </Field>
          <Field label="Received in" hint="Different currency = conversion">
            <select name="receiving_currency" defaultValue="US Dollar" className={input}>{CURRENCIES.map((c) => <option key={c}>{c}</option>)}</select>
          </Field>
          <Field label="Hour of day"><input name="hour" type="number" min="0" max="23" defaultValue="12" className={input} /></Field>
        </fieldset>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-2 text-sm font-semibold text-slate-900">Relationship</legend>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" name="first_payment_to_receiver" defaultChecked className="accent-blue-600" /> First payment to this receiver
          </label>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" name="receiver_paid_sender_before" className="accent-blue-600" /> Receiver paid the sender before
          </label>
          <Field label="Prior payments to this receiver" hint="Ignored for a first payment"><input name="prior_payments" type="number" min="0" defaultValue="0" className={input} /></Field>
        </fieldset>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-2 text-sm font-semibold text-slate-900">Sender behaviour (last 24 h)</legend>
          <Field label="Minutes since previous payment" hint="Empty = first payment ever"><input name="minutes_since_last_payment" type="number" min="0" placeholder="e.g. 60" className={input} /></Field>
          <Field label="Average payment (USD)" hint="Empty = unknown history"><input name="sender_avg_payment_usd" type="number" min="0.01" step="0.01" placeholder="e.g. 500" className={input} /></Field>
          <Field label="Payments sent"><input name="sender_payments_24h" type="number" min="0" defaultValue="1" className={input} /></Field>
          <Field label="New receivers"><input name="sender_new_receivers_24h" type="number" min="0" defaultValue="0" className={input} /></Field>
          <Field label="Money received (USD)" hint="Pass-through indicator"><input name="sender_received_usd_24h" type="number" min="0" step="0.01" defaultValue="0" className={input} /></Field>
          <Field label="New senders to the receiver"><input name="receiver_new_senders_24h" type="number" min="0" defaultValue="0" className={input} /></Field>
        </fieldset>

        <button type="submit" disabled={pending} className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60">
          <Gauge className="size-4" aria-hidden /> {pending ? "Scoring…" : "Score this payment"}
        </button>
        {state?.error && <p className="text-sm text-red-600">{state.error}</p>}
      </form>

      <div className="space-y-6">
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          {!r ? (
            <p className="text-sm text-slate-500">Describe a payment and score it, or pick a scenario. Features you do not set take typical values from {`2022-09-08`}.</p>
          ) : (
            <div className="space-y-4">
              <div className={clsx("flex items-center gap-3 rounded-lg p-4", r.alerted ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700")}>
                {r.alerted ? <ShieldAlert className="size-8" /> : <ShieldCheck className="size-8" />}
                <div>
                  <p className="text-lg font-semibold">{r.alerted ? "Would be alerted" : "Would not be alerted"}</p>
                  <p className="text-sm opacity-80">Daily budget threshold on {r.reference_day}: score ≥ {r.alert_threshold.toFixed(4)}</p>
                </div>
              </div>
              <div>
                <div className="flex items-baseline justify-between">
                  <p className="text-sm font-medium text-slate-700">Risk score</p>
                  <p className="text-3xl font-semibold tabular-nums text-slate-900">{r.score.toFixed(4)}</p>
                </div>
                <div className="mt-2 h-2.5 overflow-hidden rounded-full bg-slate-200">
                  <div className={clsx("h-full rounded-full", r.alerted ? "bg-red-500" : "bg-emerald-500")} style={{ width: `${Math.max(2, r.score * 100)}%` }} />
                </div>
                <p className="mt-2 text-xs text-slate-500">Riskier than {(r.percentile * 100).toFixed(2)} % of that day&apos;s payments · model v{r.model_version}</p>
              </div>
            </div>
          )}
        </section>
        {r && r.reasons.length > 0 && (
          <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="mb-1 text-sm font-semibold text-slate-900">What drives the score</h2>
            <p className="mb-3 text-xs text-slate-500">Exact TreeSHAP contributions pushing the score up (log-odds)</p>
            <ReasonsChart reasons={r.reasons} />
          </section>
        )}
      </div>
    </div>
  );
}
