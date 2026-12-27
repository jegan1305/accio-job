"use client";

import React, { useState } from "react";
import {
  ShieldCheck,
  ShieldAlert,
  Clock,
  Star,
  Flame,
  ChevronDown,
  ChevronUp,
  Plus,
  AlertTriangle,
} from "lucide-react";
import type { Dish } from "@/lib/types";

interface DishCardProps {
  dish: Dish;
  onAdd: (dishId: string) => void;
  disabled?: boolean;
  adding?: boolean;
}

export function DishCard({ dish, onAdd, disabled, adding }: DishCardProps) {
  const [showLens, setShowLens] = useState(false);

  const vegStyles =
    dish.veg_type === "veg"
      ? "border-emerald-600 text-emerald-700 bg-emerald-50"
      : dish.veg_type === "egg"
        ? "border-amber-600 text-amber-700 bg-amber-50"
        : "border-red-600 text-red-700 bg-red-50";

  const fgPassed = dish.trust_lens ? dish.trust_lens.foodguard.passed : true;
  const securityNotice = dish.trust_lens?.security_notice;

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-xs transition hover:border-orange-200">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-bold uppercase ${vegStyles}`}
            >
              {dish.veg_type}
            </span>
            {dish.jain_friendly && (
              <span className="rounded bg-green-100 px-1.5 py-0.5 text-[10px] font-semibold text-green-800">
                Jain
              </span>
            )}
            {fgPassed ? (
              <span className="inline-flex items-center gap-0.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                <ShieldCheck className="h-3 w-3" />
                FoodGuard Safe
              </span>
            ) : (
              <span className="inline-flex items-center gap-0.5 rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-700">
                <ShieldAlert className="h-3 w-3" />
                Blocked
              </span>
            )}
            {securityNotice && (
              <span className="inline-flex items-center gap-0.5 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                <AlertTriangle className="h-3 w-3" />
                Untrusted text sanitized
              </span>
            )}
          </div>

          <h4 className="mt-1.5 truncate text-sm font-semibold text-gray-900">
            {dish.name}{" "}
            <span className="font-mono text-[11px] font-normal text-gray-400">
              {dish.id}
            </span>
          </h4>
          <p className="text-xs text-gray-500">{dish.restaurant_name}</p>

          <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-gray-600">
            <span className="font-bold text-gray-900">₹{dish.price}</span>
            <span className="inline-flex items-center gap-1">
              <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" />
              {dish.rating.toFixed(1)}
            </span>
            <span className="inline-flex items-center gap-1">
              <Clock className="h-3.5 w-3.5 text-gray-400" />
              {dish.eta_minutes} min
            </span>
            <span className="inline-flex items-center gap-0.5" title={`Spice level ${dish.spice_level}/5`}>
              <Flame
                className={`h-3.5 w-3.5 ${
                  dish.spice_level >= 3
                    ? "text-red-500"
                    : dish.spice_level > 0
                      ? "text-orange-400"
                      : "text-gray-300"
                }`}
              />
              {dish.spice_level}/5
            </span>
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {dish.allergens.length > 0 ? (
              dish.allergens.map((a) => (
                <span
                  key={a}
                  className="rounded-full bg-orange-50 px-2 py-0.5 text-[10px] font-medium text-orange-800"
                >
                  Contains: {a}
                </span>
              ))
            ) : (
              <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] text-gray-500">
                No declared allergens
              </span>
            )}
            {dish.budget_warning && (
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-medium text-amber-900">
                Above saved budget
              </span>
            )}
          </div>
        </div>

        <div className="flex flex-col items-end gap-2">
          <div className="text-right">
            <div className="text-[10px] font-medium uppercase text-gray-400">
              SmartRank
            </div>
            <div className="text-sm font-bold text-orange-600">
              {Math.round(dish.smartrank_score)}
              <span className="text-[10px] font-normal text-gray-400">/100</span>
            </div>
          </div>

          <button
            type="button"
            disabled={disabled || adding || dish.orderable === false}
            onClick={() => onAdd(dish.id)}
            className="inline-flex items-center gap-1 rounded-lg bg-orange-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition hover:bg-orange-700 disabled:cursor-not-allowed disabled:bg-gray-300"
          >
            <Plus className="h-3.5 w-3.5" />
            {adding ? "Adding..." : "Add"}
          </button>
        </div>
      </div>

      {dish.trust_lens && (
        <div className="mt-3 border-t border-gray-100 pt-2">
          <button
            type="button"
            onClick={() => setShowLens((prev) => !prev)}
            className="flex w-full items-center justify-between text-[11px] font-semibold text-gray-600 hover:text-orange-700"
          >
            <span>TrustLens explanation & ETA formula</span>
            {showLens ? (
              <ChevronUp className="h-3.5 w-3.5" />
            ) : (
              <ChevronDown className="h-3.5 w-3.5" />
            )}
          </button>
          {showLens && (
            <div className="mt-2 space-y-2 rounded-lg bg-gray-50 p-2.5 text-[11px] text-gray-700">
              <div>
                <span className="font-semibold">SmartRank ({dish.trust_lens.smartrank.preset}):</span>{" "}
                {Object.entries(dish.trust_lens.smartrank.components)
                  .map(([k, v]) => `${k} ${v.toFixed(1)}`)
                  .join(" · ")}
              </div>
              <div>
                <span className="font-semibold">ETA breakdown:</span>{" "}
                prep {dish.trust_lens.eta.prep_minutes}m + travel{" "}
                {dish.trust_lens.eta.travel_minutes}m ({dish.trust_lens.eta.distance_km} km) +
                buffer {dish.trust_lens.eta.buffer_minutes}m ={" "}
                <strong>{dish.trust_lens.eta.total_minutes} min</strong>
              </div>
              <div>
                <span className="font-semibold">Checks passed:</span>{" "}
                {dish.trust_lens.foodguard.checks_passed.join(", ") || "none"}
              </div>
              {securityNotice && (
                <div className="rounded bg-amber-50 p-1.5 text-amber-900">
                  {securityNotice}
                </div>
              )}
              {dish.trust_lens.disclosures.map((d, idx) => (
                <div key={idx} className="text-gray-500">
                  • {d}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
