"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { featureLabel, fmtValue } from "@/lib/format";
import type { MonitoringDay, Reason } from "@/lib/types";

const COLORS = { ok: "#059669", watch: "#d97706", alert: "#dc2626" } as const;
const day = (d: string) => d.slice(5);

export function TailRateChart({ data }: { data: MonitoringDay[] }) {
  const rows = data.map((d) => ({ day: day(d.tx_date), value: +(d.tail_rate * 100).toFixed(2), status: d.status }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={rows} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke="#e2e8f0" />
        <XAxis dataKey="day" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
        <YAxis unit=" %" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
        <Tooltip formatter={(v) => [`${v} %`, "scores above ref. p99.5"]} cursor={{ fill: "#f1f5f9" }} />
        <ReferenceLine y={0.5} stroke="#64748b" strokeDasharray="4 4" label={{ value: "expected 0.5 %", position: "insideTopLeft", fontSize: 11, fill: "#64748b" }} />
        <Bar dataKey="value" radius={[4, 4, 0, 0]}>
          {rows.map((r) => (
            <Cell key={r.day} fill={COLORS[r.status]} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function PrecisionChart({ data }: { data: MonitoringDay[] }) {
  const rows = data.map((d) => ({
    day: day(d.tx_date),
    precision: d.alert_precision == null ? null : +(d.alert_precision * 100).toFixed(1),
  }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={rows} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke="#e2e8f0" />
        <XAxis dataKey="day" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
        <YAxis unit=" %" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
        <Tooltip formatter={(v) => [`${v} %`, "alert precision"]} />
        <Line type="monotone" dataKey="precision" stroke="#2563eb" strokeWidth={2.5} dot={{ r: 3.5 }} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function ReasonsChart({ reasons }: { reasons: Reason[] }) {
  const rows = reasons.map((r) => ({
    label: `${featureLabel(r.feature)} = ${fmtValue(r.value)}`,
    contribution: r.contribution,
  }));
  return (
    <ResponsiveContainer width="100%" height={56 + rows.length * 44}>
      <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 4 }}>
        <CartesianGrid horizontal={false} stroke="#e2e8f0" />
        <XAxis type="number" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
        <YAxis type="category" dataKey="label" width={250} tick={{ fontSize: 12, fill: "#334155" }} tickLine={false} axisLine={false} />
        <Tooltip formatter={(v) => [v, "SHAP contribution (log-odds)"]} cursor={{ fill: "#f1f5f9" }} />
        <Bar dataKey="contribution" fill="#dc2626" radius={[0, 4, 4, 0]} barSize={22} />
      </BarChart>
    </ResponsiveContainer>
  );
}
