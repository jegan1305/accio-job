"use client";

import React from "react";
import {
  ShoppingBag,
  Minus,
  Plus,
  Trash2,
  AlertTriangle,
  ShieldCheck,
  Loader2,
  Clock,
} from "lucide-react";
import type { Cart } from "@/lib/types";

interface CartDrawerProps {
  cart: Cart | null;
  loading: boolean;
  error: string | null;
  onDismissError: () => void;
  onUpdateQty: (dishId: string, quantity: number) => void;
  onClear: () => void;
  onPreviewOrder: () => void;
  previewLoading?: boolean;
  authenticated: boolean;
  onSignIn: () => void;
}

export function CartDrawer({
  cart,
  loading,
  error,
  onDismissError,
  onUpdateQty,
  onClear,
  onPreviewOrder,
  previewLoading,
  authenticated,
  onSignIn,
}: CartDrawerProps) {
  const items = cart?.items || [];

  return (
    <aside className="flex flex-col rounded-2xl border border-gray-200 bg-white shadow-xs">
      <div className="flex items-center justify-between border-b border-gray-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-orange-600" />
          <h3 className="text-sm font-bold text-gray-900">Live Cart</h3>
        </div>
        {items.length > 0 && (
          <button
            type="button"
            disabled={loading}
            onClick={onClear}
            className="text-xs font-medium text-gray-500 hover:text-red-600 disabled:opacity-50"
          >
            Clear
          </button>
        )}
      </div>

      <div className="flex-1 space-y-3 p-4">
        {error && (
          <div className="flex items-start justify-between gap-2 rounded-lg border border-red-200 bg-red-50 p-2.5 text-xs text-red-800">
            <span>{error}</span>
            <button
              type="button"
              onClick={onDismissError}
              className="font-bold text-red-500 hover:text-red-700"
            >
              ×
            </button>
          </div>
        )}

        {!authenticated ? (
          <div className="rounded-xl bg-gray-50 p-4 text-center">
            <p className="text-xs text-gray-600">
              Sign in with a profile to manage your FoodGuard-protected cart.
            </p>
            <button
              type="button"
              onClick={onSignIn}
              className="mt-3 rounded-lg bg-orange-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-orange-700"
            >
              Sign In
            </button>
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-gray-200 p-6 text-center text-xs text-gray-500">
            Your cart is empty. Add a FoodGuard-safe dish from chat or Restaurants.
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-gray-800">
                {cart?.restaurant_name || cart?.restaurant_id}
              </span>
              {cart?.foodguard_passed && (
                <span className="inline-flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                  <ShieldCheck className="h-3 w-3" />
                  Safe
                </span>
              )}
            </div>

            <div className="space-y-2.5">
              {items.map((item) => (
                <div
                  key={item.dish_id}
                  className="flex items-center justify-between gap-2 rounded-lg border border-gray-100 bg-gray-50/70 p-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-xs font-semibold text-gray-900">
                      {item.name}
                    </div>
                    <div className="text-[11px] text-gray-500">
                      ₹{item.unit_price} each · {item.dish_id}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={loading}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity - 1)}
                      className="flex h-6 w-6 items-center justify-center rounded border border-gray-200 bg-white text-gray-700 hover:bg-gray-100 disabled:opacity-50"
                      aria-label={`Decrease quantity of ${item.name}`}
                    >
                      {item.quantity === 1 ? (
                        <Trash2 className="h-3 w-3 text-red-500" />
                      ) : (
                        <Minus className="h-3 w-3" />
                      )}
                    </button>
                    <span className="w-5 text-center text-xs font-bold text-gray-900">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={loading || item.quantity >= 50}
                      onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                      className="flex h-6 w-6 items-center justify-center rounded border border-gray-200 bg-white text-gray-700 hover:bg-gray-100 disabled:opacity-50"
                      aria-label={`Increase quantity of ${item.name}`}
                    >
                      <Plus className="h-3 w-3" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            <div className="space-y-1.5 border-t border-gray-100 pt-3 text-xs">
              <div className="flex justify-between text-gray-600">
                <span>Subtotal</span>
                <span>₹{cart?.subtotal ?? 0}</span>
              </div>
              <div className="flex justify-between text-gray-500">
                <span>Delivery fee (configured ₹0)</span>
                <span>₹{cart?.delivery_fee ?? 0}</span>
              </div>
              <div className="flex justify-between text-gray-500">
                <span>Tax (configured 0%)</span>
                <span>₹{cart?.tax_amount ?? 0}</span>
              </div>
              <div className="flex justify-between border-t border-gray-100 pt-2 text-sm font-bold text-gray-900">
                <span>Total</span>
                <span>₹{cart?.total_amount ?? 0}</span>
              </div>
              {cart?.eta && (
                <div className="flex items-center gap-1 text-[11px] text-gray-500">
                  <Clock className="h-3 w-3" />
                  ETA {cart.eta.total_minutes} min (prep {cart.eta.prep_minutes} + travel{" "}
                  {cart.eta.travel_minutes} + buffer {cart.eta.buffer_minutes})
                </div>
              )}
            </div>

            {cart?.budget_warning && (
              <div className="flex items-start gap-1.5 rounded-lg bg-amber-50 p-2 text-[11px] text-amber-900">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{cart.budget_warning}</span>
              </div>
            )}

            {cart?.requires_high_value_reconfirm && (
              <div className="flex items-start gap-1.5 rounded-lg border border-amber-300 bg-amber-50 p-2 text-[11px] font-medium text-amber-900">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  Orders above ₹2,000 require a second explicit confirmation before placement.
                </span>
              </div>
            )}

            <button
              type="button"
              disabled={loading || previewLoading || !cart?.foodguard_passed}
              onClick={onPreviewOrder}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-orange-700 disabled:opacity-60"
            >
              {previewLoading && <Loader2 className="h-4 w-4 animate-spin" />}
              Preview Order
            </button>
          </>
        )}
      </div>
    </aside>
  );
}
