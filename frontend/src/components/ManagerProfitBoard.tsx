import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import type {
  IncomeInvestorBreakdown,
  IncomePlanBreakdown,
  IncomeStream,
  ManagerIncomeBreakdown,
  StreamAmounts,
} from "../types/investments";
import { formatDate, formatMoney, formatPercent } from "../utils/format";
import { planTypeLabel } from "../utils/planTypes";
import "./managerProfit.css";

/**
 * Where every shekel of each plan's monthly yield goes — four streams:
 * cash to the investor, the investor's savings, cash to the manager, the manager's savings.
 * Order and colours are fixed (validated palette, see managerProfit.css).
 */
const STREAMS: { key: IncomeStream; label: string; owner: "investor" | "manager" }[] = [
  { key: "investor_cash", label: "מזומן למשקיע", owner: "investor" },
  { key: "investor_savings", label: "לקרן של המשקיע", owner: "investor" },
  { key: "manager_cash", label: "מזומן אליך", owner: "manager" },
  { key: "manager_savings", label: "לקרן שלך", owner: "manager" },
];

const round2 = (value: number) => Math.round(value * 100) / 100;
const money = (value: number) => formatMoney(round2(value), true);
const zero = (): StreamAmounts => ({ investor_cash: 0, investor_savings: 0, manager_cash: 0, manager_savings: 0 });
const total = (amounts: StreamAmounts) => round2(STREAMS.reduce((sum, s) => sum + (amounts[s.key] || 0), 0));
const share = (part: number, whole: number) => (whole > 0 ? Math.round((part / whole) * 100) : 0);

function sumRows(rows: IncomeInvestorBreakdown[]) {
  const monthly = zero();
  const toDate = zero();
  const remaining = zero();
  let closedCash = 0;
  let closedSavings = 0;
  let principal = 0;
  for (const row of rows) {
    for (const s of STREAMS) {
      monthly[s.key] = round2(monthly[s.key] + row.monthly[s.key]);
      toDate[s.key] = round2(toDate[s.key] + row.to_date[s.key]);
      remaining[s.key] = round2(remaining[s.key] + row.remaining[s.key]);
    }
    closedCash = round2(closedCash + row.closed_plans.manager_cash);
    closedSavings = round2(closedSavings + row.closed_plans.manager_savings);
    principal = round2(principal + row.principal);
  }
  // Same formulas as the server: "to date" also counts plans that were already closed.
  const manager = {
    monthly: { cash: monthly.manager_cash, savings: monthly.manager_savings },
    toDate: { cash: round2(toDate.manager_cash + closedCash), savings: round2(toDate.manager_savings + closedSavings) },
    remaining: { cash: remaining.manager_cash, savings: remaining.manager_savings },
    atEnd: { cash: 0, savings: 0 },
  };
  manager.atEnd = {
    cash: round2(manager.toDate.cash + manager.remaining.cash),
    savings: round2(manager.toDate.savings + manager.remaining.savings),
  };
  return { monthly, principal, manager, closedCash, closedSavings };
}

function Swatch({ stream }: { stream: IncomeStream }) {
  return <span className={`mpb-swatch mpb-swatch--${stream}`} aria-hidden="true" />;
}

/** Thin segmented bar (no text): sits beside figures that already carry the numbers. */
function ThinBar({ amounts, label }: { amounts: StreamAmounts; label: string }) {
  const whole = total(amounts);
  if (whole <= 0) return null;
  return (
    <div className="mpb-thin" role="img" aria-label={label}>
      {STREAMS.filter((s) => amounts[s.key] > 0).map((s) => (
        <span key={s.key} className={`mpb-seg--${s.key}`} style={{ flexGrow: amounts[s.key] }} />
      ))}
    </div>
  );
}

/** Tall segmented bar: one whole (the monthly yield) split into the four streams. */
function YieldBar({ amounts, principal }: { amounts: StreamAmounts; principal: number }) {
  const whole = total(amounts);
  const [focus, setFocus] = useState<IncomeStream | null>(null);
  if (whole <= 0) return <p className="muted">אין מסלולים פעילים כרגע.</p>;
  const focused = STREAMS.find((s) => s.key === focus);
  return (
    <figure className="mpb-yield">
      <figcaption className="mpb-yield__caption">
        <strong>{money(whole)}</strong> תשואה בחודש על קרן של {formatMoney(principal)}
        {principal > 0 ? ` · ${formatPercent(round2((whole / principal) * 100))} בחודש` : ""}
      </figcaption>
      <div className="mpb-tall" role="list" aria-label="לאן הולכת התשואה החודשית">
        {STREAMS.filter((s) => amounts[s.key] > 0).map((s) => {
          const pct = share(amounts[s.key], whole);
          return (
            <div
              key={s.key}
              role="listitem"
              tabIndex={0}
              className={`mpb-tall__block mpb-seg--${s.key}${focus === s.key ? " is-focus" : ""}`}
              style={{ flexGrow: amounts[s.key] }}
              aria-label={`${s.label}: ${money(amounts[s.key])}, ${pct}% מהתשואה`}
              onPointerEnter={() => setFocus(s.key)}
              onPointerLeave={() => setFocus(null)}
              onFocus={() => setFocus(s.key)}
              onBlur={() => setFocus(null)}
            >
              {pct >= 10 ? <span className="mpb-tall__label">{pct}%</span> : null}
            </div>
          );
        })}
      </div>
      <p className="mpb-yield__readout" aria-live="polite">
        {focused ? (
          <>
            <Swatch stream={focused.key} /> <strong>{money(amounts[focused.key])}</strong> {focused.label} ·{" "}
            {share(amounts[focused.key], whole)}% מהתשואה
          </>
        ) : (
          "העבירו את העכבר או הקישו על חלק בפס כדי לראות את הסכום."
        )}
      </p>
      <ul className="mpb-legend">
        {STREAMS.map((s) => (
          <li key={s.key}>
            <Swatch stream={s.key} />
            <span className="mpb-legend__name">{s.label}</span>
            <span className="mpb-legend__value">{money(amounts[s.key])}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

function PlanDetails({ plan, today }: { plan: IncomePlanBreakdown; today: string }) {
  const rateTotal = round2(STREAMS.reduce((sum, s) => sum + (plan.rates[s.key] || 0), 0));
  const ended = plan.end_date <= today;
  return (
    <div className="mpb-plan">
      <div className="mpb-plan__head">
        <strong>
          מסלול #{plan.plan_id} · {planTypeLabel(plan.plan_type)}
        </strong>
        <span className="muted">
          {formatDate(plan.start_date)} – {formatDate(plan.end_date)} · הושלמו {plan.months_elapsed} מתוך{" "}
          {plan.duration_months} חודשים
        </span>
        {ended ? <span className="status-chip status-chip--warn">⚠ התקופה הסתיימה — להכין הסכם סיום</span> : null}
        {plan.overdue_payments ? (
          <span className="status-chip status-chip--warn">⚠ {plan.overdue_payments} תשלומים שמועדם עבר</span>
        ) : null}
      </div>
      <p className="mpb-plan__rates">
        {STREAMS.map((s, i) => (
          <Fragment key={s.key}>
            {i ? " + " : ""}
            <Swatch stream={s.key} /> {formatPercent(plan.rates[s.key])} {s.label}
          </Fragment>
        ))}{" "}
        = <strong>{formatPercent(rateTotal)}</strong> מהקרן בחודש
      </p>
      <div className="table-wrap">
        <table className="mpb-matrix">
          <caption className="sr-only">פירוט הזרמים במסלול #{plan.plan_id}</caption>
          <thead>
            <tr>
              <th scope="col">לאן</th>
              <th scope="col">בחודש</th>
              <th scope="col">עד היום</th>
              <th scope="col">עוד צפוי</th>
              <th scope="col">בסוף המסלול</th>
            </tr>
          </thead>
          <tbody>
            {STREAMS.map((s) => (
              <tr key={s.key} className={s.owner === "manager" ? "is-manager" : undefined}>
                <th scope="row">
                  <Swatch stream={s.key} /> {s.label}
                </th>
                <td>{money(plan.monthly[s.key])}</td>
                <td>{money(plan.to_date[s.key])}</td>
                <td>{money(plan.remaining[s.key])}</td>
                <td>{money(plan.at_end[s.key])}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row">אליך (מזומן + קרן)</th>
              <td>{money(plan.monthly.manager_cash + plan.monthly.manager_savings)}</td>
              <td>{money(plan.to_date.manager_cash + plan.to_date.manager_savings)}</td>
              <td>{money(plan.remaining.manager_cash + plan.remaining.manager_savings)}</td>
              <td>{money(plan.at_end.manager_cash + plan.at_end.manager_savings)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="hint">
        "עד היום": מזומן — לפי תשלומים שסומנו כשולמו; קרן — לפי חודשים מלאים שהושלמו. "עוד צפוי": התשלומים שנותרו
        במסלול וצבירה עד {formatDate(plan.end_date)}.
      </p>
    </div>
  );
}

export function ManagerProfitBoard({
  breakdown,
  investorId = null,
}: {
  breakdown: ManagerIncomeBreakdown;
  investorId?: number | null;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const rows = useMemo(
    () => (investorId != null ? breakdown.investors.filter((r) => r.investor_id === investorId) : breakdown.investors),
    [breakdown, investorId],
  );
  const sums = useMemo(() => sumRows(rows), [rows]);
  const personal = rows.find((r) => r.is_personal) ?? null;
  const m = sums.manager;
  const monthlyToYou = round2(m.monthly.cash + m.monthly.savings);
  const today = breakdown.as_of;
  const scopeName = investorId != null ? rows[0]?.investor_name : null;

  if (!rows.length) {
    return <p className="muted">אין נתוני רווח {scopeName ? `עבור ${scopeName}` : ""} כרגע.</p>;
  }

  return (
    <div className="mpb">
      {/* 1 · The headline: what reaches you every month */}
      <section className="mpb-hero" aria-label="מגיע לך כל חודש">
        <span className="mpb-hero__label">{scopeName ? `מגיע לך כל חודש מ${scopeName}` : "מגיע לך כל חודש"}</span>
        <strong className="mpb-hero__value">{money(monthlyToYou)}</strong>
        <span className="mpb-hero__split">
          <Swatch stream="manager_cash" /> מזומן {money(m.monthly.cash)}
          <span aria-hidden="true"> · </span>
          <Swatch stream="manager_savings" /> לקרן שלך {money(m.monthly.savings)}
        </span>
      </section>

      {/* 2 · The template: cash vs. your fund, over time */}
      <section className="mpb-section" aria-labelledby="mpb-summary-title">
        <h3 id="mpb-summary-title" className="mpb-section__title">
          כמה מגיע לך — סיכום
        </h3>
        <div className="table-wrap">
          <table className="mpb-matrix mpb-matrix--summary">
            <thead>
              <tr>
                <th scope="col"></th>
                <th scope="col">בחודש</th>
                <th scope="col">קיבלת / נצבר עד היום</th>
                <th scope="col">עוד צפוי</th>
                <th scope="col">סה״כ בסוף המסלולים</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">
                  <Swatch stream="manager_cash" /> מזומן אליך
                </th>
                <td>{money(m.monthly.cash)}</td>
                <td>{money(m.toDate.cash)}</td>
                <td>{money(m.remaining.cash)}</td>
                <td>{money(m.atEnd.cash)}</td>
              </tr>
              <tr>
                <th scope="row">
                  <Swatch stream="manager_savings" /> לקרן שלך
                </th>
                <td>{money(m.monthly.savings)}</td>
                <td>{money(m.toDate.savings)}</td>
                <td>{money(m.remaining.savings)}</td>
                <td>{money(m.atEnd.savings)}</td>
              </tr>
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">סה״כ אליך</th>
                <td>{money(monthlyToYou)}</td>
                <td>{money(m.toDate.cash + m.toDate.savings)}</td>
                <td>{money(m.remaining.cash + m.remaining.savings)}</td>
                <td>{money(m.atEnd.cash + m.atEnd.savings)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
        <p className="hint">
          "עד היום" כולל גם מסלולים שכבר נסגרו
          {sums.closedCash || sums.closedSavings
            ? ` (${money(sums.closedCash)} מזומן${sums.closedSavings ? ` ו־${money(sums.closedSavings)} לקרן` : ""})`
            : ""}
          . "עוד צפוי" — עד סוף המסלולים הפעילים, לפי לוח התשלומים והצבירה החודשית.
        </p>
        {personal ? (
          <div className="mpb-personal">
            <strong>התיק האישי שלך ({personal.investor_name})</strong>
            <span>
              בתיק האישי מתקבלים בנוסף, כמשקיע: <Swatch stream="investor_cash" /> {money(personal.monthly.investor_cash)} מזומן ו־
              <Swatch stream="investor_savings" /> {money(personal.monthly.investor_savings)} לקרן בחודש.
            </span>
            <span>
              סה״כ אליך בחודש, כולל התיק האישי:{" "}
              <strong>{money(monthlyToYou + personal.monthly.investor_cash + personal.monthly.investor_savings)}</strong>
            </span>
          </div>
        ) : null}
      </section>

      {/* 3 · Where every shekel goes */}
      <section className="mpb-section" aria-labelledby="mpb-yield-title">
        <h3 id="mpb-yield-title" className="mpb-section__title">
          לאן הולך כל שקל
        </h3>
        <YieldBar amounts={sums.monthly} principal={sums.principal} />
      </section>

      {/* 4 · Per investor */}
      <section className="mpb-section" aria-labelledby="mpb-rows-title">
        <h3 id="mpb-rows-title" className="mpb-section__title">
          רווח חודשי לפי משקיע
        </h3>
        <div className="table-wrap">
          <table className="mpb-table">
            <thead>
              <tr className="mpb-table__groups">
                <th scope="col" rowSpan={2}>
                  משקיע
                </th>
                <th scope="colgroup" colSpan={2}>
                  אל המשקיע
                </th>
                <th scope="colgroup" colSpan={2} className="is-manager">
                  אליך
                </th>
                <th scope="col" rowSpan={2}>
                  סה״כ בחודש
                </th>
                <th scope="col" rowSpan={2}>
                  <span className="sr-only">פירוט</span>
                </th>
              </tr>
              <tr>
                {STREAMS.map((s) => (
                  <th key={s.key} scope="col" className={s.owner === "manager" ? "is-manager" : undefined}>
                    <Swatch stream={s.key} /> {s.owner === "investor" ? (s.key === "investor_cash" ? "מזומן" : "לקרן שלו") : s.key === "manager_cash" ? "מזומן" : "לקרן שלך"}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const isOpen = open === row.investor_id;
                const plan = row.plans[0];
                return (
                  <Fragment key={row.investor_id}>
                    <tr className={isOpen ? "is-open" : undefined}>
                      <th scope="row" className="mpb-table__who" data-label="משקיע">
                        <span className="mpb-table__name">
                          {row.investor_name}
                          {row.is_personal ? <span className="status-chip">התיק שלך</span> : null}
                        </span>
                        <span className="mpb-table__meta">
                          קרן {formatMoney(row.principal)}
                          {plan ? ` · חודש ${Math.min(plan.months_elapsed + 1, plan.duration_months)}/${plan.duration_months}` : " · אין מסלול פעיל"}
                        </span>
                        <ThinBar
                          amounts={row.monthly}
                          label={`חלוקת התשואה של ${row.investor_name}: ${STREAMS.map((s) => `${s.label} ${money(row.monthly[s.key])}`).join(", ")}`}
                        />
                      </th>
                      {STREAMS.map((s) => (
                        <td key={s.key} data-label={s.label} className={s.owner === "manager" ? "is-manager" : undefined}>
                          {money(row.monthly[s.key])}
                        </td>
                      ))}
                      <td data-label="סה״כ בחודש" className="mpb-table__total">
                        {money(row.monthly_total)}
                      </td>
                      <td className="mpb-table__toggle">
                        <button
                          type="button"
                          className="btn btn--ghost btn--small"
                          aria-expanded={isOpen}
                          aria-controls={`mpb-details-${row.investor_id}`}
                          onClick={() => setOpen(isOpen ? null : row.investor_id)}
                        >
                          {isOpen ? "סגירה" : "פירוט מלא"}
                        </button>
                      </td>
                    </tr>
                    {isOpen ? (
                      <tr className="mpb-table__details" id={`mpb-details-${row.investor_id}`}>
                        <td colSpan={7}>
                          {row.plans.length ? (
                            row.plans.map((p) => <PlanDetails key={p.plan_id} plan={p} today={today} />)
                          ) : (
                            <p className="muted">אין מסלול פעיל.</p>
                          )}
                          {row.closed_plans.manager_cash || row.closed_plans.manager_savings ? (
                            <p className="mpb-closed">
                              ממסלולים שנסגרו: קיבלת {money(row.closed_plans.manager_cash)} מזומן
                              {row.closed_plans.manager_savings ? ` ונצברו ${money(row.closed_plans.manager_savings)} לקרן שלך` : ""}.
                            </p>
                          ) : null}
                          {row.is_personal ? (
                            <p className="hint">זה התיק האישי שלך — כל ארבעת הרכיבים מגיעים אליך.</p>
                          ) : null}
                          <Link className="btn btn--ghost btn--small" to={`/investors?investor_id=${row.investor_id}`}>
                            לתיק המשקיע
                          </Link>
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                );
              })}
            </tbody>
            {rows.length > 1 ? (
              <tfoot>
                <tr>
                  <th scope="row" data-label="סה״כ">
                    סה״כ · קרן {formatMoney(sums.principal)}
                  </th>
                  {STREAMS.map((s) => (
                    <td key={s.key} data-label={s.label} className={s.owner === "manager" ? "is-manager" : undefined}>
                      {money(sums.monthly[s.key])}
                    </td>
                  ))}
                  <td data-label="סה״כ בחודש" className="mpb-table__total">
                    {money(total(sums.monthly))}
                  </td>
                  <td />
                </tr>
              </tfoot>
            ) : null}
          </table>
        </div>
      </section>

      <details className="mpb-explain">
        <summary>איך זה מחושב?</summary>
        <ul>
          <li>
            כל מסלול מניב בכל חודש אחוז קבוע מהקרן, שמתחלק לארבעה: <Swatch stream="investor_cash" /> מזומן למשקיע,{" "}
            <Swatch stream="investor_savings" /> לקרן של המשקיע, <Swatch stream="manager_cash" /> מזומן אליך ו־
            <Swatch stream="manager_savings" /> לקרן שלך.
          </li>
          <li>המזומן (שלך ושל המשקיע) משולם לפי לוח התשלומים. "עד היום" סופר רק תשלומים שסומנו כשולמו.</li>
          <li>הקרנות (של המשקיע ושלך) נצברות על הקרן בלבד, בכל חודש מלא שהושלם, בלי ריבית דריבית.</li>
          <li>"בסוף המסלול" = מה שכבר התקבל או נצבר + מה שעוד צפוי עד תאריך הסיום.</li>
          <li>הנתונים מוצגים בלבד — הדף לא משנה שום סכום.</li>
        </ul>
      </details>
    </div>
  );
}
