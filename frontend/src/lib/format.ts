const FEATURE_LABELS: Record<string, string> = {
  payment_format: "Payment method",
  is_new_edge: "First payment to this receiver",
  log_amount_usd: "Amount (log USD)",
  snd_amount_vs_mean: "Amount vs sender's usual",
  snd_min_since_prev_same_dir: "Minutes since sender's last payment",
  edge_prior_count: "Prior payments on this relationship",
  snd_mean_usd_same_dir: "Sender's average payment (USD)",
  is_cross_currency: "Currency conversion",
  snd_out_usd_72h: "Sender outflow 72h (USD)",
  snd_new_out_edges_24h: "New receivers in 24h",
  rcv_new_in_edges_72h: "New senders to receiver (72h)",
  snd_passthrough_24h: "Pass-through of funds received in 24h",
  rcv_mean_usd_same_dir: "Receiver's average inflow (USD)",
  snd_prior_events: "Sender's past events",
};

export const featureLabel = (f: string) => FEATURE_LABELS[f] ?? f.replaceAll("_", " ");

export const usd = (v: number) =>
  v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });

export const pct = (v: number | null | undefined, digits = 1) =>
  v == null ? "n/a" : `${(v * 100).toFixed(digits)} %`;

export const int = (v: number) => v.toLocaleString("en-US");

export function fmtValue(v: unknown): string {
  if (typeof v === "number") return Math.abs(v) >= 100 ? int(Math.round(v)) : String(Number(v.toFixed(2)));
  if (v === null || v === undefined) return "n/a";
  return String(v);
}

export const shortTime = (iso: string) => iso.replace("T", " ").slice(0, 16);

export const decisionLabel: Record<string, string> = {
  escalate: "Escalated",
  dismiss: "Dismissed",
  sar_filed: "SAR filed",
};

// Shared by server pages and client charts (must not live in a "use client" module).
export const isRate = (metric: string) => metric.endsWith("_rate") || metric.endsWith("_share");

export function formatMetric(metric: string, v: number): string {
  if (isRate(metric)) return `${(v * 100).toFixed(3)} %`;
  if (metric.endsWith("usd")) return v.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
  return v.toLocaleString("en-US", { maximumFractionDigits: 0 });
}
