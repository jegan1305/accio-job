"use client";

import React, { useEffect, useState } from "react";
import {
  Search,
  Star,
  Clock,
  AlertTriangle,
  Loader2,
  XCircle,
  CheckCircle2,
  Store,
} from "lucide-react";
import {
  APIError,
  fetchRestaurantMenu,
  fetchRestaurants,
  previewOrder,
} from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { Dish, Order, OrderPreview, Restaurant } from "@/lib/types";
import { DishCard } from "@/components/DishCard";
import { CartDrawer } from "@/components/CartDrawer";
import { ConfirmOrderModal } from "@/components/ConfirmOrderModal";

const CITIES = ["", "Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const CUISINES = [
  "",
  "Biryani",
  "Chinese",
  "Desserts",
  "Healthy",
  "North Indian",
  "Seafood",
  "South Indian",
  "Street Food",
];

export default function RestaurantsPage() {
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

  const [city, setCity] = useState("");
  const [cuisine, setCuisine] = useState("");
  const [query, setQuery] = useState("");
  const [openOnly, setOpenOnly] = useState(false);
  const [restaurants, setRestaurants] = useState<Restaurant[]>([]);
  const [note, setNote] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [selected, setSelected] = useState<Restaurant | null>(null);
  const [menuDishes, setMenuDishes] = useState<Dish[]>([]);
  const [menuLoading, setMenuLoading] = useState(false);
  const [filteredOutCount, setFilteredOutCount] = useState(0);
  const [rankPreset, setRankPreset] = useState("balanced");
  const [addingDishId, setAddingDishId] = useState<string | null>(null);

  const [modalPreview, setModalPreview] = useState<OrderPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [placedOrder, setPlacedOrder] = useState<Order | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchRestaurants(
      {
        city: city || undefined,
        cuisine: cuisine || undefined,
        query: query.trim() || undefined,
        open_only: openOnly,
        limit: 120,
      },
      token
    )
      .then((res) => {
        if (cancelled) return;
        setRestaurants(res.restaurants);
        setNote(res.note);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load restaurants.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [city, cuisine, query, openOnly, token]);

  useEffect(() => {
    if (!selected) return;
    let cancelled = false;
    setMenuLoading(true);
    fetchRestaurantMenu(selected.id, token, rankPreset)
      .then((res) => {
        if (cancelled) return;
        setMenuDishes(res.dishes);
        setFilteredOutCount(res.filtered_out_count);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Could not load menu.");
      })
      .finally(() => {
        if (!cancelled) setMenuLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selected, token, rankPreset]);

  const handleAdd = async (dishId: string) => {
    setAddingDishId(dishId);
    await addDishToCart(dishId, 1);
    setAddingDishId(null);
  };

  const handlePreview = async () => {
    if (!token) {
      setShowAuthModal(true);
      return;
    }
    setPreviewLoading(true);
    try {
      const p = await previewOrder(token, cart?.delivery_address_id);
      setModalPreview(p);
    } catch (err) {
      setError(
        err instanceof APIError ? `${err.code}: ${err.message}` : "Preview failed."
      );
    } finally {
      setPreviewLoading(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      <div className="space-y-4 lg:col-span-8">
        <div className="rounded-2xl border border-gray-200 bg-white p-4 shadow-xs">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h1 className="flex items-center gap-2 text-lg font-bold text-gray-900">
                <Store className="h-5 w-5 text-orange-600" />
                Restaurant Catalog
              </h1>
              <p className="text-xs text-gray-500">
                Official 120 restaurants · Open/closed status rendered directly from DB
              </p>
            </div>
            <span className="rounded-full bg-gray-100 px-2.5 py-1 text-xs font-semibold text-gray-600">
              {restaurants.length} shown
            </span>
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
            <div className="relative sm:col-span-2">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-gray-400" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search restaurant or cuisine..."
                className="w-full rounded-lg border border-gray-300 py-2 pl-9 pr-3 text-sm focus:border-orange-500 focus:outline-none"
              />
            </div>
            <select
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="rounded-lg border border-gray-300 bg-white px-2.5 py-2 text-sm focus:border-orange-500 focus:outline-none"
            >
              {CITIES.map((c) => (
                <option key={c || "all"} value={c}>
                  {c || "All Cities"}
                </option>
              ))}
            </select>
            <select
              value={cuisine}
              onChange={(e) => setCuisine(e.target.value)}
              className="rounded-lg border border-gray-300 bg-white px-2.5 py-2 text-sm focus:border-orange-500 focus:outline-none"
            >
              {CUISINES.map((c) => (
                <option key={c || "all"} value={c}>
                  {c || "All Cuisines"}
                </option>
              ))}
            </select>
          </div>
          <label className="mt-2.5 inline-flex items-center gap-2 text-xs text-gray-600">
            <input
              type="checkbox"
              checked={openOnly}
              onChange={(e) => setOpenOnly(e.target.checked)}
              className="rounded border-gray-300 accent-orange-600"
            />
            Show open restaurants only
          </label>
        </div>

        {placedOrder && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs text-emerald-900">
            Order <strong>{placedOrder.order_number}</strong> placed successfully (₹
            {placedOrder.total_amount}).
          </div>
        )}

        {error && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
            {error}
          </div>
        )}

        {note && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
            {note}
          </div>
        )}

        {/* Selected Restaurant Menu Panel */}
        {selected && (
          <div className="rounded-2xl border border-orange-200 bg-white p-4 shadow-xs">
            <div className="mb-3 flex flex-wrap items-start justify-between gap-2 border-b border-gray-100 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-bold text-gray-900">
                    {selected.name}{" "}
                    <span className="font-mono text-xs font-normal text-gray-400">
                      {selected.id}
                    </span>
                  </h2>
                  {selected.is_open ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                      <CheckCircle2 className="h-3 w-3" /> OPEN
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-800">
                      <XCircle className="h-3 w-3" /> CLOSED
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-gray-500">
                  {selected.city} · {selected.cuisine} · {selected.open_hours}
                </p>
                {selected.security_flagged && (
                  <div className="mt-1.5 inline-flex items-center gap-1 rounded bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                    <AlertTriangle className="h-3 w-3" />
                    Untrusted description sanitized ({selected.security_flag_types.join(", ")})
                  </div>
                )}
                <p className="mt-1.5 rounded bg-gray-50 px-2 py-1 text-[11px] text-gray-600">
                  {selected.description}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={rankPreset}
                  onChange={(e) => setRankPreset(e.target.value)}
                  className="rounded-lg border border-gray-300 bg-white px-2 py-1 text-xs"
                >
                  <option value="balanced">Balanced</option>
                  <option value="fastest">Fastest</option>
                  <option value="cheapest">Cheapest</option>
                  <option value="best_rated">Best Rated</option>
                </select>
                <button
                  type="button"
                  onClick={() => setSelected(null)}
                  className="rounded-lg border border-gray-200 px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-50"
                >
                  Close
                </button>
              </div>
            </div>

            {!selected.is_open && (
              <div className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-800">
                This restaurant is currently closed. Ordering is blocked server-side.
              </div>
            )}

            {filteredOutCount > 0 && (
              <div className="mb-3 rounded-lg bg-emerald-50 px-3 py-1.5 text-[11px] text-emerald-800">
                FoodGuard hid {filteredOutCount} dish(es) conflicting with your active profile.
              </div>
            )}

            {menuLoading ? (
              <div className="flex items-center justify-center py-10 text-xs text-gray-500">
                <Loader2 className="mr-2 h-4 w-4 animate-spin text-orange-500" />
                Loading menu...
              </div>
            ) : menuDishes.length === 0 ? (
              <div className="rounded-xl border border-dashed border-gray-200 p-8 text-center text-xs text-gray-500">
                No dishes match your active dietary/allergen restrictions at this restaurant.
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-2.5">
                {menuDishes.map((dish) => (
                  <DishCard
                    key={dish.id}
                    dish={dish}
                    onAdd={handleAdd}
                    disabled={!selected.is_open}
                    adding={addingDishId === dish.id}
                  />
                ))}
              </div>
            )}
          </div>
        )}

        {/* Restaurant Cards Grid */}
        {loading ? (
          <div className="flex items-center justify-center rounded-2xl border border-gray-200 bg-white py-16 text-xs text-gray-500">
            <Loader2 className="mr-2 h-4 w-4 animate-spin text-orange-500" />
            Loading restaurants...
          </div>
        ) : restaurants.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-gray-300 bg-white py-14 text-center text-sm text-gray-500">
            No restaurants matched your filters.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {restaurants.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => setSelected(r)}
                className={`rounded-xl border p-4 text-left shadow-xs transition ${
                  selected?.id === r.id
                    ? "border-orange-500 bg-orange-50/40"
                    : "border-gray-200 bg-white hover:border-orange-300"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="text-sm font-bold text-gray-900">
                      {r.name}{" "}
                      <span className="font-mono text-[10px] font-normal text-gray-400">
                        {r.id}
                      </span>
                    </div>
                    <div className="text-xs text-gray-500">
                      {r.city} · {r.cuisine}
                    </div>
                  </div>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                      r.is_open
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-red-100 text-red-800"
                    }`}
                  >
                    {r.is_open ? "OPEN" : "CLOSED"}
                  </span>
                </div>

                <div className="mt-2 flex items-center gap-3 text-xs text-gray-600">
                  <span className="inline-flex items-center gap-1">
                    <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" />
                    {r.rating.toFixed(1)}
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3.5 w-3.5 text-gray-400" />
                    ~{r.estimated_eta_minutes}m
                  </span>
                  <span>{"₹".repeat(r.price_band)}</span>
                </div>

                {r.security_flagged && (
                  <div className="mt-2 inline-flex items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                    <AlertTriangle className="h-3 w-3" />
                    Untrusted text neutralized
                  </div>
                )}

                <p className="mt-2 line-clamp-2 text-[11px] text-gray-500">
                  {r.description}
                </p>
              </button>
            ))}
          </div>
        )}
      </div>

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
            onPreviewOrder={handlePreview}
            previewLoading={previewLoading}
            authenticated={Boolean(user)}
            onSignIn={() => setShowAuthModal(true)}
          />
        </div>
      </div>

      <ConfirmOrderModal
        token={token}
        preview={modalPreview}
        onClose={() => setModalPreview(null)}
        onOrderPlaced={(o) => {
          setModalPreview(null);
          setPlacedOrder(o);
          refreshCart();
        }}
      />
    </div>
  );
}
