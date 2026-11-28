import Link from "next/link";
import { Suspense } from "react";

import { PrecisionChart, TailRateChart } from "@/components/charts";
import { Badge, Card, ErrorBox, PageHeader, Skeleton, Stat } from "@/components/ui";
import { ApiError, getModel, getMonitoring } from "@/lib/api";
import { int, pct } from "@/lib/format";

export default function DashboardPage() {
  return (
    <>
      <PageHeader
        title="Monitoring dashboard"
        subtitle="Daily scoring with a 0.5 % alert budget · score drift (PSI, tail rate) · alert outcomes"
      />
      <Suspense fallback={<DashboardSkeleton />}>
        <Dashboard />
      </Suspense>
    </>
  );
}

async function Dashboard() {
  const loaded = await Promise.all([getMonitoring(), getModel().catch(() => null)]).catch(
    (err: unknown) => (err instanceof ApiError ? err.message : String(err)),
  );
  if (typeof loaded === "string") return <ErrorBox message={loaded} />;
  const [days, model] = loaded;
  if (days.length === 0) {
    return <ErrorBox message="No monitoring report yet: run `finguard score` then `finguard monitor`." />;
  }
  const last = days[days.length - 1];
  const alertDays = days.filter((d) => d.status === "alert").length;
  const prAuc = model?.metrics.test_pr_auc;
  const baseline = model?.metrics.baseline_test_pr_auc;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Stat label="Transactions" value={int(last.transactions)} hint={`last day · ${last.tx_date}`} />
        <Stat label="Alerts" value={int(last.alerts)} hint="0.5 % daily budget" />
        <Stat label="Alert precision" value={pct(last.alert_precision)} hint="analyst outcomes" />
        <Stat
          label="Model PR-AUC"
          value={prAuc != null ? prAuc.toFixed(3) : "n/a"}
          hint={baseline != null ? `rules baseline ${baseline.toFixed(3)}` : undefined}
          tone="good"
        />
        <Stat label="Days on alert" value={alertDays} hint="score drift detected" tone={alertDays ? "bad" : "default"} />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Score drift" subtitle="Share of scores above the reference 99.5th percentile (0.5 % expected)">
          <TailRateChart data={days} />
        </Card>
        <Card title="Alert precision" subtitle="Share of alerts confirmed as laundering">
          <PrecisionChart data={days} />
        </Card>
      </div>

      <Card title="Daily status">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
              <tr className="border-b border-slate-200">
                <th className="py-2 pr-4 font-medium">Day</th>
                <th className="py-2 pr-4 font-medium">Status</th>
                <th className="py-2 pr-4 text-right font-medium">Transactions</th>
                <th className="py-2 pr-4 text-right font-medium">Alerts</th>
                <th className="py-2 pr-4 text-right font-medium">Score PSI</th>
                <th className="py-2 pr-4 text-right font-medium">Tail rate</th>
                <th className="py-2 pr-4 text-right font-medium">Precision</th>
                <th className="py-2 font-medium">Top unexpected drift</th>
              </tr>
            </thead>
            <tbody className="tabular-nums">
              {days.map((d) => (
                <tr key={d.tx_date} className="border-b border-slate-100 last:border-0 hover:bg-slate-50">
                  <td className="py-2 pr-4">
                    <Link href={`/alerts?date=${d.tx_date}`} className="font-medium text-blue-700 hover:underline">
                      {d.tx_date}
                    </Link>
                  </td>
                  <td className="py-2 pr-4"><Badge status={d.status} /></td>
                  <td className="py-2 pr-4 text-right">{int(d.transactions)}</td>
                  <td className="py-2 pr-4 text-right">{int(d.alerts)}</td>
                  <td className="py-2 pr-4 text-right">{d.score_psi.toFixed(3)}</td>
                  <td className="py-2 pr-4 text-right">{pct(d.tail_rate, 2)}</td>
                  <td className="py-2 pr-4 text-right">{pct(d.alert_precision)}</td>
                  <td className="py-2 text-xs text-slate-500">
                    {d.top_drifted[0] ? `${d.top_drifted[0].feature} (PSI ${d.top_drifted[0].psi.toFixed(2)})` : "–"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="h-24" />)}
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Skeleton className="h-80" />
        <Skeleton className="h-80" />
      </div>
      <Skeleton className="h-72" />
    </div>
  );
}
