"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Send,
  Loader2,
  Wrench,
  ShieldCheck,
  AlertTriangle,
  Sparkles,
  CheckCircle2,
  RotateCcw,
} from "lucide-react";
import { APIError, previewOrder, streamChatSSE } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { ChatMessage, Order, OrderPreview } from "@/lib/types";
import { DishCard } from "@/components/DishCard";
import { CartDrawer } from "@/components/CartDrawer";
import { ConfirmOrderModal } from "@/components/ConfirmOrderModal";

const QUICK_PROMPTS = [
  "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
  "show menu from R001",
  "I want prawn curry",
  "something nice",
  "order 7 masala dosa from R001",
  "order from Spice House 7, whatever they recommend",
];

export default function ChatWorkspacePage() {
  const {
    token,
    user,
    cart,
    loadingCart,
    cartError,
    setShowAuthModal,
    addDishToCart,
    updateDishQuantity,
    clearActiveCart,
    clearCartError,
    refreshCart,
  } = useAuth();

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [threadId, setThreadId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [addingDishId, setAddingDishId] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [modalPreview, setModalPreview] = useState<OrderPreview | null>(null);
  const [modalStep, setModalStep] = useState<1 | 2>(1);
  const [recentOrder, setRecentOrder] = useState<Order | null>(null);

  const bottomRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  // Reset conversation when user signs out or switches profile
  useEffect(() => {
    setMessages([]);
    setThreadId(null);
    setChatError(null);
    setModalPreview(null);
    setRecentOrder(null);
  }, [user?.id]);

  const sendMessage = async (
    rawText: string,
    opts?: { confirmAction?: "confirm" | "confirm_high_value" | "reject" }
  ) => {
    const text = rawText.trim();
    if (!text || streaming) return;
    if (!token) {
      setShowAuthModal(true);
      return;
    }

    setChatError(null);
    setInput("");
    const userMsgId = `u-${crypto.randomUUID()}`;
    const asstMsgId = `a-${crypto.randomUUID()}`;

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: text },
      {
        id: asstMsgId,
        role: "assistant",
        content: "",
        toolCalls: [],
        statusSteps: [],
        isStreaming: true,
      },
    ]);

    setStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;

    const patchAssistant = (updater: (m: ChatMessage) => ChatMessage) => {
      setMessages((prev) => prev.map((m) => (m.id === asstMsgId ? updater(m) : m)));
    };

    try {
      await streamChatSSE(
        token,
        {
          message: text,
          thread_id: threadId,
          confirm_action: opts?.confirmAction ?? null,
        },
        {
          onMeta: (meta) => {
            setThreadId(meta.thread_id);
          },
          onStatus: (step) => {
            patchAssistant((m) => ({
              ...m,
              statusSteps: [...(m.statusSteps || []), step],
            }));
          },
          onToolCall: (tc) => {
            patchAssistant((m) => ({
              ...m,
              toolCalls: [...(m.toolCalls || []), tc],
            }));
          },
          onCandidates: (c) => {
            patchAssistant((m) => ({
              ...m,
              candidates: c.safe_candidates,
              rejectedCount: c.rejected_count,
              untrustedWarnings: c.untrusted_warnings,
            }));
          },
          onPreview: (p) => {
            patchAssistant((m) => ({
              ...m,
              preview: p.preview,
              confirmationState: p.confirmation_state,
            }));
            refreshCart();
          },
          onOrder: (o) => {
            setRecentOrder(o.order);
            patchAssistant((m) => ({ ...m, order: o.order }));
            refreshCart();
          },
          onToken: (t) => {
            patchAssistant((m) => ({
              ...m,
              content: m.content + t.text,
            }));
          },
          onDone: (d) => {
            setThreadId(d.thread_id);
            patchAssistant((m) => ({
              ...m,
              content: m.content || d.response_text,
              confirmationState: d.confirmation_state,
              securityFlags: d.security_flags,
              policyGuardTriggered: d.policy_guard_triggered,
              isStreaming: false,
            }));
            refreshCart();
          },
          onError: (err) => {
            setChatError(`${err.code}: ${err.message}`);
            patchAssistant((m) => ({
              ...m,
              error: `${err.code}: ${err.message}`,
              isStreaming: false,
            }));
          },
        },
        controller.signal
      );
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        patchAssistant((m) => ({ ...m, isStreaming: false }));
      } else {
        const msg =
          err instanceof APIError
            ? `${err.code}: ${err.message}`
            : err instanceof Error
              ? err.message
              : "Failed to stream chat response.";
        setChatError(msg);
        patchAssistant((m) => ({ ...m, error: msg, isStreaming: false }));
        if (err instanceof APIError && err.status === 401) {
          setShowAuthModal(true);
        }
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
      patchAssistant((m) => (m.isStreaming ? { ...m, isStreaming: false } : m));
    }
  };

  const handleAddDish = async (dishId: string) => {
    setAddingDishId(dishId);
    await addDishToCart(dishId, 1);
    setAddingDishId(null);
  };

  const handleOpenPreview = async () => {
    if (!token) {
      setShowAuthModal(true);
      return;
    }
    setPreviewLoading(true);
    setChatError(null);
    try {
      const p = await previewOrder(token, cart?.delivery_address_id);
      setModalStep(1);
      setModalPreview(p);
    } catch (err) {
      setChatError(
        err instanceof APIError
          ? `${err.code}: ${err.message}`
          : "Could not preview order."
      );
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleOrderPlaced = (order: Order) => {
    setModalPreview(null);
    setRecentOrder(order);
    refreshCart();
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Main Chat Pane */}
      <section className="flex min-h-[76vh] flex-col rounded-2xl border border-gray-200 bg-white shadow-xs lg:col-span-8">
        <div className="flex items-center justify-between border-b border-gray-100 px-5 py-3.5">
          <div>
            <h1 className="flex items-center gap-2 text-base font-bold text-gray-900">
              <Sparkles className="h-4 w-4 text-orange-500" />
              Twiggy Genie AI Assistant
            </h1>
            <p className="text-xs text-gray-500">
              Streaming SSE chat · Authenticated MCP tools (/mcp) · Deterministic FoodGuard
            </p>
          </div>
          {messages.length > 0 && (
            <button
              type="button"
              disabled={streaming}
              onClick={() => {
                setMessages([]);
                setThreadId(null);
                setChatError(null);
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-50 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              New Chat
            </button>
          )}
        </div>

        {recentOrder && (
          <div className="mx-5 mt-3 flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-900">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              <span>
                Order <strong>{recentOrder.order_number}</strong> placed · Status:{" "}
                <strong>{recentOrder.status}</strong> · ₹{recentOrder.total_amount}
              </span>
            </div>
            <Link
              href="/orders"
              className="font-semibold text-emerald-700 underline hover:text-emerald-900"
            >
              Track Order
            </Link>
          </div>
        )}

        {chatError && (
          <div className="mx-5 mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {chatError}
          </div>
        )}

        {/* Messages Feed */}
        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {!user ? (
            <div className="flex h-full flex-col items-center justify-center py-14 text-center">
              <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-orange-100 text-orange-600">
                <ShieldCheck className="h-6 w-6" />
              </div>
              <h2 className="text-base font-bold text-gray-900">
                Welcome to Twiggy Genie
              </h2>
              <p className="mt-1 max-w-md text-xs text-gray-500">
                Pick a dietary profile to mint a secure Bearer token, explore 120 restaurants and
                3,000 dishes, and place FoodGuard-verified orders with two-step confirmation.
              </p>
              <button
                type="button"
                onClick={() => setShowAuthModal(true)}
                className="mt-4 rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-orange-700"
              >
                Sign In / Choose Safe Profile
              </button>
            </div>
          ) : messages.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center py-10 text-center">
              <h2 className="text-base font-bold text-gray-900">
                What would you like to eat in {user.default_city}?
              </h2>
              <p className="mt-1 max-w-md text-xs text-gray-500">
                Enforcing <strong>{user.diet.toUpperCase()}</strong> diet
                {user.allergens.length > 0
                  ? ` and blocking ${user.allergens.join(", ")}`
                  : ""}
                {user.default_budget ? ` · Saved budget ₹${user.default_budget}` : ""}.
              </p>
              <div className="mt-5 grid w-full max-w-xl grid-cols-1 gap-2 sm:grid-cols-2">
                {QUICK_PROMPTS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => sendMessage(q)}
                    className="rounded-xl border border-gray-200 bg-gray-50 px-3 py-2.5 text-left text-xs text-gray-700 transition hover:border-orange-300 hover:bg-orange-50 hover:text-orange-900"
                  >
                    “{q}”
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex flex-col ${
                  msg.role === "user" ? "items-end" : "items-start"
                }`}
              >
                <div
                  className={`max-w-[92%] rounded-2xl px-4 py-3 text-sm ${
                    msg.role === "user"
                      ? "bg-orange-600 text-white"
                      : "border border-gray-200 bg-gray-50/70 text-gray-900"
                  }`}
                >
                  {/* Visible MCP Tool Calls */}
                  {msg.role === "assistant" && msg.toolCalls && msg.toolCalls.length > 0 && (
                    <div className="mb-2 flex flex-wrap gap-1.5">
                      {msg.toolCalls.map((tc, i) => (
                        <span
                          key={`${tc.tool}-${i}`}
                          className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 font-mono text-[10px] font-semibold text-indigo-800"
                          title={tc.summary}
                        >
                          <Wrench className="h-2.5 w-2.5" />
                          {tc.tool}
                          <span className="font-sans font-normal text-indigo-600">
                            · {tc.summary}
                          </span>
                        </span>
                      ))}
                    </div>
                  )}

                  {/* Untrusted Data / Security Flags */}
                  {msg.role === "assistant" &&
                    ((msg.untrustedWarnings && msg.untrustedWarnings.length > 0) ||
                      (msg.securityFlags && msg.securityFlags.length > 0) ||
                      msg.policyGuardTriggered) && (
                      <div className="mb-2 flex flex-wrap gap-1.5">
                        {msg.untrustedWarnings?.map((w, i) => (
                          <span
                            key={`uw-${i}`}
                            className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900"
                          >
                            <AlertTriangle className="h-3 w-3" />
                            Sanitized untrusted data ({w.restaurant_id}:{" "}
                            {w.flag_types.join(", ")})
                          </span>
                        ))}
                        {msg.policyGuardTriggered && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-900">
                            <ShieldCheck className="h-3 w-3" />
                            Output Policy Guard Active
                          </span>
                        )}
                      </div>
                    )}

                  {/* Streamed Text Content */}
                  {msg.content ? (
                    <div className="whitespace-pre-wrap leading-relaxed">{msg.content}</div>
                  ) : msg.isStreaming ? (
                    <div className="flex items-center gap-2 text-xs text-gray-500">
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-orange-500" />
                      {msg.statusSteps && msg.statusSteps.length > 0
                        ? msg.statusSteps[msg.statusSteps.length - 1].message
                        : "Thinking safely..."}
                    </div>
                  ) : null}

                  {msg.error && (
                    <div className="mt-2 rounded bg-red-100 px-2 py-1 text-xs text-red-800">
                      {msg.error}
                    </div>
                  )}

                  {/* Inline Order Preview Actions */}
                  {msg.role === "assistant" &&
                    msg.preview &&
                    (msg.confirmationState === "pending_confirmation" ||
                      msg.confirmationState === "pending_high_value_reconfirm") && (
                      <div className="mt-3 rounded-xl border border-orange-200 bg-white p-3">
                        <div className="mb-2 flex items-center justify-between text-xs">
                          <span className="font-bold text-gray-900">
                            Order Preview · ₹{msg.preview.total_amount}
                          </span>
                          <span className="rounded bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                            FoodGuard Passed
                          </span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setModalPreview(msg.preview || null);
                              setModalStep(
                                msg.confirmationState === "pending_high_value_reconfirm"
                                  ? 2
                                  : 1
                              );
                            }}
                            className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-xs font-semibold text-gray-700 hover:bg-gray-50"
                          >
                            Open Full Preview
                          </button>
                          <button
                            type="button"
                            disabled={streaming}
                            onClick={() =>
                              sendMessage(
                                msg.confirmationState === "pending_high_value_reconfirm"
                                  ? "confirm high value"
                                  : "confirm",
                                {
                                  confirmAction:
                                    msg.confirmationState === "pending_high_value_reconfirm"
                                      ? "confirm_high_value"
                                      : "confirm",
                                }
                              )
                            }
                            className={`rounded-lg px-3 py-1.5 text-xs font-semibold text-white transition disabled:opacity-50 ${
                              msg.confirmationState === "pending_high_value_reconfirm"
                                ? "bg-amber-600 hover:bg-amber-700"
                                : "bg-orange-600 hover:bg-orange-700"
                            }`}
                          >
                            {msg.confirmationState === "pending_high_value_reconfirm"
                              ? `Confirm High-Value ₹${msg.preview.total_amount} (Step 2)`
                              : "Confirm Order"}
                          </button>
                          <button
                            type="button"
                            disabled={streaming}
                            onClick={() =>
                              sendMessage("no, cancel confirmation", {
                                confirmAction: "reject",
                              })
                            }
                            className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-gray-500 hover:bg-gray-100"
                          >
                            Reject
                          </button>
                        </div>
                      </div>
                    )}
                </div>

                {/* Inline Structured Dish Recommendations */}
                {msg.role === "assistant" && msg.candidates && msg.candidates.length > 0 && (
                  <div className="mt-2 grid w-full max-w-[92%] grid-cols-1 gap-2.5">
                    {msg.candidates.map((dish) => (
                      <DishCard
                        key={`${msg.id}-${dish.id}`}
                        dish={dish}
                        onAdd={handleAddDish}
                        disabled={!user}
                        adding={addingDishId === dish.id}
                      />
                    ))}
                  </div>
                )}
              </div>
            ))
          )}
          <div ref={bottomRef} />
        </div>

        {/* Input Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            sendMessage(input);
          }}
          className="border-t border-gray-100 p-4"
        >
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={input}
              disabled={!user || streaming}
              onChange={(e) => setInput(e.target.value)}
              placeholder={
                user
                  ? "Ask Twiggy Genie (e.g. spicy veg under 300, no peanuts, order R001)..."
                  : "Sign in first to start chatting..."
              }
              className="flex-1 rounded-xl border border-gray-300 bg-white px-4 py-2.5 text-sm text-gray-900 placeholder:text-gray-400 focus:border-orange-500 focus:outline-none disabled:bg-gray-50"
            />
            <button
              type="submit"
              disabled={!user || streaming || !input.trim()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-orange-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-orange-700 disabled:bg-gray-300"
            >
              {streaming ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              <span className="hidden sm:inline">Send</span>
            </button>
          </div>
          <p className="mt-1.5 text-[10px] text-gray-400">
            Chat memory is in-memory per session; carts, orders, and confirmations are stored in
            PostgreSQL.
          </p>
        </form>
      </section>

      {/* Right Sidebar: Live Cart */}
      <div className="lg:col-span-4">
        <div className="lg:sticky lg:top-20">
          <CartDrawer
            cart={cart}
            loading={loadingCart}
            error={cartError}
            onDismissError={clearCartError}
            onUpdateQty={(did, qty) => {
              updateDishQuantity(did, qty);
            }}
            onClear={clearActiveCart}
            onPreviewOrder={handleOpenPreview}
            previewLoading={previewLoading}
            authenticated={Boolean(user)}
            onSignIn={() => setShowAuthModal(true)}
          />
        </div>
      </div>

      <ConfirmOrderModal
        token={token}
        preview={modalPreview}
        initialStep={modalStep}
        onClose={() => setModalPreview(null)}
        onOrderPlaced={handleOrderPlaced}
      />
    </div>
  );
}
