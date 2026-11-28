import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { ReasonsChart } from "@/components/charts";
import { DecisionForm } from "@/components/decision-form";
import { SarPanel } from "@/components/sar-panel";
import { Badge, Card, ErrorBox, Skeleton, Stat } from "@/components/ui";
import { ApiError, getAlert } from "@/lib/api";
import { decisionLabel, shortTime, usd } from "@/lib/format";

export default function AlertPage({ params }: PageProps<"/alerts/[id]">) {
  return (
    <>
      <Link href="/alerts" className="mb-4 inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-900">
        <ArrowLeft className="size-4" aria-hidden /> Alert queue
      </Link>
      <Suspense fallback={<Skeleton className="h-[40rem]" />}>
        <Investigation params={params} />
      </Suspense>
    </>
  );
}

async function Investigation({ params }: { params: PageProps<"/alerts/[id]">["params"] }) {
  const id = decodeURIComponent((await params).id);
  const a = await getAlert(id).catch((err: unknown) =>
    err instanceof ApiError ? err.message : String(err),
  );
  if (typeof a === "string") return <ErrorBox message={a} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">Alert investigation</h1>
        <Badge status={a.decision ?? "open"}>{a.decision ? decisionLabel[a.decision] : "Open"}</Badge>
        <span className="font-mono text-xs text-slate-500">{a.alert_id}</span>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Amount" value={usd(a.amount_paid_usd)} hint={`${a.payment_format} · ${a.payment_currency} → ${a.receiving_currency}`} />
        <Stat label="Risk score" value={a.score.toFixed(3)} hint={`rank ${a.rank} of ${a.tx_date}`} tone="bad" />
        <Stat label="Sender" value={<Link href={`/accounts/${encodeURIComponent(a.from_account_id)}`} className="text-base text-blue-700 hover:underline">{a.from_account_id}</Link>} hint={shortTime(a.timestamp)} />
        <Stat label="Receiver" value={<Link href={`/accounts/${encodeURIComponent(a.to_account_id)}`} className="text-base text-blue-700 hover:underline">{a.to_account_id}</Link>} hint={`model v${a.model_version}`} />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Why this alert" subtitle="Exact TreeSHAP contributions of the top features (log-odds)">
          <ReasonsChart reasons={a.reasons} />
        </Card>
        <Card title="Sender's previous payments" subtitle="Most recent first">
          {a.sender_history.length === 0 ? (
            <p className="text-sm text-slate-500">No earlier payment: first activity of this sender.</p>
          ) : (
            <table className="w-full text-sm tabular-nums">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr className="border-b border-slate-200">
                  <th className="py-1.5 pr-3 font-medium">Time</th>
                  <th className="py-1.5 pr-3 font-medium">Receiver</th>
                  <th className="py-1.5 pr-3 text-right font-medium">Amount</th>
                  <th className="py-1.5 font-medium">Method</th>
                </tr>
              </thead>
              <tbody>
                {a.sender_history.map((h) => (
                  <tr key={h.tx_id} className="border-b border-slate-100 last:border-0">
                    <td className="py-1.5 pr-3 text-slate-600">{shortTime(h.timestamp)}</td>
                    <td className="py-1.5 pr-3 font-mono text-xs">{h.to_account_id}</td>
                    <td className="py-1.5 pr-3 text-right">{usd(h.amount_paid_usd)}</td>
                    <td className="py-1.5 text-slate-600">{h.payment_format}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>

      <Card title="Decision" subtitle="Recorded in the audit trail (gold/alert_decisions) and used as future labels">
        <DecisionForm alertId={a.alert_id} current={a.decision} />
      </Card>

      <Card title="SAR copilot" subtitle="LangGraph · retrieval over AML guidance · deterministic validator">
        <SarPanel alertId={a.alert_id} />
      </Card>
    </div>
  );
}
