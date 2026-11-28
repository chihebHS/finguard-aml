"use client";

import clsx from "clsx";
import { BarChart3, BellRing, FlaskConical, LayoutDashboard, Search, Upload } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/alerts", label: "Alert queue", icon: BellRing },
  { href: "/simulator", label: "Simulator", icon: FlaskConical },
  { href: "/explorer", label: "Data explorer", icon: BarChart3 },
  { href: "/accounts", label: "Accounts", icon: Search },
  { href: "/upload", label: "Import data", icon: Upload },
];

export function NavFallback() {
  return (
    <nav className="flex flex-col gap-1">
      {LINKS.map(({ href, label, icon: Icon }) => (
        <Link key={href} href={href} className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-slate-600">
          <Icon className="size-4" aria-hidden />
          {label}
        </Link>
      ))}
    </nav>
  );
}

export function Nav() {
  const pathname = usePathname();
  return (
    <nav className="flex flex-col gap-1">
      {LINKS.map(({ href, label, icon: Icon }) => {
        const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            className={clsx(
              "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
              active ? "bg-blue-50 text-blue-700" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
            )}
          >
            <Icon className="size-4" aria-hidden />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
