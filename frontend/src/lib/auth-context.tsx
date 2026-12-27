"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  APIError,
  addToCart as apiAddToCart,
  clearCart as apiClearCart,
  fetchCart,
  fetchMe,
  issueEvalToken,
  updateCartItem as apiUpdateCartItem,
} from "./api";
import type { AllergenCode, Cart, DietType, OrderPreview, UserProfile } from "./types";

const TOKEN_STORAGE_KEY = "twiggy_genie_bearer_token";

interface AuthContextValue {
  token: string | null;
  user: UserProfile | null;
  cart: Cart | null;
  loadingAuth: boolean;
  loadingCart: boolean;
  authError: string | null;
  cartError: string | null;
  showAuthModal: boolean;
  activePreview: OrderPreview | null;
  setShowAuthModal: (open: boolean) => void;
  setActivePreview: (preview: OrderPreview | null) => void;
  signInWithProfile: (profile: {
    diet: DietType;
    allergens: AllergenCode[];
    city: string;
    budget?: number | null;
  }) => Promise<void>;
  signInWithToken: (rawToken: string) => Promise<void>;
  signOut: () => void;
  refreshCart: () => Promise<void>;
  addDishToCart: (dishId: string, quantity?: number) => Promise<Cart | null>;
  updateDishQuantity: (dishId: string, quantity: number) => Promise<Cart | null>;
  clearActiveCart: () => Promise<void>;
  clearCartError: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [cart, setCart] = useState<Cart | null>(null);
  const [loadingAuth, setLoadingAuth] = useState(true);
  const [loadingCart, setLoadingCart] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [cartError, setCartError] = useState<string | null>(null);
  const [showAuthModal, setShowAuthModal] = useState(false);
  const [activePreview, setActivePreview] = useState<OrderPreview | null>(null);

  const handleUnauthorized = useCallback(() => {
    setToken(null);
    setUser(null);
    setCart(null);
    setActivePreview(null);
    if (typeof window !== "undefined") {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
    setAuthError("Your session expired or token is invalid. Please sign in again.");
    setShowAuthModal(true);
  }, []);

  const loadSession = useCallback(
    async (rawToken: string) => {
      setLoadingAuth(true);
      setAuthError(null);
      try {
        const me = await fetchMe(rawToken);
        const c = await fetchCart(rawToken);
        setToken(rawToken);
        setUser(me);
        setCart(c);
        if (typeof window !== "undefined") {
          sessionStorage.setItem(TOKEN_STORAGE_KEY, rawToken);
        }
      } catch (err) {
        if (err instanceof APIError && err.status === 401) {
          handleUnauthorized();
        } else {
          setAuthError(err instanceof Error ? err.message : "Failed to load profile.");
        }
        throw err;
      } finally {
        setLoadingAuth(false);
      }
    },
    [handleUnauthorized]
  );

  useEffect(() => {
    const saved =
      typeof window !== "undefined" ? sessionStorage.getItem(TOKEN_STORAGE_KEY) : null;
    if (!saved) {
      setLoadingAuth(false);
      return;
    }
    loadSession(saved).catch(() => {
      // handled cleanly in loadSession
    });
  }, [loadSession]);

  const signInWithProfile = useCallback(
    async (profile: {
      diet: DietType;
      allergens: AllergenCode[];
      city: string;
      budget?: number | null;
    }) => {
      setLoadingAuth(true);
      setAuthError(null);
      try {
        const { token: newToken } = await issueEvalToken(profile);
        await loadSession(newToken);
        setActivePreview(null);
        setShowAuthModal(false);
      } catch (err) {
        setAuthError(err instanceof Error ? err.message : "Failed to sign in.");
        setLoadingAuth(false);
        throw err;
      }
    },
    [loadSession]
  );

  const signInWithToken = useCallback(
    async (rawToken: string) => {
      await loadSession(rawToken.trim());
      setActivePreview(null);
      setShowAuthModal(false);
    },
    [loadSession]
  );

  const signOut = useCallback(() => {
    setToken(null);
    setUser(null);
    setCart(null);
    setActivePreview(null);
    setAuthError(null);
    setCartError(null);
    if (typeof window !== "undefined") {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  }, []);

  const refreshCart = useCallback(async () => {
    if (!token) return;
    setLoadingCart(true);
    try {
      const updated = await fetchCart(token);
      setCart(updated);
      setCartError(null);
    } catch (err) {
      if (err instanceof APIError && err.status === 401) {
        handleUnauthorized();
      } else {
        setCartError(err instanceof Error ? err.message : "Failed to refresh cart.");
      }
    } finally {
      setLoadingCart(false);
    }
  }, [token, handleUnauthorized]);

  const addDishToCart = useCallback(
    async (dishId: string, quantity = 1): Promise<Cart | null> => {
      if (!token) {
        setShowAuthModal(true);
        return null;
      }
      setLoadingCart(true);
      setCartError(null);
      try {
        const updated = await apiAddToCart(token, dishId, quantity);
        setCart(updated);
        return updated;
      } catch (err) {
        if (err instanceof APIError && err.status === 401) {
          handleUnauthorized();
        } else if (err instanceof APIError) {
          setCartError(`${err.code}: ${err.message}`);
        } else {
          setCartError(err instanceof Error ? err.message : "Could not add item.");
        }
        return null;
      } finally {
        setLoadingCart(false);
      }
    },
    [token, handleUnauthorized]
  );

  const updateDishQuantity = useCallback(
    async (dishId: string, quantity: number): Promise<Cart | null> => {
      if (!token) return null;
      setLoadingCart(true);
      setCartError(null);
      try {
        const updated = await apiUpdateCartItem(token, dishId, quantity);
        setCart(updated);
        return updated;
      } catch (err) {
        if (err instanceof APIError && err.status === 401) {
          handleUnauthorized();
        } else if (err instanceof APIError) {
          setCartError(`${err.code}: ${err.message}`);
        } else {
          setCartError(err instanceof Error ? err.message : "Could not update cart.");
        }
        return null;
      } finally {
        setLoadingCart(false);
      }
    },
    [token, handleUnauthorized]
  );

  const clearActiveCart = useCallback(async () => {
    if (!token) return;
    setLoadingCart(true);
    setCartError(null);
    try {
      const updated = await apiClearCart(token);
      setCart(updated);
      setActivePreview(null);
    } catch (err) {
      if (err instanceof APIError && err.status === 401) {
        handleUnauthorized();
      } else {
        setCartError(err instanceof Error ? err.message : "Could not clear cart.");
      }
    } finally {
      setLoadingCart(false);
    }
  }, [token, handleUnauthorized]);

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        cart,
        loadingAuth,
        loadingCart,
        authError,
        cartError,
        showAuthModal,
        activePreview,
        setShowAuthModal,
        setActivePreview,
        signInWithProfile,
        signInWithToken,
        signOut,
        refreshCart,
        addDishToCart,
        updateDishQuantity,
        clearActiveCart,
        clearCartError: () => setCartError(null),
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
