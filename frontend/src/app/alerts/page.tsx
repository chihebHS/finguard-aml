import Link from "next/link";
import { Suspense } from "react";

import { Badge, Card, ErrorBox, PageHeader, Skeleton } from "@/components/ui";
import { ApiError, getAlerts, getMonitoring } from "@/lib/api";
import { decisionLabel, featureLabel, shortTime, usd } from "@/lib/format";

export default function AlertsPage({ searchParams }: PageProps<"/alerts">) {
  return (
    <>
      <PageHeader title="Alert queue" subtitle="Top 0.5 % of each day's transactions, ranked by risk score" />
      <Suspense fallback={<Skeleton className="h-[32rem]" />}>
        <AlertQueue searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function AlertQueue({ searchParams }: { searchParams: PageProps<"/alerts">["searchParams"] }) {
  const params = await searchParams;
  const openOnly = params.open === "1";
  const monitoring = await getMonitoring().catch((err: unknown) =>
    err instanceof ApiError ? err.message : String(err),
  );
  if (typeof monitoring === "string") return <ErrorBox message={monitoring} />;
  const days = monitoring.map((d) => d.tx_date);
  if (days.length === 0) return <ErrorBox message="No scored day yet." />;
  const requested = typeof params.date === "string" ? params.date : undefined;
  const day = requested && days.includes(requested) ? requested : days[Math.max(days.length - 2, 0)];
  const alerts = await getAlerts(day, 100, openOnly);

  return (
    <Card>
      <form className="mb-5 flex flex-wrap items-end gap-4">
        <label className="text-sm">
          <span className="mb-1 block text-xs font-medium text-slate-500">Business day</span>
          <select name="date" defaultValue={day} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm">
            {days.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 pb-2 text-sm text-slate-700">
          <input type="checkbox" name="open" value="1" defaultChecked={openOnly} className="accent-blue-600" />
          Open alerts only
        </label>
        <button type="submit" className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700">
          Show
        </button>
        <p className="ml-auto pb-2 text-sm text-slate-500">{alerts.length} alerts</p>
      </form>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr className="border-b border-slate-200">
              <th className="py-2 pr-3 font-medium">#</th>
              <th className="py-2 pr-3 font-medium">Alert</th>
              <th className="py-2 pr-3 font-medium">Time</th>
              <th className="py-2 pr-3 text-right font-medium">Amount</th>
              <th className="py-2 pr-3 font-medium">Method</th>
              <th className="py-2 pr-3 font-medium">Score</th>
              <th className="py-2 pr-3 font-medium">Top reason</th>
              <th className="py-2 font-medium">Decision</th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {alerts.map((a) => (
              <tr key={a.alert_id} className="border-b border-slate-100 last:border-0 hover:bg-slate-50">
                <td className="py-2.5 pr-3 text-slate-500">{a.rank}</td>
                <td className="py-2.5 pr-3">
                  <Link href={`/alerts/${encodeURIComponent(a.alert_id)}`} className="font-medium text-blue-700 hover:underline">
                    {a.alert_id.replace("ALT-", "")}
                  </Link>
                </td>
                <td className="py-2.5 pr-3 text-slate-600">{shortTime(a.timestamp).slice(11)}</td>
                <td className="py-2.5 pr-3 text-right font-medium">{usd(a.amount_paid_usd)}</td>
                <td className="py-2.5 pr-3 text-slate-600">{a.payment_format}</td>
                <td className="py-2.5 pr-3">
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-200">
                      <div className="h-full rounded-full bg-red-500" style={{ width: `${Math.round(a.score * 100)}%` }} />
                    </div>
                    <span className="text-xs text-slate-600">{a.score.toFixed(3)}</span>
                  </div>
                </td>
                <td className="py-2.5 pr-3 text-slate-600">{a.reasons[0] ? featureLabel(a.reasons[0].feature) : "–"}</td>
                <td className="py-2.5">
                  <Badge status={a.decision ?? "open"}>{a.decision ? decisionLabel[a.decision] : "Open"}</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
