import { useState } from "react";
import { Link } from "react-router-dom";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import type { InvestorBoard as Board, InvestorBoardPayment, InvestorBoardPlan } from "../types/investments";
import { formatCalendarMonth, formatDate, formatMoney, formatPercent } from "../utils/format";
import { planTypeLabel } from "../utils/planTypes";
import { MotionButton } from "./motion/MotionButton";
import "./investorBoard.css";

/**
 * The investor's own board — the investor-side twin of the manager profit board.
 * Leads with the answer investors want first (what the investment brings every month
 * and when the next payment arrives), then the full picture in four figures, how much
 * of the earnings already arrived, and what waits at the end. Everything else is one
 * tap away. Cash and savings are never mixed; colours match the manager board.
 * Every number comes from the server as is — this view only displays.
 */

type Part = "cash" | "savings" | "rest";

const round2 = (value: number) => Math.round(value * 100) / 100;
const money = (value: number) => formatMoney(round2(value), true);
const share = (part: number, whole: number) => (whole > 0 ? Math.round((part / whole) * 100) : 0);
const months = (n: number) => (n === 1 ? "חודש אחד" : `${n} חודשים`);

function Swatch({ part }: { part: Part }) {
  return <span className={`ib-swatch ib-swatch--${part}`} aria-hidden="true" />;
}

function Journey({ plan, today }: { plan: InvestorBoardPlan; today: string }) {
  const started = plan.start_date <= today;
  const ended = plan.end_date <= today;
  const done = plan.months_elapsed;
  const current = Math.min(plan.duration_months, done + 1);
  const left = Math.max(0, plan.duration_months - done);
  const percent = !started ? 0 : ended ? 100 : share(done, plan.duration_months);
  return (
    <div className="ib-journey">
      <div className="ib-journey__head">
        <strong>
          {!started ? `המסלול מתחיל ב־${formatDate(plan.start_date)}` : ended ? "תקופת המסלול הסתיימה" : `חודש ${current} מתוך ${plan.duration_months}`}
        </strong>
        <span>
          {!started
            ? months(plan.duration_months)
            : ended
              ? `ב־${formatDate(plan.end_date)} · ממתין להסכם סיום`
              : `עוד ${months(left)} · מסתיים ב־${formatDate(plan.end_date)}`}
        </span>
      </div>
      <div
        className="ib-journey__bar"
        role="progressbar"
        aria-label="התקדמות במסלול"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <span style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

function NextPayment({ payment, today, preview }: { payment: InvestorBoardPayment | null; today: string; preview: boolean }) {
  if (!payment) return <p className="ib-next ib-next--quiet">אין כרגע תשלום מתוכנן — נעדכן כאן כשייקבע המועד הבא.</p>;
  const awaiting = payment.status === "awaiting_confirmation";
  const overdue = !awaiting && payment.due_date < today;
  const label = awaiting ? (preview ? "ממתין לאישור המשקיע" : "ממתין לאישור שלך") : overdue ? "תשלום שמועדו עבר" : "התשלום הבא";
  const note = payment.date_amendment_pending
    ? "ממתין לחתימת הסכם"
    : awaiting
      ? preview ? null : "אשר בכרטיס שלמעלה שקיבלת"
      : overdue
        ? "טרם הושלם"
        : null;
  return (
    <div className={`ib-next${awaiting || overdue ? " ib-next--attention" : ""}`}>
      <span className="ib-next__label">{label}</span>
      <strong className="ib-next__amount">{money(payment.amount)}</strong>
      <span className="ib-next__when">
        {formatDate(payment.due_date)}
        {note ? ` · ${note}` : ""}
      </span>
    </div>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="ib-tile">
      <span className="ib-tile__label">{label}</span>
      <strong className="ib-tile__value">{value}</strong>
      {note ? <span className="ib-tile__note">{note}</span> : null}
    </div>
  );
}

/** Tall segmented bar: the plans' whole earnings — what already arrived vs. what is still to come. */
function EarningsBar({ board, hasSavings }: { board: Board; hasSavings: boolean }) {
  const [focus, setFocus] = useState<Part | null>(null);
  // Active plans only: earlier, finished plans would make the current plan look further along than it is.
  const sum = (pick: (p: InvestorBoardPlan) => number) => round2(board.plans.reduce((total, p) => total + pick(p), 0));
  const parts: { key: Part; label: string; value: number }[] = [
    { key: "cash", label: "התקבל במזומן", value: sum((p) => p.to_date.cash) },
    ...(hasSavings ? [{ key: "savings" as Part, label: "נצבר בחיסכון", value: sum((p) => p.to_date.savings) }] : []),
    { key: "rest", label: "עוד צפוי", value: sum((p) => p.remaining.total) },
  ];
  const whole = round2(parts.reduce((total, p) => total + p.value, 0));
  if (whole <= 0) return null;
  const arrived = round2(whole - parts[parts.length - 1].value);
  const arrivedPct = share(arrived, whole);
  // "Still to come" is shown as the complement, so the caption and the bar always add up to 100%.
  const pctOf = (p: { key: Part; value: number }) => (p.key === "rest" ? 100 - arrivedPct : share(p.value, whole));
  const focused = parts.find((p) => p.key === focus);
  return (
    <figure className="ib-earned">
      <figcaption className="ib-earned__caption">
        <strong>{money(arrived)}</strong> מתוך {money(whole)} כבר אצלך ({arrivedPct}%)
      </figcaption>
      <div className="ib-tall" role="list" aria-label="הרווח מההשקעה: מה כבר אצלך ומה עוד צפוי">
        {parts
          .filter((p) => p.value > 0)
          .map((p) => {
            const pct = pctOf(p);
            return (
              <div
                key={p.key}
                role="listitem"
                tabIndex={0}
                className={`ib-tall__block ib-seg--${p.key}${focus === p.key ? " is-focus" : ""}`}
                style={{ flexGrow: p.value }}
                aria-label={`${p.label}: ${money(p.value)}, ${pct}%`}
                onPointerEnter={() => setFocus(p.key)}
                onPointerLeave={() => setFocus(null)}
                onFocus={() => setFocus(p.key)}
                onBlur={() => setFocus(null)}
              >
                {pct >= 12 ? <span className="ib-tall__label">{pct}%</span> : null}
              </div>
            );
          })}
      </div>
      <p className="ib-earned__readout" aria-live="polite">
        {focused ? (
          <>
            <Swatch part={focused.key} /> <strong>{money(focused.value)}</strong> {focused.label} · {pctOf(focused)}%
          </>
        ) : null}
      </p>
      <ul className="ib-legend">
        {parts.map((p) => (
          <li key={p.key}>
            <Swatch part={p.key} />
            <span className="ib-legend__name">{p.label}</span>
            <span className="ib-legend__value">{money(p.value)}</span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

function statusOf(p: InvestorBoardPayment, today: string, preview: boolean): { text: string; tone: "ok" | "wait" | "warn" | "plain" } {
  if (p.status === "paid") {
    return { text: p.confirmed_on_behalf ? (preview ? "התקבל ✓ · אושר בשם המשקיע" : "התקבל ✓ · אושר בשמך") : "התקבל ✓", tone: "ok" };
  }
  if (p.status === "awaiting_confirmation") return { text: preview ? "ממתין לאישור המשקיע" : "ממתין לאישור שלך", tone: "wait" };
  if (p.status === "skipped") return { text: "דולג", tone: "plain" };
  if (p.date_amendment_pending) return { text: "ממתין לחתימת הסכם", tone: "wait" };
  if (p.due_date < today) return { text: "מועד עבר · טרם הושלם", tone: "warn" };
  return { text: "מתוכנן", tone: "plain" };
}

function StatusChip({ payment, today, preview }: { payment: InvestorBoardPayment; today: string; preview: boolean }) {
  const s = statusOf(payment, today, preview);
  return <span className={`ib-chip ib-chip--${s.tone}`}>{s.text}</span>;
}

function Schedule({ board, today, preview }: { board: Board; today: string; preview: boolean }) {
  const upcoming = board.schedule.filter((p) => p.status === "scheduled" || p.status === "awaiting_confirmation").slice(0, 3);
  const manyPlans = board.plans.length > 1;
  return (
    <section className="ib-section" aria-labelledby="ib-schedule-title">
      <div className="ib-section__head">
        <h3 id="ib-schedule-title" className="ib-section__title">
          התשלומים הקרובים
        </h3>
        {!preview ? (
          <Link className="text-link" to="/payments">
            כל התשלומים
          </Link>
        ) : null}
      </div>
      {upcoming.length ? (
        <ul className="ib-pay-list">
          {upcoming.map((p) => (
            <li key={p.id}>
              <span className="ib-pay-list__when">
                <strong>{formatCalendarMonth(p.due_date)}</strong>
                <small>{formatDate(p.due_date)}</small>
              </span>
              <strong className="ib-pay-list__amount">{money(p.amount)}</strong>
              <StatusChip payment={p} today={today} preview={preview} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="ib-muted">אין תשלומים מתוכננים כרגע.</p>
      )}
      {board.schedule.length ? (
        <details className="ib-more">
          <summary>לוח התשלומים המלא ({board.schedule.length} תשלומים)</summary>
          <div className="table-wrap">
            <table className="ib-table ib-table--schedule">
              <caption className="ib-sr">כל התשלומים במסלולים הפעילים</caption>
              <thead>
                <tr>
                  <th scope="col" className="ib-col-month">{manyPlans ? "מסלול · חודש" : "חודש"}</th>
                  <th scope="col">תאריך</th>
                  <th scope="col">סכום</th>
                  <th scope="col">מצב</th>
                </tr>
              </thead>
              <tbody>
                {board.schedule.map((p) => (
                  <tr key={p.id}>
                    <td className="ib-col-month">{manyPlans ? `#${p.plan_id} · ${p.month_number}` : p.month_number}</td>
                    <td>{formatDate(p.due_date)}</td>
                    <td>{money(p.amount)}</td>
                    <td>
                      <StatusChip payment={p} today={today} preview={preview} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
    </section>
  );
}

function AtTheEnd({ board, hasSavings }: { board: Board; hasSavings: boolean }) {
  const many = board.plans.length > 1;
  const cashAlong = round2(board.plans.reduce((sum, p) => sum + p.at_end.cash, 0));
  const cashSoFar = round2(board.plans.reduce((sum, p) => sum + p.to_date.cash, 0));
  const savingsAtEnd = hasSavings ? board.at_end.savings : 0;
  return (
    <section className="ib-section ib-end" aria-labelledby="ib-end-title">
      <h3 id="ib-end-title" className="ib-section__title">
        {many ? "כשהמסלולים יסתיימו" : "בסוף המסלול"}
      </h3>
      <p className="ib-end__lead">
        {many ? `האחרון מסתיים ב־${formatDate(board.end_date)}. ` : `ב־${formatDate(board.end_date)}, `}
        לאחר חתימה על הסכם סיום, יעברו ליתרה הזמינה שלך:
      </p>
      <dl className="ib-end__sum">
        <div>
          <dt>הקרן</dt>
          <dd>{money(board.principal)}</dd>
        </div>
        {savingsAtEnd > 0 ? (
          <>
            <div>
              <dt>
                <Swatch part="savings" /> החיסכון שייצבר
              </dt>
              <dd>{money(savingsAtEnd)}</dd>
            </div>
            <div className="ib-end__total">
              <dt>סה״כ</dt>
              <dd>{money(board.principal + savingsAtEnd)}</dd>
            </div>
          </>
        ) : null}
      </dl>
      {cashAlong > 0 ? (
        <p>
          <Swatch part="cash" /> ובנוסף, לאורך {many ? "המסלולים" : "המסלול"} תקבל במזומן סה״כ <strong>{money(cashAlong)}</strong>
          {cashSoFar > 0 ? ` (מתוכם ${money(cashSoFar)} כבר התקבלו)` : ""}.
        </p>
      ) : null}
      <p className="ib-hint">משם אפשר למשוך את הכסף או להמשיך למסלול חדש — ההחלטה שלך.</p>
    </section>
  );
}

function PlanCard({ plan, today }: { plan: InvestorBoardPlan; today: string }) {
  return (
    <article className="ib-plan">
      <header className="ib-plan__head">
        <strong>
          מסלול #{plan.plan_id} · {planTypeLabel(plan.plan_type)}
        </strong>
        <span>קרן {money(plan.principal)}</span>
      </header>
      <p className="ib-plan__terms">
        <Swatch part="cash" /> {formatPercent(plan.rates.cash)} במזומן
        {plan.rates.savings > 0 ? (
          <>
            {" "}
            + <Swatch part="savings" /> {formatPercent(plan.rates.savings)} לחיסכון
          </>
        ) : null}{" "}
        מהקרן בכל חודש
      </p>
      <Journey plan={plan} today={today} />
      <dl className="ib-plan__nums">
        <div>
          <dt>בחודש</dt>
          <dd>{money(plan.monthly.total)}</dd>
        </div>
        <div>
          <dt>עד היום</dt>
          <dd>{money(plan.to_date.total)}</dd>
        </div>
        <div>
          <dt>עוד צפוי</dt>
          <dd>{money(plan.remaining.total)}</dd>
        </div>
      </dl>
    </article>
  );
}

export function InvestorBoard({
  board,
  preview = false,
  onDownloadMonthly,
  monthlyBusy = false,
}: {
  board: Board;
  /** Admin preview: exactly what the investor sees, without the investor's own prompts. */
  preview?: boolean;
  onDownloadMonthly?: () => void;
  monthlyBusy?: boolean;
}) {
  const today = board.as_of;
  const plans = board.plans;
  const hasPlans = plans.length > 0;
  const hasSavings =
    plans.some((p) => p.rates.savings > 0) || board.to_date.savings > 0 || board.at_end.savings > 0;
  const firstName = (board.investor_name || "").trim().split(/\s+/)[0] || "";
  const moved = round2(plans.reduce((sum, p) => sum + p.savings_moved, 0));
  const carried = round2(plans.reduce((sum, p) => sum + p.savings_carried_in, 0));
  const single = plans.length === 1 ? plans[0] : null;

  return (
    <div className="ib">
      {/* 1 · The answer first: what the investment brings every month, and the next payment. */}
      <section className="ib-hero" aria-labelledby="ib-hero-title">
        {preview ? (
          <h2 id="ib-hero-title" className="ib-hero__hello">
            הלוח של {board.investor_name}
            <small>כך דף הבית נראה אצל המשקיע</small>
          </h2>
        ) : (
          <h1 id="ib-hero-title" className="ib-hero__hello">
            {firstName ? `שלום ${firstName}` : "ההשקעה שלך"}
          </h1>
        )}
        {hasPlans ? (
          <>
            <span className="ib-hero__label">כל חודש ההשקעה שלך מכניסה לך</span>
            <strong className="ib-hero__value">{money(board.monthly.total)}</strong>
            <span className="ib-hero__split">
              <span>
                <Swatch part="cash" /> {money(board.monthly.cash)} במזומן, לחשבון שלך
              </span>
              {board.monthly.savings > 0 ? (
                <span>
                  <Swatch part="savings" /> {money(board.monthly.savings)} נצבר לחיסכון שלך
                </span>
              ) : null}
            </span>
            <NextPayment payment={board.next_payment} today={today} preview={preview} />
            {single ? <Journey plan={single} today={today} /> : null}
            {plans.length > 1 ? (
              <p className="ib-hero__plans">
                {plans.length} מסלולים פעילים · האחרון מסתיים ב־{formatDate(board.end_date)}
              </p>
            ) : null}
          </>
        ) : (
          <p className="ib-hero__empty">אין כרגע מסלול פעיל. כשייפתח מסלול, תראה כאן כמה הוא מכניס לך כל חודש.</p>
        )}
      </section>

      {/* 2 · The full picture in four figures. */}
      <section className="ib-section" aria-labelledby="ib-picture-title">
        <h3 id="ib-picture-title" className="ib-section__title">
          התמונה המלאה
        </h3>
        <div className="ib-tiles">
          {hasPlans ? <Tile label="הכסף שהשקעת" value={money(board.principal)} note="חוזר אליך בסוף המסלול" /> : null}
          <Tile
            label="קיבלת עד היום"
            value={money(board.to_date.cash)}
            note={
              board.earlier_plans.cash > 0
                ? `במזומן · כולל ${money(board.earlier_plans.cash)} ממסלולים קודמים`
                : board.this_year.cash > 0 && board.this_year.cash !== board.to_date.cash
                  ? `במזומן · מתוכם ${money(board.this_year.cash)} השנה`
                  : "במזומן"
            }
          />
          {hasSavings ? (
            <Tile label="נצבר בחיסכון" value={money(board.to_date.savings)} note="מצטרף אליך בסוף המסלול" />
          ) : null}
          {hasPlans ? (
            <Tile
              label="עוד צפוי לך"
              value={money(board.remaining.total)}
              note={
                hasSavings && board.remaining.savings > 0
                  ? `${money(board.remaining.cash)} מזומן + ${money(board.remaining.savings)} חיסכון`
                  : `עד ${formatDate(board.end_date)}`
              }
            />
          ) : null}
          {board.available_balance > 0 ? (
            <Tile label="יתרה זמינה" value={money(board.available_balance)} note="אפשר למשוך או להשקיע מחדש" />
          ) : null}
        </div>
      </section>

      {/* 3 · How much of the earnings already arrived. */}
      {hasPlans ? (
        <section className="ib-section" aria-labelledby="ib-earned-title">
          <h3 id="ib-earned-title" className="ib-section__title">
            {plans.length > 1 ? "כמה מהרווח במסלולים כבר אצלך" : "כמה מהרווח במסלול כבר אצלך"}
          </h3>
          <EarningsBar board={board} hasSavings={hasSavings} />
        </section>
      ) : null}

      {/* 4 · What waits at the end. */}
      {hasPlans ? <AtTheEnd board={board} hasSavings={hasSavings} /> : null}

      {/* 5 · The next payments; the whole schedule one tap away. */}
      {hasPlans ? <Schedule board={board} today={today} preview={preview} /> : null}

      {plans.length > 1 ? (
        <section className="ib-section" aria-labelledby="ib-plans-title">
          <h3 id="ib-plans-title" className="ib-section__title">
            לפי מסלול
          </h3>
          <div className="ib-plans">
            {plans.map((plan) => (
              <PlanCard key={plan.plan_id} plan={plan} today={today} />
            ))}
          </div>
        </section>
      ) : null}

      {moved > 0 || carried > 0 ? (
        <ul className="ib-notes">
          {moved > 0 ? <li>{money(moved)} מהחיסכון כבר נמשכו או הועברו לקרן, ולכן אינם כלולים ב"נצבר בחיסכון".</li> : null}
          {carried > 0 ? <li>החיסכון כולל {money(carried)} שעברו אליו ממסלול קודם.</li> : null}
        </ul>
      ) : null}

      {/* 6 · The numbers as a table, and what they mean. */}
      {hasPlans ? (
        <details className="ib-more">
          <summary>כל המספרים בטבלה</summary>
          <div className="table-wrap">
            {/* Periods as rows, cash / savings as columns: fits a phone screen. */}
            <table className="ib-table ib-table--summary">
              <caption className="ib-sr">ההכנסה מההשקעה: בחודש, עד היום, עוד צפוי ובסוף</caption>
              <thead>
                <tr>
                  <th scope="col">
                    <span className="ib-sr">תקופה</span>
                  </th>
                  <th scope="col">
                    <Swatch part="cash" /> מזומן
                  </th>
                  {hasSavings ? (
                    <>
                      <th scope="col">
                        <Swatch part="savings" /> חיסכון
                      </th>
                      <th scope="col">סה״כ</th>
                    </>
                  ) : null}
                </tr>
              </thead>
              <tbody>
                {(
                  [
                    ["בחודש", board.monthly],
                    ["עד היום", board.to_date],
                    ["עוד צפוי", board.remaining],
                  ] as const
                ).map(([label, row]) => (
                  <tr key={label}>
                    <th scope="row">{label}</th>
                    <td>{money(row.cash)}</td>
                    {hasSavings ? (
                      <>
                        <td>{money(row.savings)}</td>
                        <td>{money(row.total)}</td>
                      </>
                    ) : null}
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <th scope="row">בסוף</th>
                  <td>{money(board.at_end.cash)}</td>
                  {hasSavings ? (
                    <>
                      <td>{money(board.at_end.savings)}</td>
                      <td>{money(board.at_end.total)}</td>
                    </>
                  ) : null}
                </tr>
              </tfoot>
            </table>
          </div>
          <p className="ib-hint">
            "עד היום": מזומן — כל התשלומים שהתקבלו{board.earlier_plans.cash > 0 ? ", כולל מסלולים קודמים" : ""}
            {hasSavings ? "; חיסכון — מה שנצבר עד היום" : ""}. "עוד צפוי": עד סוף {plans.length > 1 ? "המסלולים" : "המסלול"}, לפי
            לוח התשלומים{hasSavings ? " והצבירה החודשית" : ""}.
          </p>
        </details>
      ) : null}

      <details className="ib-more">
        <summary>מה המספרים אומרים?</summary>
        <dl className="ib-glossary">
          <dt>הכסף שהשקעת</dt>
          <dd>הסכום שהעברת להשקעה. הוא נשאר שלך לאורך כל התקופה וחוזר אליך בסופה.</dd>
          <dt>מזומן</dt>
          <dd>הסכום שמשולם לך כל חודש. אחרי כל העברה תתבקש לאשר שקיבלת.</dd>
          {hasSavings ? (
            <>
              <dt>חיסכון</dt>
              <dd>חלק מהרווח שלא משולם כל חודש אלא נצבר בצד, ומצטרף אליך בסוף המסלול.</dd>
            </>
          ) : null}
          <dt>עוד צפוי לך</dt>
          <dd>התשלומים שנותרו עד סוף המסלול{hasSavings ? " והחיסכון שעוד ייצבר" : ""}.</dd>
          <dt>איך זה מחושב?</dt>
          <dd>
            {single
              ? `בכל חודש המסלול מניב ${formatPercent(single.rates.cash)} מהקרן במזומן${
                  single.rates.savings > 0 ? ` ו־${formatPercent(single.rates.savings)} לחיסכון` : ""
                }. `
              : ""}
            {hasSavings ? "החיסכון נצבר על הקרן בלבד, בכל חודש מלא שהושלם. " : ""}
            המספרים לקוחים מתנאי ההסכם שלך ומלוח התשלומים. הלוח רק מציג — הוא לא משנה שום סכום.
          </dd>
        </dl>
      </details>

      {!preview ? (
        <div className="ib-actions">
          <Link className="btn btn--primary" to="/investors">
            לפרטי ההשקעה
          </Link>
          <Link className="btn btn--ghost" to="/payments">
            התשלומים שלי
          </Link>
          {onDownloadMonthly ? (
            <MotionButton type="button" className="btn btn--ghost" disabled={monthlyBusy} onClick={onDownloadMonthly}>
              {monthlyBusy ? "מכינים דוח..." : "דוח חודשי (PDF)"}
            </MotionButton>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** Admin preview: loads one investor's board exactly as that investor sees it. */
export function InvestorBoardPreview({ investorId }: { investorId: number }) {
  const { data, error, loading, reload } = useAsync(() => api.investorBoard(investorId), [investorId]);
  if (loading) return <p className="ib-muted">טוען את הלוח של המשקיע...</p>;
  if (error || !data) {
    return (
      <div className="ib-muted">
        <p>{error ?? "לא ניתן לטעון את הלוח"}</p>
        <button type="button" className="btn btn--small" onClick={reload}>
          נסה שוב
        </button>
      </div>
    );
  }
  return <InvestorBoard board={data} preview />;
}
