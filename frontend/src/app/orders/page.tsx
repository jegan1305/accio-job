"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Package,
  Loader2,
  ShieldCheck,
  XCircle,
  FastForward,
  RefreshCw,
} from "lucide-react";
import {
  APIError,
  cancelOrder,
  fetchOrders,
  simulateOrderStep,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { Order, OrderStatus } from "@/lib/types";

const LIFECYCLE_STEPS: OrderStatus[] = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

const CANCELLABLE: Set<OrderStatus> = new Set(["PLACED", "ACCEPTED", "PREPARING"]);

export default function OrdersPage() {
  const { token, user, setShowAuthModal } = useAuth();
  const [orders, setOrders] = useState<Order[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyOrderId, setBusyOrderId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadOrders = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const list = await fetchOrders(token);
      setOrders(list);
    } catch (err) {
      setError(
        err instanceof APIError ? `${err.code}: ${err.message}` : "Failed to load orders."
      );
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    loadOrders();
  }, [loadOrders]);

  const handleStep = async (orderId: string) => {
    if (!token) return;
    setBusyOrderId(orderId);
    setError(null);
    try {
      const updated = await simulateOrderStep(token, orderId);
      setOrders((prev) => prev.map((o) => (o.id === orderId ? updated : o)));
    } catch (err) {
      setError(
        err instanceof APIError ? `${err.code}: ${err.message}` : "Could not advance order."
      );
    } finally {
      setBusyOrderId(null);
    }
  };

  const handleCancel = async (orderId: string) => {
    if (!token) return;
    setBusyOrderId(orderId);
    setError(null);
    try {
      const updated = await cancelOrder(token, orderId);
      setOrders((prev) => prev.map((o) => (o.id === orderId ? updated : o)));
    } catch (err) {
      setError(
        err instanceof APIError ? `${err.code}: ${err.message}` : "Could not cancel order."
      );
    } finally {
      setBusyOrderId(null);
    }
  };

  if (!user) {
    return (
      <div className="rounded-2xl border border-gray-200 bg-white py-16 text-center shadow-xs">
        <Package className="mx-auto mb-3 h-10 w-10 text-gray-300" />
        <h1 className="text-lg font-bold text-gray-900">Sign in to view your orders</h1>
        <p className="mt-1 text-xs text-gray-500">
          Orders are strictly scoped to your authenticated Bearer token.
        </p>
        <button
          type="button"
          onClick={() => setShowAuthModal(true)}
          className="mt-4 rounded-xl bg-orange-600 px-5 py-2 text-sm font-semibold text-white hover:bg-orange-700"
        >
          Sign In
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between rounded-2xl border border-gray-200 bg-white p-4 shadow-xs">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-bold text-gray-900">
            <Package className="h-5 w-5 text-orange-600" />
            Orders & Live Tracker
          </h1>
          <p className="text-xs text-gray-500">
            PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED (cancel allowed before dispatch)
          </p>
        </div>
        <button
          type="button"
          disabled={loading}
          onClick={loadOrders}
          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          {error}
        </div>
      )}

      {loading && orders.length === 0 ? (
        <div className="flex items-center justify-center rounded-2xl border border-gray-200 bg-white py-16 text-xs text-gray-500">
          <Loader2 className="mr-2 h-4 w-4 animate-spin text-orange-500" />
          Loading orders...
        </div>
      ) : orders.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-gray-300 bg-white py-14 text-center text-sm text-gray-500">
          No orders yet. Place a FoodGuard-verified order from Genie Chat or Restaurants.
        </div>
      ) : (
        <div className="space-y-4">
          {orders.map((order) => {
            const currentIdx = LIFECYCLE_STEPS.indexOf(order.status);
            const isCancelled = order.status === "CANCELLED";
            const isTerminal = isCancelled || order.status === "DELIVERED";
            const canCancel = CANCELLABLE.has(order.status);
            const busy = busyOrderId === order.id;

            return (
              <div
                key={order.id}
                className="rounded-2xl border border-gray-200 bg-white p-5 shadow-xs"
              >
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-gray-100 pb-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm font-bold text-gray-900">
                        {order.order_number}
                      </span>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                          isCancelled
                            ? "bg-red-100 text-red-800"
                            : order.status === "DELIVERED"
                              ? "bg-emerald-100 text-emerald-800"
                              : "bg-orange-100 text-orange-800"
                        }`}
                      >
                        {order.status}
                      </span>
                      {order.foodguard_passed && (
                        <span className="inline-flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                          <ShieldCheck className="h-3 w-3" />
                          FoodGuard
                        </span>
                      )}
                    </div>
                    <div className="mt-1 text-xs text-gray-500">
                      Restaurant {order.restaurant_id} · {order.delivery_address_snap} · ETA{" "}
                      {order.eta_total_minutes} min
                    </div>
                  </div>
                  <div className="text-right">
                    <div className="text-lg font-bold text-gray-900">
                      ₹{order.total_amount}
                    </div>
                    <div className="text-[11px] text-gray-500">
                      Subtotal ₹{order.subtotal} · Fee ₹{order.delivery_fee} · Tax ₹
                      {order.tax_amount}
                    </div>
                  </div>
                </div>

                {/* Status Stepper */}
                {!isCancelled && (
                  <div className="my-4 grid grid-cols-5 gap-1.5">
                    {LIFECYCLE_STEPS.map((st, idx) => {
                      const done = idx <= currentIdx;
                      return (
                        <div key={st} className="text-center">
                          <div
                            className={`h-2 rounded-full ${
                              done ? "bg-orange-500" : "bg-gray-200"
                            }`}
                          />
                          <div
                            className={`mt-1 text-[10px] font-semibold ${
                              done ? "text-orange-700" : "text-gray-400"
                            }`}
                          >
                            {st.replaceAll("_", " ")}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Items */}
                <div className="space-y-1 text-xs">
                  {order.items.map((item) => (
                    <div key={item.dish_id} className="flex justify-between text-gray-700">
                      <span>
                        {item.dish_name} × {item.quantity}
                      </span>
                      <span className="font-semibold">₹{item.line_total}</span>
                    </div>
                  ))}
                </div>

                {/* Actions */}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-gray-100 pt-3">
                  <div className="text-[11px] text-gray-500">
                    Events:{" "}
                    {order.events.map((e) => e.to_status || e.event_type).join(" → ")}
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={busy || isTerminal}
                      onClick={() => handleStep(order.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <FastForward className="h-3.5 w-3.5" />
                      Advance Step
                    </button>
                    <button
                      type="button"
                      disabled={busy || !canCancel}
                      onClick={() => handleCancel(order.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <XCircle className="h-3.5 w-3.5" />
                      Cancel Order
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
