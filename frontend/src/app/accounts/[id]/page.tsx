import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";

import { NetworkGraph } from "@/components/network-graph";
import { Badge, Card, ErrorBox, Skeleton, Stat } from "@/components/ui";
import { ApiError, getAccount } from "@/lib/api";
import { int, shortTime, usd } from "@/lib/format";

export default function AccountPage({ params }: PageProps<"/accounts/[id]">) {
  return (
    <>
      <Link href="/accounts" className="mb-4 inline-flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-900">
        <ArrowLeft className="size-4" aria-hidden /> Account search
      </Link>
      <Suspense fallback={<Skeleton className="h-[40rem]" />}>
        <Profile params={params} />
      </Suspense>
    </>
  );
}

async function Profile({ params }: { params: PageProps<"/accounts/[id]">["params"] }) {
  const id = decodeURIComponent((await params).id);
  const p = await getAccount(id).catch((e: unknown) => (e instanceof ApiError ? e.message : String(e)));
  if (typeof p === "string") return <ErrorBox message={p} />;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-mono text-2xl font-semibold tracking-tight">{p.account_id}</h1>
        {p.laundering_payments > 0 && <Badge status="alert">{p.laundering_payments} laundering-labelled payments</Badge>}
        {p.typologies.map((t) => (
          <Badge key={t} status="sar_filed">{t}</Badge>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Stat label="Sent" value={usd(p.out_usd)} hint={`${int(p.out_payments)} payments`} />
        <Stat label="Received" value={usd(p.in_usd)} hint={`${int(p.in_payments)} payments`} />
        <Stat label="Counterparties" value={int(p.counterparty_count)} />
        <Stat label="Alerts" value={int(p.alerts.length)} tone={p.alerts.length ? "bad" : "default"} />
        <Stat
          label="Active"
          value={<span className="text-base">{shortTime(p.first_seen).slice(5)} → {shortTime(p.last_seen).slice(5)}</span>}
        />
      </div>
      <div className="grid gap-6 xl:grid-cols-[1.2fr_1fr]">
        <Card
          title="Money-flow network"
          subtitle="Top 24 counterparties by amount · blue = sent, green = received, red = includes laundering · click a node"
        >
          <NetworkGraph account={p.account_id} counterparties={p.counterparties} />
        </Card>
        <Card title="Alerts on this account">
          {p.alerts.length === 0 ? (
            <p className="text-sm text-slate-500">No alert raised on this account.</p>
          ) : (
            <ul className="divide-y divide-slate-100 text-sm">
              {p.alerts.map((a) => (
                <li key={a.alert_id} className="flex items-center justify-between py-2">
                  <Link href={`/alerts/${encodeURIComponent(a.alert_id)}`} className="font-medium text-blue-700 hover:underline">
                    {shortTime(a.timestamp)}
                  </Link>
                  <span className="tabular-nums text-slate-600">
                    {usd(a.amount_paid_usd)} · score {a.score.toFixed(3)} · #{a.rank}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title="Recent payments" subtitle="Last 50, in and out">
        <div className="overflow-x-auto">
          <table className="w-full text-sm tabular-nums">
            <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
              <tr className="border-b border-slate-200">
                <th className="py-2 pr-3 font-medium">Time</th>
                <th className="py-2 pr-3 font-medium">Direction</th>
                <th className="py-2 pr-3 font-medium">Counterparty</th>
                <th className="py-2 pr-3 text-right font-medium">Amount</th>
                <th className="py-2 pr-3 font-medium">Method</th>
                <th className="py-2 font-medium">Label</th>
              </tr>
            </thead>
            <tbody>
              {p.transactions.map((t) => {
                const out = t.from_account_id === p.account_id;
                const other = out ? t.to_account_id : t.from_account_id;
                return (
                  <tr key={t.tx_id} className="border-b border-slate-100 last:border-0">
                    <td className="py-1.5 pr-3 text-slate-600">{shortTime(t.timestamp)}</td>
                    <td className="py-1.5 pr-3">{other === p.account_id ? "self" : out ? "→ sent" : "← received"}</td>
                    <td className="py-1.5 pr-3 font-mono text-xs">
                      <Link href={`/accounts/${encodeURIComponent(other)}`} className="hover:underline">{other}</Link>
                    </td>
                    <td className="py-1.5 pr-3 text-right">{usd(t.amount_paid_usd)}</td>
                    <td className="py-1.5 pr-3 text-slate-600">{t.payment_format}</td>
                    <td className="py-1.5">{t.is_laundering ? <Badge status="alert">{t.typology ?? "laundering"}</Badge> : null}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
