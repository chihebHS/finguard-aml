import { ShieldCheck } from "lucide-react";
import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Suspense } from "react";

import { Nav, NavFallback } from "@/components/nav";
import { apiTarget, getHealth } from "@/lib/api";

import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "FinGuard AML console",
  description: "Transaction-monitoring analyst console: alerts, explanations, decisions and SAR copilot.",
};

async function ApiStatus() {
  const health = await getHealth().catch(() => null);
  if (!health) {
    return (
      <p className="flex items-center gap-2 text-xs text-red-600">
        <span className="size-2 rounded-full bg-red-500" />
        API unreachable
      </p>
    );
  }
  return (
    <p className="flex items-center gap-2 text-xs text-slate-600">
      <span className="size-2 rounded-full bg-emerald-500" />
      {apiTarget()} · model v{health.model_version ?? "none"}
    </p>
  );
}

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="flex min-h-full bg-slate-50 text-slate-900">
        <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-slate-200 bg-white px-4 py-6 md:flex">
          <div className="mb-8 flex items-center gap-2 px-2">
            <ShieldCheck className="size-6 text-blue-600" aria-hidden />
            <div>
              <p className="text-sm font-semibold leading-tight">FinGuard AML</p>
              <p className="text-xs text-slate-500">Analyst console</p>
            </div>
          </div>
          {/* usePathname is runtime data: stream the active state, keep a static shell */}
          <Suspense fallback={<NavFallback />}>
            <Nav />
          </Suspense>
          <div className="mt-auto rounded-lg border border-slate-200 p-3">
            <p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-slate-400">Alert API</p>
            <Suspense fallback={<p className="text-xs text-slate-400">Checking…</p>}>
              <ApiStatus />
            </Suspense>
          </div>
        </aside>
        <main className="min-w-0 flex-1 px-4 py-8 sm:px-8">{children}</main>
      </body>
    </html>
  );
}
