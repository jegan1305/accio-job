"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { MessageSquare, Store, Package, User, ShieldCheck, LogOut } from "lucide-react";
import { useAuth } from "@/lib/auth-context";

export function AppHeader() {
  const pathname = usePathname();
  const { user, cart, setShowAuthModal, signOut } = useAuth();
  const itemCount = (cart?.items || []).reduce((sum, i) => sum + i.quantity, 0);

  const navItems = [
    { href: "/", label: "Genie Chat", icon: MessageSquare },
    { href: "/restaurants", label: "Restaurants", icon: Store },
    { href: "/orders", label: "Orders", icon: Package },
  ];

  return (
    <header className="sticky top-0 z-40 border-b border-gray-200 bg-white/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6">
        <Link href="/" className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-500 text-white shadow-sm">
            <ShieldCheck className="h-5 w-5" />
          </div>
          <div className="leading-tight">
            <div className="text-base font-bold tracking-tight text-gray-900">
              Twiggy <span className="text-orange-600">Genie</span>
            </div>
            <div className="text-[11px] font-medium text-gray-500">
              FoodGuard Verified Ordering
            </div>
          </div>
        </Link>

        <nav className="flex items-center gap-1">
          {navItems.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-orange-50 text-orange-700"
                    : "text-gray-600 hover:bg-gray-100 hover:text-gray-900"
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          {itemCount > 0 && (
            <span className="hidden rounded-full bg-orange-100 px-2.5 py-1 text-xs font-semibold text-orange-700 sm:inline-flex">
              Cart: {itemCount} {itemCount === 1 ? "item" : "items"} · ₹{cart?.total_amount ?? 0}
            </span>
          )}
          {user ? (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setShowAuthModal(true)}
                className="flex items-center gap-2 rounded-lg border border-gray-200 bg-gray-50 px-3 py-1.5 text-xs font-medium text-gray-800 transition hover:bg-gray-100"
                title="Switch profile"
              >
                <User className="h-3.5 w-3.5 text-orange-600" />
                <span className="max-w-[140px] truncate">{user.default_city}</span>
                <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-emerald-800">
                  {user.diet}
                </span>
                {user.allergens.length > 0 && (
                  <span className="hidden rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 md:inline">
                    No {user.allergens.join(", ")}
                  </span>
                )}
              </button>
              <button
                type="button"
                onClick={signOut}
                className="rounded-lg border border-gray-200 p-1.5 text-gray-500 transition hover:bg-gray-100 hover:text-gray-800"
                title="Sign out"
                aria-label="Sign out"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setShowAuthModal(true)}
              className="rounded-lg bg-orange-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-orange-700"
            >
              Sign In / Profile
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
