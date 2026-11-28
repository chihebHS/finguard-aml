import Link from "next/link";

import { usd } from "@/lib/format";
import type { Counterparty } from "@/lib/types";

// Radial money-flow graph: the account in the centre, counterparties around it.
// Edge width ~ amount; red = flows that include laundering-labelled payments.
export function NetworkGraph({ account, counterparties }: { account: string; counterparties: Counterparty[] }) {
  const size = 520;
  const c = size / 2;
  const radius = 200;
  const max = Math.max(...counterparties.map((p) => p.usd), 1);
  const nodes = counterparties.map((p, i) => {
    const angle = (2 * Math.PI * i) / Math.max(counterparties.length, 1) - Math.PI / 2;
    return { ...p, x: c + radius * Math.cos(angle), y: c + radius * Math.sin(angle) };
  });
  return (
    <svg viewBox={`0 0 ${size} ${size}`} className="mx-auto w-full max-w-xl" role="img" aria-label={`Money flows of ${account}`}>
      <defs>
        {["out", "in"].map((d) => (
          <marker key={d} id={`arrow-${d}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#94a3b8" />
          </marker>
        ))}
      </defs>
      {nodes.map((n) => {
        const out = n.direction === "out";
        const [x1, y1, x2, y2] = out ? [c, c, n.x, n.y] : [n.x, n.y, c, c];
        const shrink = 0.88;
        return (
          <line
            key={`${n.counterparty}-${n.direction}`}
            x1={x1 + (x2 - x1) * (1 - shrink)}
            y1={y1 + (y2 - y1) * (1 - shrink)}
            x2={x1 + (x2 - x1) * shrink}
            y2={y1 + (y2 - y1) * shrink}
            stroke={n.laundering ? "#dc2626" : out ? "#2563eb" : "#059669"}
            strokeOpacity={0.75}
            strokeWidth={1.5 + 6 * Math.sqrt(n.usd / max)}
            markerEnd={`url(#arrow-${n.direction})`}
          >
            <title>{`${out ? "to" : "from"} ${n.counterparty}: ${n.payments} payments, ${usd(n.usd)}`}</title>
          </line>
        );
      })}
      {nodes.map((n) => (
        <Link key={`node-${n.counterparty}-${n.direction}`} href={`/accounts/${encodeURIComponent(n.counterparty)}`}>
          <circle cx={n.x} cy={n.y} r={9} fill="white" stroke={n.laundering ? "#dc2626" : "#94a3b8"} strokeWidth={2} />
          <text x={n.x} y={n.y + (n.y > c ? 24 : -15)} textAnchor="middle" className="fill-slate-600 text-[10px]">
            {n.counterparty.length > 16 ? `${n.counterparty.slice(0, 15)}…` : n.counterparty}
          </text>
          <title>{n.counterparty}</title>
        </Link>
      ))}
      <circle cx={c} cy={c} r={30} fill="#0f172a" />
      <text x={c} y={c + 4} textAnchor="middle" className="fill-white text-[10px] font-semibold">account</text>
    </svg>
  );
}
