import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { ManagerIncomeBoard } from "../types/investments";
import { formatMoney, formatPercent, formatCalendarMonth } from "../utils/format";
import { planTypeLabel } from "../utils/planTypes";
import { Panel } from "./Panel";
import { ManagerProfitBoard } from "./ManagerProfitBoard";

type ManagerIncomePanelProps = {
  /** ADMIN: רק עמלות ממשקיעים · מלא: עמלות + החזר אישי */
  variant?: "admin" | "full";
  investorId?: number | null;
};

export function ManagerIncomePanel({
  variant = "full",
  investorId = null,
}: ManagerIncomePanelProps) {
  const { data, error, loading, reload } = useAsync(
    () => api.managerIncome(),
    [],
  );

  if (loading) {
    return (
      <Panel
        title={variant === "admin" ? "רווח חודשי ממשקיעים" : "הכנסות מנהל"}
      >
        <p className="muted">טוען נתוני עמלות...</p>
      </Panel>
    );
  }

  if (error || !data) {
    return (
      <Panel
        title={variant === "admin" ? "רווח חודשי ממשקיעים" : "הכנסות מנהל"}
      >
        <p className="form-error">{error || "לא ניתן לטעון"}</p>
        <button type="button" className="btn btn--small" onClick={reload}>
          נסה שוב
        </button>
      </Panel>
    );
  }

  if (data.breakdown) {
    return (
      <Panel
        title="תיק רווחי מנהל"
        subtitle="כמה מגיע לך מכל משקיע — במזומן ולקרן שלך — ולאן הולך כל שקל"
        className="panel--admin-profit"
      >
        <ManagerProfitBoard breakdown={data.breakdown} investorId={investorId} />
      </Panel>
    );
  }

  const filtered =
    investorId != null
      ? {
          ...data,
          investors: data.investors.filter((row) => row.investor_id === investorId),
          monthly_fees_total: data.investors
            .filter((row) => row.investor_id === investorId)
            .reduce((sum, row) => sum + row.monthly_fee, 0),
          monthly_manager_savings_total: data.investors.filter(row => row.investor_id === investorId).reduce((sum, row) => sum + (row.monthly_savings ?? 0), 0),
          accrued_manager_savings_total: data.investors.filter(row => row.investor_id === investorId).reduce((sum, row) => sum + (row.accrued_savings ?? 0), 0),
          paid_manager_cash_total: data.investors.filter(row => row.investor_id === investorId).reduce((sum, row) => sum + (row.paid_cash ?? 0), 0),
        }
      : data;

  return <ManagerIncomeBoardView data={filtered} variant={variant} />;
}

export function ManagerIncomeBoardView({
  data,
  variant = "full",
}: {
  data: ManagerIncomeBoard;
  variant?: "admin" | "full";
}) {
  const own = data.manager_own;
  const name = data.manager_name || own.investor_name || "סהר";
  const feesOnly = variant === "admin";
  const heroTotal = (feesOnly ? data.monthly_fees_total : data.monthly_grand_total) + (data.monthly_manager_savings_total ?? 0);

  return (
    <Panel
      title={feesOnly ? "תיק רווחי מנהל" : "הכנסות מנהל · כל חודש"}
      className={feesOnly ? "panel--admin-profit" : undefined}
    >
      <div className="manager-income">
        <div className="money-ledger">
          <div className="money-ledger__item"><span>מזומן חודשי ממשקיעים</span><strong>{formatMoney(data.monthly_fees_total)}</strong><em>לפי תנאי המסלולים הפעילים</em></div>
          <div className="money-ledger__item"><span>חיסכון מנהל חודשי</span><strong>{formatMoney(data.monthly_manager_savings_total ?? 0)}</strong><em>על הקרן בלבד</em></div>
          <div className="money-ledger__item"><span>חיסכון מנהל שנצבר</span><strong>{formatMoney(data.accrued_manager_savings_total ?? 0)}</strong><em>חודשים מלאים · כולל מסלולים שנסגרו</em></div>
          <div className="money-ledger__item"><span>מזומן מנהל שנרשם כשולם</span><strong>{formatMoney(data.paid_manager_cash_total ?? 0)}</strong><em>לפי תשלומים שסומנו כשולמו</em></div>
        </div>
        <div className={`manager-income__hero${feesOnly ? " manager-income__hero--admin" : ""}`}>
          <div className="manager-income__hero-main">
            <span className="stat__label">
              {feesOnly ? "סה״כ רווח חודשי ממשקיעים" : "סה״כ כל חודש אליי"}
            </span>
            <strong className="manager-income__hero-value">{formatMoney(heroTotal)}</strong>
            <span className="muted">
              {feesOnly
                ? (() => {
                    // Count only investors whose fee is above zero; the list itself also shows 0% rows.
                    const withFee = data.investors.filter((row) => (row.monthly_fee ?? 0) > 0).length;
                    return withFee === data.investors.length
                      ? `${withFee} משקיעים פעילים עם עמלה`
                      : `${withFee} משקיעים עם עמלה · ${data.investors.length} פעילים בסך הכול`;
                  })()
                : `עמלות ${formatMoney(data.monthly_fees_total)} + החזר ${name} ${formatMoney(own.monthly_total)}`}
            </span>
          </div>
          {!feesOnly ? (
            <div className="manager-income__hero-split">
              <div>
                <span className="stat__label">עמלות ממשקיעים</span>
                <strong>{formatMoney(data.monthly_fees_total)}</strong>
              </div>
              <div>
                <span className="stat__label">החזר {name}</span>
                <strong>{formatMoney(own.monthly_total)}</strong>
              </div>
            </div>
          ) : null}
        </div>

        <section className="manager-income__section">
          <h3 className="manager-income__section-title">
            {feesOnly ? "רווח חודשי לפי משקיע" : "כמה כל משקיע מביא לי (עמלת ניהול)"}
          </h3>
          {data.investors.length === 0 ? (
            <p className="muted">אין משקיעים פעילים עם עמלה כרגע.</p>
          ) : (
            <ul className="manager-income__list">
              {data.investors.map((row) => (
                <li key={row.investor_id} className="manager-income__row">
                  <div className="manager-income__row-main">
                    <strong>{row.investor_name}</strong>
                    <span className="muted">
                      קרן {formatMoney(row.principal)}
                      {row.plans.length === 1
                        ? ` · עמלה ${formatPercent(row.plans[0].manager_fee_percent)}`
                        : ` · ${row.plans.length} מסלולים`}
                    </span>
                  </div>
                  <div className="manager-income__row-fee">
                    <span className="stat__label">
                      {feesOnly ? "רווח חודשי" : "מביא לי בחודש"}
                    </span>
                    <strong>
                      {row.monthly_fee > 0
                        ? formatMoney(row.monthly_fee)
                        : "ללא עמלה"}
                    </strong>
                    <span>חיסכון חודשי {formatMoney(row.monthly_savings ?? 0)}</span>
                    <span>חיסכון שנצבר {formatMoney(row.accrued_savings ?? 0)}</span>
                  </div>
                </li>
              ))}
            </ul>
          )}
          <div className="manager-income__subtotal">
            <span>{feesOnly ? "סה״כ רווח חודשי" : "סה״כ עמלות בחודש"}</span>
            <strong>{formatMoney(data.monthly_fees_total)}</strong>
          </div>
        </section>

        {!feesOnly ? (
        <section className="manager-income__section manager-income__section--own">
          <h3 className="manager-income__section-title">
            החזר {name} · לפי ההשקעה
          </h3>
          {own.plans.length === 0 ? (
            <p className="muted">אין מסלול פעיל ל{name}.</p>
          ) : (
            <>
              <div className="manager-income__own-summary">
                <div>
                  <span className="stat__label">קרן</span>
                  <strong>{formatMoney(own.principal)}</strong>
                </div>
                <div>
                  <span className="stat__label">מזומן בחודש</span>
                  <strong>{formatMoney(own.monthly_cash)}</strong>
                </div>
                <div>
                  <span className="stat__label">חיסכון בחודש</span>
                  <strong>{formatMoney(own.monthly_savings)}</strong>
                </div>
                <div className="manager-income__own-total">
                  <span className="stat__label">סה״כ החזר חודשי</span>
                  <strong>{formatMoney(own.monthly_total)}</strong>
                  <span className="muted">מזומן + חיסכון</span>
                </div>
              </div>
              {own.plans.map((p) => (
                <div key={p.plan_id} className="manager-income__own-plan">
                  <strong>
                    מסלול #{p.plan_id} · {planTypeLabel(p.plan_type)}
                  </strong>
                  <span className="muted">
                    {formatCalendarMonth(p.start_date)} →{" "}
                    {formatCalendarMonth(p.track_end_date)} ·{" "}
                    {p.months_elapsed}/{p.duration_months} ח׳ · קרן{" "}
                    {formatMoney(p.principal)}
                    {p.monthly_rate_percent > 0
                      ? ` · מזומן ${formatPercent(p.monthly_rate_percent)}`
                      : ""}
                    {p.savings_rate_percent > 0
                      ? ` · חיסכון ${formatPercent(p.savings_rate_percent)}`
                      : ""}
                  </span>
                  <span>
                    החזר חודשי במסלול זה:{" "}
                    <strong>{formatMoney(p.monthly_total)}</strong>
                    {" ("}
                    מזומן {formatMoney(p.monthly_cash)}
                    {p.monthly_savings > 0
                      ? ` + חיסכון ${formatMoney(p.monthly_savings)}`
                      : ""}
                    {")"}
                  </span>
                </div>
              ))}
            </>
          )}
        </section>
        ) : null}
      </div>
    </Panel>
  );
}
