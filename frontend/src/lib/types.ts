export type DietType = "veg" | "egg" | "eggetarian" | "nonveg" | "jain";
export type AllergenCode =
  | "dairy"
  | "egg"
  | "gluten"
  | "peanut"
  | "shellfish"
  | "soy"
  | "tree_nut";

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface UserAddress {
  id: string;
  label: string;
  address_line: string;
  city: string;
  lat: number;
  lng: number;
  is_default: boolean;
}

export interface UserProfile {
  id: string;
  display_name: string;
  diet: string;
  allergens: string[];
  default_city: string;
  default_budget: number | null;
  is_demo_profile: boolean;
  addresses: UserAddress[];
}

export interface ETABreakdown {
  prep_minutes: number;
  distance_km: number;
  travel_minutes: number;
  buffer_minutes: number;
  total_minutes: number;
  speed_kmh: number;
  used_default_city_coords: boolean;
}

export interface Restaurant {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  untrusted_data: boolean;
  security_flagged: boolean;
  security_flag_types: string[];
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  smartrank_score: number;
  estimated_eta_minutes: number;
  eta_breakdown: ETABreakdown;
}

export interface FoodGuardViolation {
  code: string;
  message: string;
  field?: string | null;
}

export interface TrustLens {
  foodguard: {
    passed: boolean;
    checks_passed: string[];
    violations: FoodGuardViolation[];
    requires_high_value_reconfirm: boolean;
  };
  smartrank: {
    total_score: number;
    preset: string;
    components: Record<string, number>;
    weights: Record<string, number>;
  };
  eta: ETABreakdown;
  disclosures: string[];
  security_notice: string | null;
}

export interface Dish {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  city?: string;
  cuisine?: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  eta_minutes: number;
  rating: number;
  smartrank_score: number;
  within_user_budget?: boolean | null;
  budget_warning?: string | null;
  orderable?: boolean;
  trust_lens?: TrustLens;
}

export interface CartItem {
  dish_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  allergens: string[];
  quantity: number;
  unit_price: number;
  line_total: number;
  prep_minutes: number;
}

export interface Cart {
  cart_id: string;
  version: number;
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_open: boolean | null;
  delivery_address_id: string | null;
  items: CartItem[];
  subtotal: number;
  delivery_fee: number;
  tax_amount: number;
  total_amount: number;
  user_budget: number | null;
  budget_exceeded: boolean;
  budget_warning: string | null;
  requires_high_value_reconfirm: boolean;
  eta: ETABreakdown | null;
  foodguard_passed: boolean;
  violations: Array<FoodGuardViolation & { dish_id: string }>;
}

export interface OrderPreview {
  confirmation_token: string;
  confirmation_status: string;
  expires_at: string;
  requires_high_value_reconfirm: boolean;
  high_value_threshold_inr: number;
  user_budget: number | null;
  budget_exceeded: boolean;
  budget_warning: string | null;
  delivery_address: {
    id: string;
    label: string;
    address_line: string;
    city: string;
  };
  restaurant: {
    id: string;
    name: string;
    city: string;
    is_open: boolean;
  };
  items: CartItem[];
  subtotal: number;
  delivery_fee: number;
  tax_amount: number;
  total_amount: number;
  eta: ETABreakdown;
  foodguard_passed: boolean;
  disclosures: string[];
}

export interface OrderItem {
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
}

export interface OrderEvent {
  event_type: string;
  from_status: string | null;
  to_status: string | null;
  actor: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface Order {
  id: string;
  order_number: string;
  user_id: string;
  restaurant_id: string;
  delivery_address_id: string;
  delivery_address_snap: string;
  status: OrderStatus;
  subtotal: number;
  delivery_fee: number;
  tax_amount: number;
  total_amount: number;
  eta_prep_minutes: number;
  eta_travel_minutes: number;
  eta_total_minutes: number;
  foodguard_passed: boolean;
  cancelled_at: string | null;
  cancel_reason: string | null;
  sim_next_transition_at: string | null;
  created_at: string;
  items: OrderItem[];
  events: OrderEvent[];
}

export interface ToolCallTrace {
  tool: string;
  summary: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolCalls?: ToolCallTrace[];
  statusSteps?: Array<{ node: string; message: string }>;
  candidates?: Dish[];
  rejectedCount?: number;
  untrustedWarnings?: Array<{ restaurant_id: string; flag_types: string[] }>;
  preview?: OrderPreview | null;
  confirmationState?: string;
  order?: Order | null;
  securityFlags?: string[];
  policyGuardTriggered?: boolean;
  isStreaming?: boolean;
  error?: string | null;
}

export interface SSEHandlers {
  onMeta?: (data: {
    thread_id: string;
    llm_provider: string;
    model: string;
    user_diet: string;
    user_city: string;
  }) => void;
  onStatus?: (data: { node: string; message: string }) => void;
  onToolCall?: (data: ToolCallTrace) => void;
  onCandidates?: (data: {
    safe_candidates: Dish[];
    rejected_count: number;
    untrusted_warnings: Array<{ restaurant_id: string; flag_types: string[] }>;
  }) => void;
  onPreview?: (data: {
    preview: OrderPreview;
    confirmation_state: string;
    requires_high_value_reconfirm: boolean;
  }) => void;
  onOrder?: (data: { order: Order }) => void;
  onToken?: (data: { text: string }) => void;
  onDone?: (data: {
    thread_id: string;
    confirmation_state: string;
    tools_used: string[];
    needs_clarification: boolean;
    security_flags: string[];
    policy_guard_triggered: boolean;
    response_text: string;
  }) => void;
  onError?: (data: { code: string; message: string }) => void;
}
