import type {
  AllergenCode,
  Cart,
  DietType,
  Dish,
  Order,
  OrderPreview,
  Restaurant,
  SSEHandlers,
  UserProfile,
} from "./types";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");

export class APIError extends Error {
  status: number;
  code: string;
  violations?: Array<{ code: string; message: string }>;

  constructor(
    status: number,
    code: string,
    message: string,
    violations?: Array<{ code: string; message: string }>
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.violations = violations;
  }
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (!resp.ok) {
    let code = "HTTP_ERROR";
    let message = `Request failed (${resp.status})`;
    let violations: Array<{ code: string; message: string }> | undefined;
    try {
      const body = await resp.json();
      const detail = body?.detail ?? body;
      if (typeof detail === "object" && detail !== null) {
        code = String(detail.code || code);
        message = String(detail.message || message);
        violations = Array.isArray(detail.violations) ? detail.violations : undefined;
      } else if (typeof detail === "string") {
        message = detail;
      }
    } catch {
      // keep default error text
    }
    throw new APIError(resp.status, code, message, violations);
  }
  return resp.json() as Promise<T>;
}

export async function issueEvalToken(profile: {
  diet: DietType;
  allergens: AllergenCode[];
  city: string;
  budget?: number | null;
}): Promise<{ token: string }> {
  const body: Record<string, unknown> = {
    diet: profile.diet,
    allergens: profile.allergens,
    city: profile.city,
  };
  if (profile.budget && profile.budget > 0) {
    body.budget = Math.round(profile.budget);
  }
  return apiFetch<{ token: string }>("/api/eval/token", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function fetchDemoUsers(): Promise<UserProfile[]> {
  return apiFetch<UserProfile[]>("/api/v1/users/demo");
}

export function fetchMe(token: string): Promise<UserProfile> {
  return apiFetch<UserProfile>("/api/v1/users/me", {}, token);
}

export function fetchRestaurants(
  params: {
    city?: string;
    cuisine?: string;
    query?: string;
    open_only?: boolean;
    limit?: number;
  },
  token?: string | null
): Promise<{
  count: number;
  total_matching: number;
  exact_match: boolean;
  note: string | null;
  restaurants: Restaurant[];
}> {
  const qs = new URLSearchParams();
  if (params.city) qs.set("city", params.city);
  if (params.cuisine) qs.set("cuisine", params.cuisine);
  if (params.query) qs.set("query", params.query);
  qs.set("open_only", String(params.open_only ?? false));
  qs.set("limit", String(params.limit ?? 120));
  return apiFetch(`/api/v1/restaurants?${qs.toString()}`, {}, token);
}

export function fetchRestaurantMenu(
  restaurantId: string,
  token?: string | null,
  rankPreset: string = "balanced"
): Promise<{
  restaurant: Restaurant;
  can_accept_orders: boolean;
  applied_diet: string;
  effective_budget_ceiling: number | null;
  excluded_allergens: string[];
  filtered_out_count: number;
  dishes_count: number;
  dishes: Dish[];
}> {
  return apiFetch(
    `/api/v1/restaurants/${encodeURIComponent(restaurantId)}/menu?rank_preset=${encodeURIComponent(rankPreset)}&deduplicate=true`,
    {},
    token
  );
}

export function fetchCart(token: string): Promise<Cart> {
  return apiFetch<Cart>("/api/v1/cart", {}, token);
}

export function addToCart(
  token: string,
  dishId: string,
  quantity = 1
): Promise<Cart> {
  return apiFetch<Cart>(
    "/api/v1/cart/items",
    {
      method: "POST",
      body: JSON.stringify({ dish_id: dishId, quantity }),
    },
    token
  );
}

export function updateCartItem(
  token: string,
  dishId: string,
  quantity: number
): Promise<Cart> {
  return apiFetch<Cart>(
    `/api/v1/cart/items/${encodeURIComponent(dishId)}`,
    {
      method: "PATCH",
      body: JSON.stringify({ quantity }),
    },
    token
  );
}

export function clearCart(token: string): Promise<Cart> {
  return apiFetch<Cart>("/api/v1/cart", { method: "DELETE" }, token);
}

export function previewOrder(
  token: string,
  deliveryAddressId?: string | null
): Promise<OrderPreview> {
  const body = deliveryAddressId ? { delivery_address_id: deliveryAddressId } : {};
  return apiFetch<OrderPreview>(
    "/api/v1/orders/preview",
    {
      method: "POST",
      body: JSON.stringify(body),
    },
    token
  );
}

export async function confirmOrder(
  token: string,
  confirmationToken: string,
  options: { highValueAck?: boolean; idempotencyKey?: string } = {}
): Promise<
  | { status: 201; order: Order }
  | {
      status: 202;
      code: string;
      confirmation_status: string;
      computed_total: number;
      message: string;
    }
> {
  const resp = await fetch(`${API_BASE_URL}/api/v1/orders/confirm`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({
      confirmation_token: confirmationToken,
      high_value_ack: Boolean(options.highValueAck),
      place_immediately: true,
      idempotency_key: options.idempotencyKey || `ui-${crypto.randomUUID()}`,
    }),
  });
  const data = await resp.json();
  if (resp.status === 202) {
    return { status: 202, ...data };
  }
  if (!resp.ok) {
    const detail = data?.detail ?? data;
    throw new APIError(
      resp.status,
      String(detail?.code || "CONFIRM_ERROR"),
      String(detail?.message || `Confirmation failed (${resp.status})`)
    );
  }
  return { status: 201, order: data as Order };
}

export function fetchOrders(token: string): Promise<Order[]> {
  return apiFetch<Order[]>("/api/v1/orders", {}, token);
}

export function cancelOrder(
  token: string,
  orderId: string,
  reason = "Cancelled from UI"
): Promise<Order> {
  return apiFetch<Order>(
    `/api/v1/orders/${encodeURIComponent(orderId)}/cancel`,
    {
      method: "POST",
      body: JSON.stringify({ reason }),
    },
    token
  );
}

export function simulateOrderStep(token: string, orderId: string): Promise<Order> {
  return apiFetch<Order>(
    `/api/v1/orders/${encodeURIComponent(orderId)}/simulate-step`,
    { method: "POST" },
    token
  );
}

export async function streamChatSSE(
  token: string,
  payload: {
    message: string;
    thread_id?: string | null;
    confirm_action?: "confirm" | "confirm_high_value" | "reject" | null;
    delivery_address_id?: string | null;
    idempotency_key?: string | null;
  },
  handlers: SSEHandlers,
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(`${API_BASE_URL}/api/v1/chat`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      Accept: "text/event-stream",
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (!resp.ok) {
    let code = "HTTP_ERROR";
    let message = `Chat request failed (${resp.status})`;
    try {
      const body = await resp.json();
      const detail = body?.detail ?? body;
      if (detail && typeof detail === "object") {
        code = String(detail.code || code);
        message = String(detail.message || message);
      }
    } catch {
      // ignore parse error
    }
    throw new APIError(resp.status, code, message);
  }

  if (!resp.body) {
    throw new APIError(500, "NO_STREAM", "Chat endpoint returned no stream body.");
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const dispatchBlock = (block: string) => {
    const trimmed = block.trim();
    if (!trimmed) return;
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length === 0) return;
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    switch (eventName) {
      case "meta":
        handlers.onMeta?.(parsed as never);
        break;
      case "status":
        handlers.onStatus?.(parsed as never);
        break;
      case "tool_call":
        handlers.onToolCall?.(parsed as never);
        break;
      case "candidates":
        handlers.onCandidates?.(parsed as never);
        break;
      case "preview":
        handlers.onPreview?.(parsed as never);
        break;
      case "order":
        handlers.onOrder?.(parsed as never);
        break;
      case "token":
        handlers.onToken?.(parsed as never);
        break;
      case "done":
        handlers.onDone?.(parsed as never);
        break;
      case "error":
        handlers.onError?.(parsed as never);
        break;
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() || "";
    for (const part of parts) {
      dispatchBlock(part);
    }
  }
  if (buffer.trim()) {
    dispatchBlock(buffer);
  }
}
