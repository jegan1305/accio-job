"use client";

import React, { useEffect, useState } from "react";
import { X, Shield, Loader2, KeyRound } from "lucide-react";
import { fetchDemoUsers } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { AllergenCode, DietType, UserProfile } from "@/lib/types";

const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const DIETS: Array<{ value: DietType; label: string }> = [
  { value: "veg", label: "Vegetarian" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-Veg" },
];
const ALLERGENS: AllergenCode[] = [
  "peanut",
  "dairy",
  "egg",
  "gluten",
  "shellfish",
  "soy",
  "tree_nut",
];

export function AuthModal() {
  const {
    showAuthModal,
    setShowAuthModal,
    signInWithProfile,
    signInWithToken,
    authError,
    loadingAuth,
  } = useAuth();

  const [demos, setDemos] = useState<UserProfile[]>([]);
  const [city, setCity] = useState("Bengaluru");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<AllergenCode[]>(["peanut"]);
  const [budget, setBudget] = useState<string>("500");
  const [rawToken, setRawToken] = useState("");
  const [mode, setMode] = useState<"profile" | "token">("profile");
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!showAuthModal) return;
    fetchDemoUsers()
      .then(setDemos)
      .catch(() => setDemos([]));
  }, [showAuthModal]);

  if (!showAuthModal) return null;

  const toggleAllergen = (a: AllergenCode) => {
    setAllergens((prev) =>
      prev.includes(a) ? prev.filter((item) => item !== a) : [...prev, a]
    );
  };

  const handleProfileSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setLocalError(null);
    try {
      const parsedBudget = budget.trim() ? Number(budget) : null;
      await signInWithProfile({
        diet,
        allergens,
        city,
        budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
      });
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Could not issue token.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleDemoPick = async (demo: UserProfile) => {
    setSubmitting(true);
    setLocalError(null);
    try {
      await signInWithProfile({
        diet: (demo.diet as DietType) || "veg",
        allergens: (demo.allergens as AllergenCode[]) || [],
        city: demo.default_city,
        budget: demo.default_budget,
      });
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Could not sign in.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleTokenSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rawToken.trim()) {
      setLocalError("Please paste a valid Bearer token.");
      return;
    }
    setSubmitting(true);
    setLocalError(null);
    try {
      await signInWithToken(rawToken.trim());
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Invalid Bearer token.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-xs">
      <div className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl">
        <div className="mb-4 flex items-start justify-between">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-100 text-orange-600">
              <Shield className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-gray-900">Sign In to Twiggy Genie</h2>
              <p className="text-xs text-gray-500">
                Issues a scoped Bearer token via POST /api/eval/token
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setShowAuthModal(false)}
            className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-700"
            aria-label="Close modal"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {(localError || authError) && (
          <div className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {localError || authError}
          </div>
        )}

        <div className="mb-4 flex gap-2 rounded-lg bg-gray-100 p-1">
          <button
            type="button"
            onClick={() => setMode("profile")}
            className={`flex-1 rounded-md py-1.5 text-xs font-semibold transition ${
              mode === "profile" ? "bg-white text-gray-900 shadow-xs" : "text-gray-600"
            }`}
          >
            Create / Pick Profile
          </button>
          <button
            type="button"
            onClick={() => setMode("token")}
            className={`flex flex-1 items-center justify-center gap-1 rounded-md py-1.5 text-xs font-semibold transition ${
              mode === "token" ? "bg-white text-gray-900 shadow-xs" : "text-gray-600"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            Use Bearer Token
          </button>
        </div>

        {mode === "profile" ? (
          <>
            {demos.length > 0 && (
              <div className="mb-4">
                <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-gray-500">
                  Quick Demo Profiles
                </div>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                  {demos.map((d) => (
                    <button
                      key={d.id}
                      type="button"
                      disabled={submitting}
                      onClick={() => handleDemoPick(d)}
                      className="rounded-lg border border-gray-200 bg-gray-50 p-2 text-left text-xs transition hover:border-orange-300 hover:bg-orange-50 disabled:opacity-50"
                    >
                      <div className="font-semibold text-gray-900">{d.default_city}</div>
                      <div className="mt-0.5 text-[11px] uppercase text-emerald-700">
                        {d.diet}
                        {d.default_budget ? ` · ₹${d.default_budget}` : ""}
                      </div>
                      {d.allergens.length > 0 && (
                        <div className="truncate text-[10px] text-amber-700">
                          No {d.allergens.join(", ")}
                        </div>
                      )}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <form onSubmit={handleProfileSubmit} className="space-y-3 border-t border-gray-100 pt-4">
              <div className="grid grid-cols-2 gap-3">
                <label className="block text-xs font-medium text-gray-700">
                  City
                  <select
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2.5 py-2 text-sm text-gray-900 focus:border-orange-500 focus:outline-none"
                  >
                    {CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block text-xs font-medium text-gray-700">
                  Diet (enforced by FoodGuard)
                  <select
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as DietType)}
                    className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2.5 py-2 text-sm text-gray-900 focus:border-orange-500 focus:outline-none"
                  >
                    {DIETS.map((d) => (
                      <option key={d.value} value={d.value}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block text-xs font-medium text-gray-700">
                Saved Budget (INR, optional — used in SmartRank & warnings)
                <input
                  type="number"
                  min={1}
                  placeholder="500"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm text-gray-900 focus:border-orange-500 focus:outline-none"
                />
              </label>

              <div>
                <div className="mb-1.5 text-xs font-medium text-gray-700">
                  Allergens to block (zero-tolerance)
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {ALLERGENS.map((a) => {
                    const active = allergens.includes(a);
                    return (
                      <button
                        key={a}
                        type="button"
                        onClick={() => toggleAllergen(a)}
                        className={`rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                          active
                            ? "border-amber-500 bg-amber-100 text-amber-900"
                            : "border-gray-200 bg-white text-gray-600 hover:bg-gray-50"
                        }`}
                      >
                        {a.replace("_", " ")}
                      </button>
                    );
                  })}
                </div>
              </div>

              <button
                type="submit"
                disabled={submitting || loadingAuth}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-orange-700 disabled:opacity-60"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                Continue with Safe Profile
              </button>
            </form>
          </>
        ) : (
          <form onSubmit={handleTokenSubmit} className="space-y-3">
            <label className="block text-xs font-medium text-gray-700">
              Existing Bearer Token
              <textarea
                rows={3}
                value={rawToken}
                onChange={(e) => setRawToken(e.target.value)}
                placeholder="Paste opaque Bearer token..."
                className="mt-1 w-full rounded-lg border border-gray-300 px-3 py-2 font-mono text-xs text-gray-900 focus:border-orange-500 focus:outline-none"
              />
            </label>
            <button
              type="submit"
              disabled={submitting}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white transition hover:bg-orange-700 disabled:opacity-60"
            >
              {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
              Authenticate Token
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
