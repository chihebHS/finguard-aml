import { Suspense } from "react";

import { ExploreChart } from "@/components/explore-chart";
import { Card, ErrorBox, PageHeader, Skeleton } from "@/components/ui";
import { ApiError, getExplore, getExploreOptions } from "@/lib/api";
import { formatMetric } from "@/lib/format";

const FORMATS = ["", "ACH", "Wire", "Cheque", "Credit Card", "Cash", "Bitcoin", "Reinvestment"];
const select = "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm";
type Chart = "bar" | "line" | "table";

export default function ExplorerPage({ searchParams }: PageProps<"/explorer">) {
  return (
    <>
      <PageHeader title="Data explorer" subtitle="Pick a metric, a breakdown and filters over the Silver transactions" />
      <Suspense fallback={<Skeleton className="h-[34rem]" />}>
        <Explorer searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Explorer({ searchParams }: { searchParams: PageProps<"/explorer">["searchParams"] }) {
  const p = await searchParams;
  const str = (k: string, d = "") => (typeof p[k] === "string" ? (p[k] as string) : d);
  const metric = str("metric", "laundering_rate");
  const by = str("by", "payment_format");
  const requested = str("chart");
  const chart: Chart = ["bar", "line", "table"].includes(requested)
    ? (requested as Chart)
    : by === "day" || by === "hour"
      ? "line"
      : "bar";
  const filters = { date_from: str("from"), date_to: str("to"), payment_format: str("format") };
  const loaded = await Promise.all([getExploreOptions(), getExplore({ metric, by, ...filters })]).catch(
    (err: unknown) => (err instanceof ApiError ? err.message : String(err)),
  );
  if (typeof loaded === "string") return <ErrorBox message={loaded} />;
  const [options, data] = loaded;
  const top = data.rows.reduce((a, b) => (b.value > a.value ? b : a), data.rows[0]);

  return (
    <div className="space-y-6">
      <Card>
        <form className="grid gap-4 sm:grid-cols-2 lg:grid-cols-6">
          <label className="text-sm lg:col-span-2">
            <span className="mb-1 block text-xs font-medium text-slate-500">Metric</span>
            <select name="metric" defaultValue={metric} className={select}>
              {options.metrics.map((m) => (
                <option key={m.id} value={m.id}>{m.label}</option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-500">Break down by</span>
            <select name="by" defaultValue={by} className={select}>
              {options.dimensions.map((d) => (
                <option key={d.id} value={d.id}>{d.label}</option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-500">Chart</span>
            <select name="chart" defaultValue={chart} className={select}>
              <option value="bar">Bars</option>
              <option value="line">Line</option>
              <option value="table">Table</option>
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-500">Payment method</span>
            <select name="format" defaultValue={filters.payment_format} className={select}>
              {FORMATS.map((f) => (
                <option key={f} value={f}>{f || "All"}</option>
              ))}
            </select>
          </label>
          <div className="flex items-end">
            <button type="submit" className="w-full rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700">
              Apply
            </button>
          </div>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-500">From</span>
            <input type="date" name="from" defaultValue={filters.date_from} min="2022-09-01" max="2022-09-18" className={select} />
          </label>
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-500">To</span>
            <input type="date" name="to" defaultValue={filters.date_to} min="2022-09-01" max="2022-09-18" className={select} />
          </label>
        </form>
      </Card>
      <Card
        title={`${data.metric_label} by ${data.by_label.toLowerCase()}`}
        subtitle={top ? `Highest: ${top.key} (${formatMetric(data.metric, top.value)}) · ${data.rows.length} groups` : "No data"}
      >
        {data.rows.length ? (
          <ExploreChart data={data} chart={chart} />
        ) : (
          <p className="text-sm text-slate-500">No transaction matches these filters.</p>
        )}
      </Card>
    </div>
  );
}
