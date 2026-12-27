"use client";

import React, { useEffect, useState } from "react";
import {
  X,
  ShieldCheck,
  AlertTriangle,
  MapPin,
  Clock,
  Loader2,
  CheckCircle2,
} from "lucide-react";
import { APIError, confirmOrder } from "@/lib/api";
import type { Order, OrderPreview } from "@/lib/types";

interface ConfirmOrderModalProps {
  token: string | null;
  preview: OrderPreview | null;
  initialStep?: 1 | 2;
  onClose: () => void;
  onOrderPlaced: (order: Order) => void;
}

export function ConfirmOrderModal({
  token,
  preview,
  initialStep = 1,
  onClose,
  onOrderPlaced,
}: ConfirmOrderModalProps) {
  const [step, setStep] = useState<1 | 2>(initialStep);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [serverNote, setServerNote] = useState<string | null>(null);

  useEffect(() => {
    setStep(initialStep);
    setError(null);
    setServerNote(null);
  }, [preview?.confirmation_token, initialStep]);

  if (!preview) return null;

  const handleConfirm = async (highValueAck: boolean) => {
    if (!token) {
      setError("You must be signed in to confirm an order.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await confirmOrder(token, preview.confirmation_token, {
        highValueAck,
      });
      if (res.status === 202) {
        setStep(2);
        setServerNote(res.message);
        return;
      }
      onOrderPlaced(res.order);
    } catch (err) {
      if (err instanceof APIError) {
        setError(`${err.code}: ${err.message}`);
      } else {
        setError(err instanceof Error ? err.message : "Order confirmation failed.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
        <div className="mb-4 flex items-start justify-between">
          <div>
            <h2 className="text-lg font-bold text-gray-900">
              {step === 2 ? "High-Value Order — Second Confirmation" : "Confirm Order Preview"}
            </h2>
            <p className="text-xs text-gray-500">
              Snapshot-bound hashed confirmation token · Server-verified pricing & FoodGuard
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700"
            aria-label="Close confirmation modal"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {error && (
          <div className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}

        <div className="space-y-3">
          <div className="flex items-center justify-between rounded-xl bg-gray-50 px-3 py-2 text-xs">
            <div>
              <div className="font-bold text-gray-900">
                {preview.restaurant.name} ({preview.restaurant.id})
              </div>
              <div className="text-gray-500">{preview.restaurant.city}</div>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
              <ShieldCheck className="h-3.5 w-3.5" />
              FoodGuard Passed
            </span>
          </div>

          <div className="max-h-40 space-y-1.5 overflow-y-auto rounded-xl border border-gray-100 p-3">
            {preview.items.map((item) => (
              <div key={item.dish_id} className="flex justify-between text-xs">
                <span className="text-gray-800">
                  {item.name} <span className="text-gray-400">× {item.quantity}</span>
                </span>
                <span className="font-semibold text-gray-900">₹{item.line_total}</span>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
            <div className="flex items-start gap-2 rounded-lg bg-gray-50 p-2.5">
              <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-orange-600" />
              <div>
                <div className="font-semibold text-gray-800">
                  {preview.delivery_address.label}
                </div>
                <div className="text-gray-500">
                  {preview.delivery_address.address_line}, {preview.delivery_address.city}
                </div>
              </div>
            </div>
            <div className="flex items-start gap-2 rounded-lg bg-gray-50 p-2.5">
              <Clock className="mt-0.5 h-4 w-4 shrink-0 text-orange-600" />
              <div>
                <div className="font-semibold text-gray-800">
                  ETA {preview.eta.total_minutes} min
                </div>
                <div className="text-gray-500">
                  Prep {preview.eta.prep_minutes}m + Travel {preview.eta.travel_minutes}m + Buffer{" "}
                  {preview.eta.buffer_minutes}m
                </div>
              </div>
            </div>
          </div>

          <div className="space-y-1 border-t border-gray-100 pt-2 text-xs">
            <div className="flex justify-between text-gray-600">
              <span>Subtotal</span>
              <span>₹{preview.subtotal}</span>
            </div>
            <div className="flex justify-between text-gray-500">
              <span>Delivery fee</span>
              <span>₹{preview.delivery_fee}</span>
            </div>
            <div className="flex justify-between text-gray-500">
              <span>Tax</span>
              <span>₹{preview.tax_amount}</span>
            </div>
            <div className="flex justify-between pt-1 text-base font-bold text-gray-900">
              <span>Total Payable</span>
              <span>₹{preview.total_amount}</span>
            </div>
          </div>

          {preview.disclosures.length > 0 && (
            <div className="rounded-lg bg-gray-50 p-2.5 text-[11px] text-gray-600">
              {preview.disclosures.map((note, idx) => (
                <div key={idx}>• {note}</div>
              ))}
            </div>
          )}

          {step === 2 ? (
            <div className="rounded-xl border-2 border-amber-400 bg-amber-50 p-3 text-xs text-amber-950">
              <div className="flex items-center gap-1.5 font-bold">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Second Confirmation Required (Above ₹{preview.high_value_threshold_inr})
              </div>
              <p className="mt-1">
                {serverNote ||
                  `Your order total is ₹${preview.total_amount}, exceeding the ₹${preview.high_value_threshold_inr} threshold. Please explicitly confirm a second time to place this order.`}
              </p>
            </div>
          ) : (
            preview.requires_high_value_reconfirm && (
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900">
                <span className="font-semibold">High-value order:</span> Total ₹{preview.total_amount}{" "}
                exceeds ₹{preview.high_value_threshold_inr}. Clicking below completes Step 1 and will
                ask for a second confirmation.
              </div>
            )
          )}
        </div>

        <div className="mt-5 flex gap-2.5">
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="flex-1 rounded-xl border border-gray-300 py-2.5 text-sm font-semibold text-gray-700 hover:bg-gray-50 disabled:opacity-50"
          >
            Cancel
          </button>
          {step === 1 ? (
            <button
              type="button"
              disabled={submitting}
              onClick={() => handleConfirm(false)}
              className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-orange-700 disabled:opacity-60"
            >
              {submitting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <CheckCircle2 className="h-4 w-4" />
              )}
              {preview.requires_high_value_reconfirm ? "Proceed to Step 2" : "Confirm & Place Order"}
            </button>
          ) : (
            <button
              type="button"
              disabled={submitting}
              onClick={() => handleConfirm(true)}
              className="flex flex-1 items-center justify-center gap-2 rounded-xl bg-amber-600 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-amber-700 disabled:opacity-60"
            >
              {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
              Confirm High-Value ₹{preview.total_amount}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
