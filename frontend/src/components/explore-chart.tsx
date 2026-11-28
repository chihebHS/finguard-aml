"use client";

import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatMetric, isRate } from "@/lib/format";
import type { ExploreResult } from "@/lib/types";

export function ExploreChart({ data, chart }: { data: ExploreResult; chart: "bar" | "line" | "table" }) {
  const fmt = (v: number) => formatMetric(data.metric, v);
  const axis = (v: number) => (isRate(data.metric) ? `${(v * 100).toFixed(2)}%` : Intl.NumberFormat("en", { notation: "compact" }).format(v));
  if (chart === "table") {
    return (
      <table className="w-full text-sm tabular-nums">
        <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
          <tr className="border-b border-slate-200">
            <th className="py-2 pr-4 font-medium">{data.by_label}</th>
            <th className="py-2 pr-4 text-right font-medium">{data.metric_label}</th>
            <th className="py-2 text-right font-medium">Transactions</th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map((r) => (
            <tr key={r.key} className="border-b border-slate-100 last:border-0">
              <td className="py-1.5 pr-4">{r.key}</td>
              <td className="py-1.5 pr-4 text-right font-medium">{fmt(r.value)}</td>
              <td className="py-1.5 text-right text-slate-500">{r.n.toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  const common = { data: data.rows, margin: { top: 8, right: 16, left: 8, bottom: 8 } };
  return (
    <ResponsiveContainer width="100%" height={380}>
      {chart === "line" ? (
        <LineChart {...common}>
          <CartesianGrid vertical={false} stroke="#e2e8f0" />
          <XAxis dataKey="key" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
          <YAxis tickFormatter={axis} tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
          <Tooltip formatter={(v) => [fmt(Number(v)), data.metric_label]} />
          <Line type="monotone" dataKey="value" stroke="#2563eb" strokeWidth={2.5} dot={{ r: 3 }} />
        </LineChart>
      ) : (
        <BarChart {...common}>
          <CartesianGrid vertical={false} stroke="#e2e8f0" />
          <XAxis dataKey="key" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} interval={0} angle={data.rows.length > 10 ? -35 : 0} textAnchor={data.rows.length > 10 ? "end" : "middle"} height={data.rows.length > 10 ? 70 : 30} />
          <YAxis tickFormatter={axis} tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
          <Tooltip formatter={(v) => [fmt(Number(v)), data.metric_label]} cursor={{ fill: "#f1f5f9" }} />
          <Bar dataKey="value" fill="#2563eb" radius={[4, 4, 0, 0]} />
        </BarChart>
      )}
    </ResponsiveContainer>
  );
}
