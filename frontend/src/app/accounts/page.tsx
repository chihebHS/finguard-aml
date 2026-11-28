import Link from "next/link";
import { Suspense } from "react";

import { Card, ErrorBox, PageHeader, Skeleton } from "@/components/ui";
import { ApiError, searchAccounts } from "@/lib/api";
import { shortTime } from "@/lib/format";

export default function AccountsPage({ searchParams }: PageProps<"/accounts">) {
  return (
    <>
      <PageHeader title="Account search" subtitle="Find an account by number or bank:account and open its money-flow profile" />
      <Suspense fallback={<Skeleton className="h-64" />}>
        <Search searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Search({ searchParams }: { searchParams: PageProps<"/accounts">["searchParams"] }) {
  const raw = (await searchParams).q;
  const q = typeof raw === "string" ? raw.trim() : "";
  const hits =
    q.length >= 3
      ? await searchAccounts(q).catch((e: unknown) => (e instanceof ApiError ? e.message : String(e)))
      : [];
  return (
    <Card>
      <form className="mb-5 flex gap-3">
        <input
          name="q"
          defaultValue={q}
          placeholder="e.g. 808839F70 or 0023289:808839F70"
          minLength={3}
          className="w-full max-w-md rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-600 focus:outline-none"
        />
        <button type="submit" className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700">
          Search
        </button>
      </form>
      {typeof hits === "string" ? (
        <ErrorBox message={hits} />
      ) : q && hits.length === 0 ? (
        <p className="text-sm text-slate-500">No account matches &ldquo;{q}&rdquo;.</p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {hits.map((h) => (
            <li key={h.account_id} className="flex items-center justify-between py-2.5 text-sm">
              <Link href={`/accounts/${encodeURIComponent(h.account_id)}`} className="font-mono font-medium text-blue-700 hover:underline">
                {h.account_id}
              </Link>
              <span className="text-xs text-slate-500">
                bank {h.bank_id} · active {shortTime(h.first_seen_at)} → {shortTime(h.last_seen_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {!q && (
        <p className="text-sm text-slate-500">
          Tip: open an alert and click the sender, or search 3+ characters of an account number.
        </p>
      )}
    </Card>
  );
}
