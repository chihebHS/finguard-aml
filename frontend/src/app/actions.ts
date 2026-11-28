"use server";

import { revalidatePath } from "next/cache";

import { ApiError, postDecision, postSarDraft, postSimulation, postUpload } from "@/lib/api";
import type { SarResult, SimulationResult, UploadReport } from "@/lib/types";

export type DecisionState = { ok: boolean; message: string } | null;
export type SarState = { result?: SarResult; error?: string } | null;

const DECISIONS = new Set(["escalate", "dismiss", "sar_filed"]);

export async function recordDecision(_prev: DecisionState, formData: FormData): Promise<DecisionState> {
  const alertId = String(formData.get("alert_id") ?? "");
  const decision = String(formData.get("decision") ?? "");
  const analyst = String(formData.get("analyst") ?? "").trim();
  const comment = String(formData.get("comment") ?? "").trim();
  // Server Actions are reachable by direct POST: validate every input here.
  if (!alertId.startsWith("ALT-") || !DECISIONS.has(decision) || analyst.length < 2) {
    return { ok: false, message: "Invalid decision: pick an outcome and an analyst name." };
  }
  try {
    await postDecision(alertId, { decision, analyst, comment: comment || null });
  } catch (err) {
    return { ok: false, message: err instanceof ApiError ? err.message : "Decision failed." };
  }
  revalidatePath(`/alerts/${encodeURIComponent(alertId)}`);
  return { ok: true, message: "Decision recorded in the audit trail." };
}

export async function draftSar(_prev: SarState, formData: FormData): Promise<SarState> {
  const alertId = String(formData.get("alert_id") ?? "");
  if (!alertId.startsWith("ALT-")) return { error: "Invalid alert id." };
  try {
    return { result: await postSarDraft(alertId) };
  } catch (err) {
    return { error: err instanceof ApiError ? err.message : "Drafting failed." };
  }
}

export type SimState = { result?: SimulationResult; error?: string } | null;
export type UploadState = { report?: UploadReport; error?: string; committed?: boolean } | null;

const num = (v: FormDataEntryValue | null) => (v === null || v === "" ? null : Number(v));

export async function runSimulation(_prev: SimState, formData: FormData): Promise<SimState> {
  const amount = num(formData.get("amount_usd"));
  if (!amount || amount <= 0) return { error: "Enter a positive amount." };
  const firstPayment = formData.get("first_payment_to_receiver") === "on";
  const body = {
    amount_usd: amount,
    payment_format: String(formData.get("payment_format")),
    payment_currency: String(formData.get("payment_currency")),
    receiving_currency: String(formData.get("receiving_currency")),
    hour: num(formData.get("hour")) ?? 12,
    first_payment_to_receiver: firstPayment,
    prior_payments: firstPayment ? 0 : (num(formData.get("prior_payments")) ?? 1),
    receiver_paid_sender_before: formData.get("receiver_paid_sender_before") === "on",
    minutes_since_last_payment: num(formData.get("minutes_since_last_payment")),
    sender_payments_24h: num(formData.get("sender_payments_24h")) ?? 0,
    sender_new_receivers_24h: num(formData.get("sender_new_receivers_24h")) ?? 0,
    sender_received_usd_24h: num(formData.get("sender_received_usd_24h")) ?? 0,
    sender_avg_payment_usd: num(formData.get("sender_avg_payment_usd")),
    receiver_new_senders_24h: num(formData.get("receiver_new_senders_24h")) ?? 0,
  };
  try {
    return { result: await postSimulation(body) };
  } catch (err) {
    return { error: err instanceof ApiError ? err.message : "Simulation failed." };
  }
}

export async function uploadFile(_prev: UploadState, formData: FormData): Promise<UploadState> {
  const file = formData.get("file");
  const commit = formData.get("intent") === "commit";
  if (!(file instanceof File) || file.size === 0) return { error: "Choose a CSV file first." };
  if (!file.name.toLowerCase().endsWith(".csv")) return { error: "Only .csv files are accepted." };
  try {
    const report = await postUpload(file, commit);
    return { report, committed: commit && Boolean(report.ingestion) };
  } catch (err) {
    return { error: err instanceof ApiError ? err.message : "Upload failed." };
  }
}
