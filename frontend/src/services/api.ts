import type {
  AuthUser,
  ActivityEvent,
  ActivitySummary,
  EmailOutboxItem,
  LoginAlert,
  PasswordResetRequestItem,
} from "../types/auth";
import type {
  Dashboard,
  Investor,
  InvestorBoard,
  ManagerIncomeBoard,
  Payment,
  PaymentNudgeList,
  PaymentReport,
  Plan,
  PlanStatusReport,
  Quote,
  Settings,
  SiteStatus,
  TopupRequest,
  DocumentVault,
  PlanAgreement,
  AgreementSignatureInput,
  ClosingAgreementPreview,
  DateAgreementInput,
  DateAgreementPreview,
  AvailableBalance,
  BalanceTransferRequest,
  BalanceTransferResult,
  AdminCorrections,
  IntegrityReport,
  PlanNoticeRow,
} from "../types/investments";
import type { TutorialCatalogue } from "../types/tutorials";
import type { AssistantActionConfirmation, AssistantChatResponse } from "../types/assistant";
import type { AgreementReminderResult, PushDeliveryStatus } from "../types/push";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";
const TOKEN_KEY = "tazrim_token";
export const AUTH_EXPIRED_EVENT = "tazrim:auth-expired";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

function notifyAuthExpired() {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent(AUTH_EXPIRED_EVENT));
}

const FIELD_LABELS: Record<string, string> = {
  username: "שם משתמש",
  email: "מייל",
  phone: "טלפון",
  new_password: "סיסמה",
  investor_name: "שם",
};

function pydanticMessage(entry: Record<string, unknown>): string {
  const loc = Array.isArray(entry.loc) ? entry.loc : [];
  const field = String(loc[loc.length - 1] || "");
  let msg = String(entry.msg || "");
  msg = msg.replace(/^Value error,?\s*/i, "");
  if (field === "username") {
    return "שם משתמש חייב להכיל אותיות באנגלית / ספרות / . _ - (2–64 תווים), בלי רווחים";
  }
  if (field === "email") return "כתובת המייל לא תקינה";
  if (field === "phone") return "מספר הטלפון אינו תקין";
  if (field === "new_password") return "הסיסמה חייבת להכיל לפחות 8 תווים";
  const label = FIELD_LABELS[field];
  return label && msg ? `${label}: ${msg}` : msg || "בקשה נכשלה";
}

function formatApiError(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) =>
        item && typeof item === "object"
          ? pydanticMessage(item as Record<string, unknown>)
          : String(item),
      )
      .filter(Boolean)
      .join(" · ");
  }
  if (detail && typeof detail === "object") {
    const rec = detail as Record<string, unknown>;
    if (typeof rec.message === "string") return rec.message;
    if (typeof rec.detail === "string") return rec.detail;
    return JSON.stringify(detail);
  }
  return "בקשה נכשלה";
}

async function request<T>(path: string, init?: RequestInit, auth = true, authToken?: string | null, expireSession = true): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  const requestToken = auth ? authToken === undefined ? getToken() : authToken : null;
  if (requestToken) headers.Authorization = `Bearer ${requestToken}`;

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
    });
  } catch {
    throw new Error("אין חיבור לשרת — בדקו את הרשת או נסו שוב בעוד רגע");
  }

  if (response.status === 401 && auth && expireSession && getToken() === requestToken) {
    setToken(null);
    notifyAuthExpired();
  }

  if (!response.ok) {
    let detail: unknown = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? body.error?.message ?? body.error?.details ?? body;
    } catch {
      /* ignore */
    }
    throw new Error(formatApiError(detail));
  }

  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  pushConfig: () => request<{ enabled: boolean; public_key: string | null; require_notifications: boolean; allow_skip?: boolean }>("/api/v1/push/config"),
  pushSubscribe: (body: { endpoint: string; keys: { p256dh: string; auth: string } }) =>
    request<{ subscribed: boolean }>("/api/v1/push/subscriptions", { method: "POST", body: JSON.stringify(body) }),
  pushUnsubscribe: (body: { endpoint: string }, authToken?: string | null) =>
    request<void>("/api/v1/push/subscriptions", { method: "DELETE", body: JSON.stringify(body) }, true, authToken, false),
  pushSubscriptionStatus: (endpoint: string) =>
    request<{ subscribed: boolean }>("/api/v1/push/subscriptions/status", { method: "POST", body: JSON.stringify({ endpoint }) }),
  pushUnsubscribeAll: () => request<void>("/api/v1/push/subscriptions/all", { method: "DELETE" }),
  pushTest: (body: { endpoint: string }, signal?: AbortSignal) =>
    request<{ queued: boolean; delivery_id: number }>("/api/v1/push/test", { method: "POST", body: JSON.stringify(body), signal }),
  pushDeliveryStatus: (body: { endpoint: string; delivery_id?: number }, signal?: AbortSignal) =>
    request<PushDeliveryStatus>("/api/v1/push/delivery-status", { method: "POST", body: JSON.stringify(body), signal }),
  remindAgreement: (id: number, body: { document_hash: string }, signal?: AbortSignal) =>
    request<AgreementReminderResult>(`/api/v1/push/agreements/${id}/reminder`, { method: "POST", body: JSON.stringify(body), signal }),
  tutorials: () => request<TutorialCatalogue>("/api/v1/tutorials"),
  agreements: (investorId: number) => request<PlanAgreement[]>(`/api/v1/investments/investors/${investorId}/agreements`),
  notices: (investorId: number) => request<PlanNoticeRow[]>(`/api/v1/investments/investors/${investorId}/notices`),
  cancelNotice: (investorId: number, noticeId: number, reason?: string) => request<PlanNoticeRow>(`/api/v1/investments/investors/${investorId}/notices/${noticeId}/cancel`, {method: "POST", body: JSON.stringify({reason: reason || null})}),
  reviseAgreement: (id: number, body: Record<string, unknown>) => request<PlanAgreement>(`/api/v1/investments/agreements/${id}/revise`, {method: "POST", body: JSON.stringify(body)}),
  reverseWalletEntry: (investorId: number, entryId: number, reason: string) => request<{reversed_entry_id: number}>(`/api/v1/investments/investors/${investorId}/wallet/entries/${entryId}/reverse`, {method: "POST", body: JSON.stringify({reason})}),
  adminCorrections: () => request<AdminCorrections>("/api/v1/investments/admin/corrections"),
  adminIntegrity: () => request<IntegrityReport>("/api/v1/investments/admin/integrity"),
  agreement: (id: number) => request<PlanAgreement>(`/api/v1/investments/agreements/${id}`),
  signOwnAgreement: (id: number, body: AgreementSignatureInput) => request<PlanAgreement>(`/api/v1/investments/agreements/${id}/sign`, {method: "POST", body: JSON.stringify(body)}),
  agreementLink: (id: number) => request<{token: string}>(`/api/v1/investments/agreements/${id}/link`, {method: "POST"}),
  cancelAgreement: (id: number, reason?: string) => request<PlanAgreement>(`/api/v1/investments/agreements/${id}/cancel`, {method: "POST", body: JSON.stringify({reason: reason || null})}),
  createNotice: (id: number, body: {purpose: string; requested_on?: string; notes?: string}) => request<{id: number; eligible_on: string}>(`/api/v1/investments/investors/${id}/notices`, {method: "POST", body: JSON.stringify(body)}),
  openAgreement: (body: Record<string, unknown>) => request<PlanAgreement>("/api/v1/investments/agreements/open", {method: "POST", body: JSON.stringify(body)}),
  previewDateAmendment: (id: number, body: DateAgreementInput) => request<DateAgreementPreview>(`/api/v1/investments/plans/${id}/date-amendment-preview`, {method: "POST", body: JSON.stringify(body)}),
  prepareDateAmendment: (id: number, body: DateAgreementInput & {reviewed_document_hash: string}) => request<PlanAgreement>(`/api/v1/investments/plans/${id}/date-amendment`, {method: "POST", body: JSON.stringify(body)}),
  previewAgreementReplacement: (id: number, body: DateAgreementInput) => request<DateAgreementPreview>(`/api/v1/investments/agreements/${id}/replacement-preview`, {method: "POST", body: JSON.stringify(body)}),
  prepareAgreementReplacement: (id: number, body: DateAgreementInput & {reviewed_document_hash: string}) => request<PlanAgreement>(`/api/v1/investments/agreements/${id}/replacement`, {method: "POST", body: JSON.stringify(body)}),
  previewClosingAgreement: (id: number, requestedOn: string, purpose: "withdraw" | "renew" = "withdraw") => request<ClosingAgreementPreview>(`/api/v1/investments/plans/${id}/closing-preview`, {method: "POST", body: JSON.stringify({requested_on: requestedOn, purpose})}),
  closingAgreement: (id: number, noticeId: number, reviewedHash: string) => request<PlanAgreement>(`/api/v1/investments/plans/${id}/closing-agreement`, {method: "POST", body: JSON.stringify({notice_id: noticeId, reviewed_document_hash: reviewedHash})}),
  publicAgreement: (token: string) => request<PlanAgreement>("/api/v1/investments/agreement-public/read", {method: "POST", body: JSON.stringify({token})}),
  signAgreement: (body: {token: string; password: string; typed_name: string; signature_png: string; accepted_terms: boolean; document_hash: string}) => request<PlanAgreement>("/api/v1/investments/agreement-public/sign", {method: "POST", body: JSON.stringify(body)}),
  login: (username: string, password: string) =>
    request<{ access_token: string; user: AuthUser }>(
      "/api/v1/auth/login",
      { method: "POST", body: JSON.stringify({ username, password }) },
      false,
    ),
  requestPasswordReset: (username: string, note?: string) =>
    request<{ message: string }>(
      "/api/v1/auth/request-password-reset",
      { method: "POST", body: JSON.stringify({ username, note }) },
      false,
    ),
  passwordResetRequests: (pendingOnly = true) =>
    request<PasswordResetRequestItem[]>(
      `/api/v1/auth/password-reset-requests${pendingOnly ? "?pending_only=true" : ""}`,
    ),
  fulfillPasswordReset: (id: number, new_password: string) =>
    request<PasswordResetRequestItem>(
      `/api/v1/auth/password-reset-requests/${id}/fulfill`,
      { method: "POST", body: JSON.stringify({ new_password }) },
    ),
  rejectPasswordReset: (id: number) =>
    request<PasswordResetRequestItem>(
      `/api/v1/auth/password-reset-requests/${id}/reject`,
      { method: "POST" },
    ),
  setUserPassword: (id: number, new_password: string) =>
    request<AuthUser>(`/api/v1/auth/users/${id}/password`, {
      method: "POST",
      body: JSON.stringify({ new_password }),
    }),
  changeOwnPassword: async (current_password: string, new_password: string) => {
    const result = await request<AuthUser & { access_token?: string | null }>("/api/v1/auth/me/password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    });
    // Other sessions end with the old password; keep this one signed in.
    if (result.access_token) setToken(result.access_token);
    return result;
  },
  updateOwnProfile: (body: {
    email?: string | null;
    phone?: string | null;
    current_password?: string;
    new_password?: string;
  }) =>
    request<AuthUser>("/api/v1/auth/me", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  me: () => request<AuthUser>("/api/v1/auth/me"),
  users: () => request<AuthUser[]>("/api/v1/auth/users"),
  updateUser: (
    id: number,
    body: Partial<{
      username: string;
      email: string | null;
      phone: string | null;
      role: string;
      is_active: boolean;
      investor_name: string;
      new_password: string;
    }>,
  ) =>
    request<AuthUser>(`/api/v1/auth/users/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  createAccessUser: (body: {
    name: string;
    username: string;
    password: string;
    email?: string;
    role: string;
    phone?: string;
    notes?: string;
  }) =>
    request<AuthUser>("/api/v1/auth/users", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteUser: (id: number) =>
    request<void>(`/api/v1/auth/users/${id}`, { method: "DELETE" }),
  loginAlerts: (unreadOnly = false) =>
    request<LoginAlert[]>(
      `/api/v1/auth/login-alerts${unreadOnly ? "?unread_only=true" : ""}`,
    ),
  markAlertRead: (id: number) =>
    request<LoginAlert>(`/api/v1/auth/login-alerts/${id}/read`, { method: "POST" }),
  markAllAlertsRead: () =>
    request<{ message: string }>("/api/v1/auth/login-alerts/read-all", {
      method: "POST",
    }),
  activity: (params?: {
    unreadOnly?: boolean;
    kind?: string;
    group?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.unreadOnly) qs.set("unread_only", "true");
    if (params?.kind) qs.set("kind", params.kind);
    if (params?.group) qs.set("group", params.group);
    if (params?.limit != null) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<ActivityEvent[]>(`/api/v1/auth/activity${suffix}`);
  },
  activitySummary: () => request<ActivitySummary>("/api/v1/auth/activity/summary"),
  markActivityRead: (id: number) =>
    request<ActivityEvent>(`/api/v1/auth/activity/${id}/read`, { method: "POST" }),
  markAllActivityRead: (params?: { kind?: string; group?: string }) => {
    const qs = new URLSearchParams();
    if (params?.kind) qs.set("kind", params.kind);
    if (params?.group) qs.set("group", params.group);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<{ message: string }>(`/api/v1/auth/activity/read-all${suffix}`, {
      method: "POST",
    });
  },
  emailOutbox: () => request<EmailOutboxItem[]>("/api/v1/auth/email-outbox"),

  dashboard: (params?: { investor_id?: number | null }) => {
    const qs = new URLSearchParams();
    if (params?.investor_id != null) qs.set("investor_id", String(params.investor_id));
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<Dashboard>(`/api/v1/investments/dashboard${suffix}`);
  },
  managerIncome: () =>
    request<ManagerIncomeBoard>("/api/v1/investments/manager-income"),
  /** The signed-in investor's own board; the admin may pass an investor id to preview it. */
  investorBoard: (investorId?: number | null) =>
    request<InvestorBoard>(
      `/api/v1/investments/investor-board${investorId != null ? `?investor_id=${investorId}` : ""}`,
    ),
  settings: () => request<Settings>("/api/v1/investments/settings"),
  siteStatus: () => request<SiteStatus>("/api/v1/investments/site-status"),
  announcePublicUrl: () =>
    request<{ sent: boolean; detail: string; public_url?: string | null }>(
      "/api/v1/investments/announce-public-url",
      { method: "POST" },
    ),
  updateSettings: (
    body: Partial<Settings> & {
      assistant_api_key?: string | null;
      assistant_provider?: string;
    },
  ) =>
    request<Settings>("/api/v1/investments/settings", {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  investors: () => request<Investor[]>("/api/v1/investments/investors"),
  createInvestor: (body: {
    name: string;
    phone?: string;
    notes?: string;
    is_manager?: boolean;
    username?: string;
    password?: string;
    email?: string;
  }) =>
    request<Investor>("/api/v1/investments/investors", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateInvestor: (
    id: number,
    body: Partial<{ name: string; phone: string; notes: string; is_manager: boolean }>,
  ) =>
    request<Investor>(`/api/v1/investments/investors/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  plans: (params?: { investor_id?: number; status?: string }) => {
    const qs = new URLSearchParams();
    if (params?.investor_id != null) qs.set("investor_id", String(params.investor_id));
    if (params?.status) qs.set("status", params.status);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<Plan[]>(`/api/v1/investments/plans${suffix}`);
  },
  createPlan: (body: {
    investor_id: number;
    principal: number;
    additional_funds?: number;
    operation_key?: string;
    plan_type?: string;
    monthly_rate_percent: number;
    savings_rate_percent?: number;
    manager_fee_percent: number;
    manager_savings_rate_percent?: number;
    start_date: string;
    duration_months: number;
    notes?: string;
    generate_schedule?: boolean;
  }) =>
    request<Plan>("/api/v1/investments/plans", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updatePlan: (
    id: number,
    body: Partial<{
      principal: number;
      plan_type: string;
      monthly_rate_percent: number;
      savings_rate_percent: number;
      manager_fee_percent: number;
      manager_savings_rate_percent: number;
      start_date: string;
      duration_months: number;
      status: string;
      notes: string;
      regenerate_schedule: boolean;
    }>,
  ) =>
    request<Plan>(`/api/v1/investments/plans/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  closePlan: (id: number) => request<Plan>(`/api/v1/investments/plans/${id}/close`, { method: "POST" }),
  depositBalance: (id: number, amount: number, operationKey: string) => request<{balance_after: number}>(`/api/v1/investments/investors/${id}/wallet/deposit`, {
    method: "POST", body: JSON.stringify({amount, operation_key: operationKey}),
  }),
  withdrawBalance: (id: number, amount: number, operationKey: string, requestedOn?: string) => request<{balance_after: number}>(`/api/v1/investments/investors/${id}/wallet/withdraw`, {
    method: "POST", body: JSON.stringify({amount, operation_key: operationKey, ...(requestedOn ? {requested_on: requestedOn} : {})}),
  }),
  transferBalance: (id: number, body: BalanceTransferRequest) => request<BalanceTransferResult>(`/api/v1/investments/investors/${id}/wallet/transfer`, {
    method: "POST", body: JSON.stringify(body),
  }),
  wallet: (id: number) => request<AvailableBalance>(`/api/v1/investments/investors/${id}/wallet`),
  planStatusReport: (id: number, params?: { year?: number }) => {
    const q =
      params?.year != null ? `?year=${encodeURIComponent(String(params.year))}` : "";
    return request<PlanStatusReport>(
      `/api/v1/investments/plans/${id}/status-report${q}`,
    );
  },
  syncPaymentAmounts: (params?: { year?: number; investor_id?: number }) => {
    const q = new URLSearchParams();
    if (params?.year != null) q.set("year", String(params.year));
    if (params?.investor_id != null) q.set("investor_id", String(params.investor_id));
    const suffix = q.toString() ? `?${q}` : "";
    return request<{ year: number | null; synced: unknown[]; count: number }>(
      `/api/v1/investments/sync-payment-amounts${suffix}`,
      { method: "POST" },
    );
  },
  deletePlan: (id: number) =>
    request<void>(`/api/v1/investments/plans/${id}`, {
      method: "DELETE",
    }),
  topupRequests: (params?: { status?: string; investor_id?: number }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.investor_id != null) qs.set("investor_id", String(params.investor_id));
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<TopupRequest[]>(`/api/v1/investments/investment-requests${suffix}`);
  },
  topupRequest: (id: number) =>
    request<TopupRequest>(`/api/v1/investments/investment-requests/${id}`),
  createTopupRequest: (body: { amount: number; notes?: string; investor_id?: number }) =>
    request<TopupRequest>("/api/v1/investments/investment-requests", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  cancelTopupRequest: (id: number, notes?: string) =>
    request<TopupRequest>(`/api/v1/investments/investment-requests/${id}/cancel`, {
      method: "POST",
      body: JSON.stringify({ notes: notes || null }),
    }),
  rejectTopupRequest: (id: number, notes?: string) =>
    request<TopupRequest>(`/api/v1/investments/investment-requests/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ notes: notes || null }),
    }),
  approveTopupRequest: (
    id: number,
    body: {
      principal?: number;
      plan_type?: string;
      monthly_rate_percent: number;
      savings_rate_percent?: number;
      manager_fee_percent: number;
      start_date: string;
      duration_months: number;
      notes?: string;
      generate_schedule?: boolean;
    },
  ) =>
    request<TopupRequest>(`/api/v1/investments/investment-requests/${id}/approve`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  signTopupRequest: (
    id: number,
    body: { typed_name: string; signature_png: string; accepted_terms: boolean },
  ) =>
    request<TopupRequest>(`/api/v1/investments/investment-requests/${id}/sign`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  reverseTopupRequest: (id: number, notes?: string) =>
    request<TopupRequest>(`/api/v1/investments/investment-requests/${id}/reverse`, {
      method: "POST",
      body: JSON.stringify({ notes: notes || null }),
    }),
  withdrawSavings: (planId: number, body: { amount: number; notes?: string }) =>
    request<{
      action: {
        id: number;
        action_type: string;
        amount: number;
        principal_after?: number | null;
        available_after?: number | null;
        created_at: string;
        notes?: string | null;
      };
      plan: Plan;
    }>(`/api/v1/investments/plans/${planId}/savings/withdraw`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  transferSavingsToPrincipal: (
    planId: number,
    body: { amount: number; notes?: string },
  ) =>
    request<{
      action: {
        id: number;
        action_type: string;
        amount: number;
        principal_after?: number | null;
        available_after?: number | null;
        created_at: string;
        notes?: string | null;
      };
      plan: Plan;
    }>(`/api/v1/investments/plans/${planId}/savings/transfer-to-principal`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  settleSavings: (
    planId: number,
    body: {
      action_type: "withdraw" | "transfer_to_principal";
      amount: number;
      outcome: "close_plan" | "continue_new_track";
      notes?: string;
      withdraw_remaining?: boolean;
      compound_savings?: boolean;
      include_monthly_cash?: boolean;
      monthly_rate_percent?: number;
      savings_rate_percent?: number;
      manager_fee_percent?: number;
      new_principal?: number;
      new_duration_months?: number;
      new_start_date?: string;
    },
  ) =>
    request<{
      outcome: string;
      action: {
        id: number;
        action_type: string;
        amount: number;
        principal_after?: number | null;
        available_after?: number | null;
        created_at: string;
        notes?: string | null;
      };
      residual_action?: {
        id: number;
        action_type: string;
        amount: number;
      } | null;
      closed_plan: Plan;
      new_plan?: Plan | null;
    }>(`/api/v1/investments/plans/${planId}/savings/settle`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  removeFromCalendarYear: (year: number, investor_id: number) =>
    request<{
      year: number;
      investor_id: number;
      deleted_plan_ids: number[];
      deleted_count: number;
    }>(
      `/api/v1/investments/remove-from-calendar-year?year=${year}&investor_id=${investor_id}`,
      { method: "POST" },
    ),
  payments: (params?: {
    investor_id?: number;
    plan_id?: number;
    status?: string;
    year?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.investor_id != null) qs.set("investor_id", String(params.investor_id));
    if (params?.plan_id != null) qs.set("plan_id", String(params.plan_id));
    if (params?.status) qs.set("status", params.status);
    if (params?.year != null) qs.set("year", String(params.year));
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<Payment[]>(`/api/v1/investments/payments${suffix}`);
  },
  paymentReport: (year: number, investor_id?: number) => {
    const qs = new URLSearchParams({ year: String(year) });
    if (investor_id != null) qs.set("investor_id", String(investor_id));
    return request<PaymentReport>(`/api/v1/investments/payment-report?${qs}`);
  },
  openCalendarYear: (year: number) =>
    request<{
      year: number;
      created_count: number;
      skipped_count: number;
      created: Array<Record<string, unknown>>;
      skipped: Array<Record<string, unknown>>;
    }>(`/api/v1/investments/open-calendar-year?year=${year}`, { method: "POST" }),
  markYearPaid: (year: number, investor_id?: number) => {
    const qs = new URLSearchParams({ year: String(year) });
    if (investor_id != null) qs.set("investor_id", String(investor_id));
    return request<{
      year: number;
      marked_count: number;
      awaiting_count: number;
      auto_paid_count: number;
    }>(`/api/v1/investments/payments/mark-year-paid?${qs}`, { method: "POST" });
  },
  alignCalendarYear: (year?: number) => {
    const qs = year != null ? `?year=${year}` : "";
    return request<{ aligned: Array<Record<string, unknown>>; count: number }>(
      `/api/v1/investments/align-calendar-year${qs}`,
      { method: "POST" },
    );
  },
  updatePayment: (
    id: number,
    body: Partial<{
      status: string;
      paid_at: string;
      investor_amount: number;
      manager_amount: number;
      notes: string;
    }>,
  ) =>
    request<Payment>(`/api/v1/investments/payments/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  confirmPayment: (id: number) =>
    request<Payment>(`/api/v1/investments/payments/${id}/confirm`, {
      method: "POST",
    }),
  paymentConfirmationNudges: () =>
    request<PaymentNudgeList>("/api/v1/investments/payments/confirmation-nudges"),
  confirmPaymentOnBehalf: (id: number, note: string) =>
    request<Payment>(`/api/v1/investments/payments/${id}/confirm-on-behalf`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  rejectPayment: (id: number) =>
    request<Payment>(`/api/v1/investments/payments/${id}/reject`, {
      method: "POST",
    }),
  quotes: () => request<Quote[]>("/api/v1/investments/quotes"),
  quote: (id: number) => request<Quote>(`/api/v1/investments/quotes/${id}`),
  documents: (investor_id?: number) => {
    const qs =
      investor_id != null ? `?investor_id=${encodeURIComponent(String(investor_id))}` : "";
    return request<DocumentVault>(`/api/v1/investments/documents${qs}`);
  },
  createQuote: (body: {
    prospect_name: string;
    phone?: string;
    access_username?: string;
    access_password?: string;
    start_date?: string;
    principal: number;
    plan_type?: string;
    monthly_rate_percent: number;
    savings_rate_percent?: number;
    manager_fee_percent: number;
    duration_months: number;
    notes?: string;
  }) =>
    request<Quote>("/api/v1/investments/quotes", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateQuote: (
    id: number,
    body: Partial<{
      prospect_name: string;
      phone: string | null;
      access_username: string | null;
      access_password: string | null;
      start_date: string | null;
      principal: number;
      plan_type: string;
      monthly_rate_percent: number;
      savings_rate_percent: number;
      manager_fee_percent: number;
      duration_months: number;
      notes: string;
      status: string;
    }>,
  ) =>
    request<Quote>(`/api/v1/investments/quotes/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteQuote: (id: number) =>
    request<void>(`/api/v1/investments/quotes/${id}`, {
      method: "DELETE",
    }),
  convertQuote: (
    id: number,
    body: {
      notice_requested_on?: string;
      start_date?: string;
      phone?: string;
      notes?: string;
      username?: string;
      password?: string;
      email?: string;
    },
  ) =>
    request<PlanAgreement>(`/api/v1/investments/quotes/${id}/convert`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  assistantStatus: () =>
    request<{
      configured: boolean;
      provider: string;
      api_key_set: boolean;
      api_key_hint?: string | null;
    }>("/api/v1/assistant/status"),
  assistantChat: (body: {
    message: string;
    history: Array<{ role: "user" | "assistant"; content: string }>;
  }) =>
    request<AssistantChatResponse>("/api/v1/assistant/chat", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  assistantConfirmAction: (body: { token: string }) =>
    request<AssistantActionConfirmation>("/api/v1/assistant/actions/confirm", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  assistantOpening: () =>
    request<{
      greeting: string;
      suggestions: Array<{ label: string; message: string }>;
      cta?: { href: string; label: string } | null;
      role: string;
      tips: string[];
      configured: boolean;
    }>("/api/v1/assistant/opening"),
  assistantEndSession: (body: {
    history: Array<{ role: "user" | "assistant"; content: string }>;
  }) =>
    request<{ summary: string; notified: boolean; detail: string }>(
      "/api/v1/assistant/end-session",
      { method: "POST", body: JSON.stringify(body) },
    ),
  assistantPortfolioBrief: () =>
    request<{
      investor_name: string;
      active_principal: number;
      monthly_cash: number;
      monthly_savings: number;
      current_savings_balance: number;
      lifetime_cash_paid: number;
      cash_rate_percent: number;
      savings_rate_percent: number;
      plans: Array<{
        plan_id: number;
        status: string;
        plan_type: string;
        principal: number;
        cash_rate_percent: number;
        savings_rate_percent: number;
        monthly_cash: number;
        monthly_savings: number;
        current_savings: number;
        months_elapsed: number;
        duration_months: number;
      }>;
    }>("/api/v1/assistant/portfolio-brief"),
  assistantWhatIf: (extra_principal: number) =>
    request<Record<string, unknown>>("/api/v1/assistant/what-if", {
      method: "POST",
      body: JSON.stringify({ extra_principal }),
    }),
};
