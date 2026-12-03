export type Investor = {
  id: number;
  name: string;
  is_manager: boolean;
  phone?: string | null;
  notes?: string | null;
  created_at: string;
  active_principal: number;
  available_balance?: number;
  monthly_payout: number;
  monthly_cash?: number;
  monthly_savings?: number;
  monthly_total?: number;
  cash_rate_percent?: number;
  savings_rate_percent?: number;
  current_savings_balance?: number;
  projected_savings_balance?: number;
  active_plans_count?: number;
  plan_types?: string[];
  months_in_program: number;
  plans_count: number;
  access_username?: string | null;
  access_password?: string | null;
  access_email?: string | null;
  access_role?: string | null;
  has_login?: boolean;
};

export type AvailableBalanceEntry = {
  id: number;
  plan_id: number | null;
  type: string;
  amount: number;
  balance_after: number;
  created_at: string;
  counterparty_name?: string | null;
  counterparty_investor_id?: number | null;
  transfer_id?: string | null;
  notes?: string | null;
  /** Admin only: the movement was already undone by a compensating entry. */
  reversed?: boolean;
  /** Admin only: the movement can be undone right now. */
  reversible?: boolean;
  reversal_blocked_reason?: string | null;
};

export type AvailableBalance = {
  available_balance: number;
  entries: AvailableBalanceEntry[];
  /** Managers only: earliest date an active withdrawal request allows a withdrawal. */
  withdrawal_eligible_on?: string | null;
};

export type PlanNoticeRow = {
  id: number;
  purpose: "withdraw" | "renew" | "new" | string;
  requested_on: string;
  eligible_on: string;
  notes: string | null;
  created_at?: string | null;
  cancelled_at?: string | null;
  cancellable?: boolean;
  cancel_blocked_reason?: string | null;
};

export type CorrectionPayment = {
  id: number; plan_id: number; investor_id: number; investor_name: string; month_number: number;
  due_date: string; paid_at: string | null; status: string; investor_amount: number;
  confirmation_requested_at: string | null; plan_closed: boolean;
};

export type IntegrityReport = {
  checked_at: string; investors: number; plans: number; payments: number; errors: number; warnings: number;
  issues: {severity: "error" | "warning"; area: string; investor_name: string; title: string; details: string; href: string | null}[];
};

export type AdminCorrections = {
  is_system_admin: boolean;
  wallet_window_days: number;
  confirmed_window_days: number;
  wallet: {id: number; investor_id: number | null; investor_name: string; type: string; amount: number;
    counterparty_name: string | null; created_at: string; notes: string | null; reversible: boolean; blocked_reason: string | null}[];
  agreements: {id: number; investor_id: number; investor_name: string; kind: "open" | "close" | "amend_dates"; title: string;
    plan_id: number | null; created_at: string; expires_at: string; expired: boolean; can_cancel: boolean; can_revise: boolean;
    principal?: number | null}[];
  notices: {id: number; investor_id: number; investor_name: string; purpose: string; requested_on: string; eligible_on: string;
    created_at: string; cancellable: boolean; blocked_reason: string | null}[];
  awaiting_payments: CorrectionPayment[];
  confirmed_payments: CorrectionPayment[];
  topups: {id: number; investor_id: number; investor_name: string; amount: number; status: string; created_at: string}[];
};

export type BalanceTransferRequest = {
  recipient_investor_id: number;
  amount: number;
  operation_key: string;
  request_confirmed: true;
  expected_source_balance: number;
  notes?: string;
};

export type BalanceTransferResult = {
  transfer_id: string;
  source_investor_id: number;
  recipient_investor_id: number;
  amount: number;
  source_balance_after: number;
  recipient_balance_after: number;
};

export type VaultDocumentKind = "contract" | "agreement" | "quote" | "monthly" | "yearly";

export type PlanAgreement = {
  id: number; investor_id: number; plan_id: number | null; kind: "open" | "close" | "amend_dates";
  status: "pending" | "signed" | "cancelled";
  snapshot: {version: number; title: string; investor_name: string; manager_name: string;
    terms: Record<string, string | number | null>; clauses: string[]; notice_requested_on: string;
    amendment_notes?: string; replacement_notes?: string; supersedes_agreement_id?: number};
  document_hash: string; created_at: string; expires_at: string; signed_at: string | null;
  signed_name: string | null; signature_png: string | null; token?: string;
  execution_details?: Record<string, string | number | boolean> | null;
  /** Managers only: the full private terms (incl. management fee) used to revise a draft. */
  private_terms?: Record<string, string | number | boolean | null> | null;
};

export type AgreementSignatureInput = {
  password: string;
  typed_name: string;
  signature_png: string;
  accepted_terms: boolean;
  document_hash: string;
};

export type ClosingAgreementPreview = {
  kind: "close";
  snapshot: PlanAgreement["snapshot"];
  document_hash: string;
  eligible_on: string;
  can_prepare: boolean;
  calculated_on: string;
};

export type DateAgreementInput = {start_date: string; notes?: string};
export type DateAgreementPreview = {
  kind: "open" | "amend_dates";
  snapshot: PlanAgreement["snapshot"];
  document_hash: string;
  can_prepare: boolean;
  calculated_on: string;
};

export type VaultDocument = {
  id: string;
  kind: VaultDocumentKind;
  title: string;
  subtitle?: string | null;
  issued_at?: string | null;
  source_id?: number | null;
  period?: string | null;
  amount?: number | null;
};

export type DocumentVault = {
  investor_id: number;
  investor_name: string;
  documents: VaultDocument[];
};

export type PlanType = "monthly" | "savings" | "hybrid";

export type Plan = {
  id: number;
  investor_id: number;
  investor_name: string;
  principal: number;
  plan_type: PlanType | string;
  monthly_rate_percent: number;
  savings_rate_percent: number;
  manager_fee_percent?: number;
  manager_savings_rate_percent?: number;
  monthly_manager_savings?: number;
  accrued_manager_savings?: number;
  closed_on?: string | null;
  closing_principal?: number | null;
  closing_savings?: number | null;
  start_date: string;
  first_payment_date?: string | null;
  date_terms_locked?: boolean;
  can_amend_dates?: boolean;
  date_amendment_pending?: boolean;
  track_end_date?: string | null;
  duration_months: number;
  status: string;
  notes?: string | null;
  created_at: string;
  monthly_investor_payout: number;
  monthly_manager_fee?: number;
  monthly_savings_accrual: number;
  projected_savings_balance: number;
  current_savings_balance?: number;
  rollover_savings_balance?: number;
  accrued_savings_balance?: number;
  savings_redeemed_total?: number;
  successor_plan_id?: number | null;
  source_request_id?: number | null;
  cooling_off_until?: string | null;
  cooling_off_days_left?: number;
  can_cancel_investment?: boolean;
  total_cash_payout: number;
  total_investor_payout: number;
  total_manager_fee?: number;
  annual_investor_payout: number;
  months_elapsed: number;
  months_remaining: number;
  paid_count: number;
  paid_investor_total: number;
  paid_manager_total?: number;
};

export type PlanStatusMonth = {
  month_number: number;
  due_date: string;
  cash_amount: number;
  manager_amount?: number;
  savings_accrual: number;
  cumulative_cash: number;
  cumulative_savings: number;
  compounded: boolean;
  status: string;
  payment_id?: number | null;
};

export type PlanStatusReport = {
  plan_id: number;
  investor_id: number;
  investor_name: string;
  plan_type: string;
  principal: number;
  start_date: string;
  duration_months: number;
  monthly_cash: number;
  monthly_savings_accrual: number;
  projected_savings_balance: number;
  paid_cash_total: number;
  current_savings_balance: number;
  months: PlanStatusMonth[];
};

export type Payment = {
  id: number;
  plan_id: number;
  investor_id: number;
  investor_name: string;
  month_number: number;
  due_date: string;
  investor_amount: number;
  manager_amount: number;
  status: string;
  date_amendment_pending?: boolean;
  paid_at?: string | null;
  confirmation_requested_at?: string | null;
  notes?: string | null;
  /** The admin confirmed receipt for the investor (e.g. by phone). */
  confirmed_on_behalf?: boolean;
  confirmation_note?: string | null;
  /** One-time catch-up included in this payment (principal correction). */
  catch_up_amount?: number | null;
};

export type PaymentNudge = {
  id: number;
  plan_id: number;
  investor_id: number;
  investor_name: string;
  investor_phone?: string | null;
  due_date: string;
  investor_amount: number;
  status: string;
  confirmation_requested_at?: string | null;
  business_days_waiting: number;
  href: string;
  has_phone: boolean;
};

export type PaymentNudgeList = {
  items: PaymentNudge[];
  after_business_days: number;
  calendar: string;
};

export type Quote = {
  id: number;
  prospect_name: string;
  phone?: string | null;
  access_username?: string | null;
  access_password?: string | null;
  start_date?: string | null;
  first_payment_date?: string | null;
  principal: number;
  plan_type: PlanType | string;
  monthly_rate_percent: number;
  savings_rate_percent: number;
  manager_fee_percent: number;
  duration_months: number;
  notes?: string | null;
  status: string;
  converted_investor_id?: number | null;
  created_at: string;
  monthly_investor_payout: number;
  monthly_manager_fee: number;
  monthly_savings_accrual: number;
  projected_savings_balance: number;
  total_cash_payout: number;
  total_investor_payout: number;
  total_manager_fee: number;
  annual_investor_payout: number;
};

export type Settings = {
  default_monthly_rate_percent: number;
  default_manager_fee_percent: number;
  default_duration_months: number;
  currency_symbol: string;
  manager_display_name: string;
  site_updating: boolean;
  site_updating_message: string;
  slack_webhook_url?: string | null;
  assistant_provider?: string;
  assistant_api_key_set?: boolean;
  assistant_api_key_hint?: string | null;
};

export type SiteStatus = {
  site_updating: boolean;
  site_updating_message: string;
  public_url?: string | null;
  data_store?: "sqlite" | "postgres" | string;
  data_persistent?: boolean;
};

export type Dashboard = {
  available_balance?: number;
  scope_investor_id?: number | null;
  total_principal: number;
  monthly_investor_payouts: number;
  monthly_cash_payouts?: number;
  monthly_savings_accruals?: number;
  monthly_investor_total?: number;
  current_savings_total?: number;
  projected_savings_total?: number;
  monthly_manager_fees: number;
  monthly_manager_own_payout: number;
  monthly_manager_own_savings?: number;
  monthly_manager_own_total?: number;
  monthly_manager_total: number;
  ytd_investor_paid: number;
  ytd_manager_earned: number;
  lifetime_investor_paid: number;
  lifetime_manager_earned: number;
  active_investors: number;
  active_plans: number;
  upcoming_payments: Payment[];
  recent_payments: Payment[];
  investors_summary: Investor[];
};

export type PaymentTotals = {
  planned_investor: number;
  paid_investor: number;
  planned_manager: number;
  paid_manager: number;
  paid_count: number;
  scheduled_count: number;
  awaiting_count: number;
  skipped_count: number;
  total_count: number;
  savings_to_date?: number;
  savings_to_track_end?: number;
};

export type PaymentReport = {
  year: number;
  available_years: number[];
  yearly: PaymentTotals;
  lifetime: PaymentTotals;
};

export type ManagerIncomePlanFee = {
  plan_id: number;
  plan_type: string;
  principal: number;
  manager_fee_percent: number;
  monthly_fee: number;
};

export type ManagerIncomeInvestor = {
  investor_id: number;
  investor_name: string;
  principal: number;
  monthly_fee: number;
  monthly_savings?: number;
  accrued_savings?: number;
  paid_cash?: number;
  plans: ManagerIncomePlanFee[];
};

export type ManagerOwnPlan = {
  plan_id: number;
  plan_type: string;
  principal: number;
  monthly_cash: number;
  monthly_savings: number;
  monthly_total: number;
  savings_rate_percent: number;
  monthly_rate_percent: number;
  start_date: string;
  track_end_date: string;
  duration_months: number;
  months_elapsed: number;
};

export type IncomeStream = "investor_cash" | "investor_savings" | "manager_cash" | "manager_savings";
export type StreamAmounts = Record<IncomeStream, number>;
export type CashSavingsTotal = { cash: number; savings: number; total: number };

export type IncomePlanBreakdown = {
  plan_id: number;
  plan_type: string;
  principal: number;
  start_date: string;
  end_date: string;
  duration_months: number;
  months_elapsed: number;
  rates: StreamAmounts;
  monthly: StreamAmounts;
  monthly_total: number;
  to_date: StreamAmounts;
  remaining: StreamAmounts;
  at_end: StreamAmounts;
  open_payments: number;
  overdue_payments: number;
};

export type IncomeInvestorBreakdown = {
  investor_id: number;
  investor_name: string;
  is_personal: boolean;
  principal: number;
  plans: IncomePlanBreakdown[];
  monthly: StreamAmounts;
  monthly_total: number;
  to_date: StreamAmounts;
  remaining: StreamAmounts;
  at_end: StreamAmounts;
  closed_plans: { count: number; manager_cash: number; manager_savings: number };
};

export type ManagerIncomeBreakdown = {
  as_of: string;
  streams: IncomeStream[];
  investors: IncomeInvestorBreakdown[];
  totals: { monthly: StreamAmounts; to_date: StreamAmounts; remaining: StreamAmounts; at_end: StreamAmounts; monthly_total: number };
  closed_plans: { manager_cash: number; manager_savings: number };
  manager: { monthly: CashSavingsTotal; to_date: CashSavingsTotal; remaining: CashSavingsTotal; at_end: CashSavingsTotal };
  personal: { investor_id: number | null; monthly: CashSavingsTotal; to_date: CashSavingsTotal; remaining: CashSavingsTotal; at_end: CashSavingsTotal };
};

/** Investor board: one investor's own money (never the manager's share). */
export type BoardMoney = { cash: number; savings: number; total: number };

export type InvestorBoardPlan = {
  plan_id: number;
  plan_type: string;
  principal: number;
  start_date: string;
  end_date: string;
  duration_months: number;
  months_elapsed: number;
  rates: { cash: number; savings: number };
  monthly: BoardMoney;
  to_date: BoardMoney;
  remaining: BoardMoney;
  at_end: BoardMoney;
  savings_moved: number;
  savings_carried_in: number;
  open_payments: number;
  overdue_payments: number;
};

export type InvestorBoardPayment = {
  id: number;
  plan_id: number;
  month_number: number;
  due_date: string;
  amount: number;
  status: string;
  paid_at?: string | null;
  confirmed_on_behalf: boolean;
  date_amendment_pending: boolean;
};

export type InvestorBoard = {
  as_of: string;
  investor_id: number;
  investor_name: string;
  principal: number;
  available_balance: number;
  monthly: BoardMoney;
  to_date: BoardMoney;
  this_year: { cash: number };
  remaining: BoardMoney;
  at_end: BoardMoney;
  end_date: string | null;
  plans: InvestorBoardPlan[];
  earlier_plans: { count: number; cash: number };
  next_payment: InvestorBoardPayment | null;
  schedule: InvestorBoardPayment[];
};

export type ManagerIncomeBoard = {
  /** Four-stream breakdown (investor cash/savings, manager cash/savings). */
  breakdown?: ManagerIncomeBreakdown;
  manager_name: string;
  manager_investor_id?: number | null;
  investors: ManagerIncomeInvestor[];
  monthly_fees_total: number;
  monthly_manager_savings_total?: number;
  accrued_manager_savings_total?: number;
  paid_manager_cash_total?: number;
  manager_own: {
    investor_id?: number | null;
    investor_name: string;
    principal: number;
    monthly_cash: number;
    monthly_savings: number;
    monthly_total: number;
    plans: ManagerOwnPlan[];
  };
  monthly_grand_total: number;
};

export type TopupRequestStatus =
  | "pending"
  | "cancelled"
  | "rejected"
  | "contract"
  | "executed"
  | "approved"
  | "reversed";

export type TopupRequest = {
  id: number;
  investor_id: number;
  investor_name: string;
  amount: number;
  notes?: string | null;
  status: TopupRequestStatus | string;
  created_at: string;
  reviewed_at?: string | null;
  review_notes?: string | null;
  created_plan_id?: number | null;
  approved_at?: string | null;
  executed_at?: string | null;
  cancel_until?: string | null;
  reversed_at?: string | null;
  can_cancel_request: boolean;
  can_reverse_investment: boolean;
  cooling_off_days_left: number;
  cooling_off_business_days: number;
  plan?: Plan | null;
  manager_fee_percent?: number;
  monthly_rate_percent?: number;
  savings_rate_percent?: number;
  plan_type?: string;
  contract_number?: string;
  manager_party_name?: string | null;
  start_date?: string | null;
  first_payment_date?: string | null;
  end_date?: string | null;
  duration_months?: number | null;
  offered_notes?: string | null;
  monthly_investor_payout?: number | null;
  monthly_savings_accrual?: number | null;
  total_investor_payout?: number | null;
  manager_signed?: boolean;
  investor_signed?: boolean;
  both_signed?: boolean;
  contract_fully_signed?: boolean;
  manager_signed_at?: string | null;
  manager_signed_name?: string | null;
  investor_signed_at?: string | null;
  investor_signed_name?: string | null;
  manager_signature_png?: string | null;
  investor_signature_png?: string | null;
};
