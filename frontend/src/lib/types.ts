// Shapes returned by the FinGuard alert API (FastAPI).

export type Status = "ok" | "watch" | "alert";
export type Decision = "escalate" | "dismiss" | "sar_filed";

export interface Health {
  status: string;
  model_version: string | null;
}

export interface ModelInfo {
  name: string;
  version: string;
  run_id: string;
  features: number;
  reference_threshold: number | null;
  metrics: Record<string, number | null>;
}

export interface DriftFeature {
  feature: string;
  psi: number;
  status: Status | "stable" | "moderate" | "significant";
  expected_drift: boolean;
}

export interface MonitoringDay {
  tx_date: string;
  status: Status;
  transactions: number;
  alerts: number;
  score_psi: number;
  tail_rate: number;
  drifted_features: number;
  top_drifted: DriftFeature[];
  alert_precision: number | null;
  recall: number | null;
  features?: DriftFeature[];
}

export interface Reason {
  feature: string;
  value: string | number | boolean | null;
  contribution: number;
}

export interface Alert {
  alert_id: string;
  tx_id: string;
  tx_date: string;
  timestamp: string;
  from_account_id: string;
  to_account_id: string;
  amount_paid_usd: number;
  payment_format: string;
  payment_currency: string;
  receiving_currency: string;
  score: number;
  rank: number;
  model_version: string;
  reasons: Reason[];
  decision: Decision | null;
}

export interface HistoryRow {
  tx_id: string;
  timestamp: string;
  to_account_id: string;
  amount_paid_usd: number;
  payment_format: string;
  payment_currency: string;
}

export interface AlertDetail extends Alert {
  sender_history: HistoryRow[];
}

export interface SarDraft {
  summary: string;
  typology: string;
  narrative: string;
  indicators: { text: string; facts: string[] }[];
  recommendation: string;
  confidence: string;
}

export interface SarResult {
  alert_id: string;
  status: string;
  drafter: string;
  valid: boolean;
  issues: string[];
  attempts: number;
  draft: SarDraft | null;
  facts: string[];
  guidance: string[];
}

export interface ExploreOptions {
  metrics: { id: string; label: string }[];
  dimensions: { id: string; label: string }[];
}

export interface ExploreResult {
  metric: string;
  metric_label: string;
  by: string;
  by_label: string;
  rows: { key: string; value: number; n: number }[];
}

export interface AccountHit {
  account_id: string;
  bank_id: string;
  account_number: string;
  first_seen_at: string;
  last_seen_at: string;
}

export interface Counterparty {
  counterparty: string;
  direction: "in" | "out";
  payments: number;
  usd: number;
  laundering: boolean;
}

export interface AccountProfile {
  account_id: string;
  first_seen: string;
  last_seen: string;
  out_payments: number;
  out_usd: number;
  in_payments: number;
  in_usd: number;
  counterparty_count: number;
  laundering_payments: number;
  typologies: string[];
  counterparties: Counterparty[];
  transactions: {
    tx_id: string;
    timestamp: string;
    from_account_id: string;
    to_account_id: string;
    amount_paid_usd: number;
    payment_format: string;
    payment_currency: string;
    is_laundering: boolean;
    typology: string | null;
  }[];
  alerts: { alert_id: string; tx_date: string; timestamp: string; amount_paid_usd: number; score: number; rank: number }[];
}

export interface SimulationResult {
  score: number;
  alerted: boolean;
  alert_threshold: number;
  percentile: number;
  reference_day: string;
  reasons: Reason[];
  model_version: string;
}

export interface UploadReport {
  rows: number;
  valid: number;
  quarantined: number;
  quarantine_ratio: number;
  max_quarantine_ratio: number;
  accepted: boolean;
  contract: string;
  errors: { rule: string; rows: number }[];
  sample_quarantine: Record<string, string | number | null>[];
  period: [string, string] | null;
  laundering_rows: number;
  ingestion?: { status: string; batch_id: string; rows_valid: number; message: string };
}
