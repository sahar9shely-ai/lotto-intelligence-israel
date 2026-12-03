import type { Investor, Quote } from "../types/investments";
import { quotePdfFileName } from "./quotePdf";
import { canSendQuoteAccessMessage } from "./quoteStatus";

/** Digits only, Israeli mobiles become 9725XXXXXXXX. */
export function toWhatsAppNumber(phone?: string | null): string | null {
  const raw = (phone || "").trim();
  if (!raw) return null;
  let digits = raw.replace(/[^\d]/g, "");
  if (digits.startsWith("00")) digits = digits.slice(2);
  if (digits.startsWith("972")) {
    return digits.length >= 11 && digits.length <= 15 ? digits : null;
  }
  if (digits.startsWith("0") && digits.length === 10) return `972${digits.slice(1)}`;
  if (digits.length === 9 && digits.startsWith("5")) return `972${digits}`;
  return null;
}

export function formatPhoneDisplay(phone?: string | null): string {
  const raw = (phone || "").trim();
  if (!raw) return "";
  const digits = raw.replace(/[^\d]/g, "");
  let local = digits;
  if (local.startsWith("972")) local = `0${local.slice(3)}`;
  if (local.length === 10 && local.startsWith("05")) {
    return `${local.slice(0, 3)}-${local.slice(3, 6)}-${local.slice(6)}`;
  }
  return raw;
}

/** Short gender-neutral note. Financial details stay in the PDF. */
export function buildQuoteWhatsAppMessage(quote: Quote): string {
  const name = quote.prospect_name.trim() || "שלום";
  return [`היי ${name},`, "", "מצורפת הצעת ההשקעה ב-PDF.", "אם יש שאלות — אפשר לפנות אליי."].join(
    "\n",
  );
}

type AccessShareTarget = {
  name: string;
  phone?: string | null;
  access_username?: string | null;
  access_password?: string | null;
};

export function buildAccessWhatsAppMessage(
  target: AccessShareTarget,
  publicUrl?: string | null,
): string {
  const name = target.name.trim() || "שלום";
  const lines = [`היי ${name},`, "", "מצורפים פרטי הכניסה שלך לתזרים:"];
  if (publicUrl) lines.push(`קישור לאתר: ${publicUrl}`);
  if (target.access_username) lines.push(`שם משתמש: ${target.access_username}`);
  if (target.access_password) lines.push(`סיסמה: ${target.access_password}`);
  lines.push("", "אם יש שאלות — אפשר לפנות אליי.");
  return lines.join("\n");
}

function quoteAccessTarget(quote: Quote): AccessShareTarget {
  return {
    name: quote.prospect_name,
    phone: quote.phone,
    access_username: quote.access_username,
    access_password: quote.access_password,
  };
}

/** PDF share text: offer note before convert, login details only after transfer. */
export function buildQuoteWhatsAppShareMessage(quote: Quote, publicUrl?: string | null): string {
  if (canSendQuoteAccessMessage(quote.status)) {
    return buildAccessWhatsAppMessage(quoteAccessTarget(quote), publicUrl);
  }
  return buildQuoteWhatsAppMessage(quote);
}

export function whatsAppQuoteShareUrl(quote: Quote, publicUrl?: string | null): string | null {
  const number = toWhatsAppNumber(quote.phone);
  if (!number) return null;
  const text = encodeURIComponent(buildQuoteWhatsAppShareMessage(quote, publicUrl));
  return `https://wa.me/${number}?text=${text}`;
}

export function whatsAppOfferUrl(quote: Quote): string | null {
  const number = toWhatsAppNumber(quote.phone);
  if (!number) return null;
  const text = encodeURIComponent(buildQuoteWhatsAppMessage(quote));
  return `https://wa.me/${number}?text=${text}`;
}

/** Plaintext passwords are erased once used to sign in; this is how the admin resends a login. */
export const RESEND_LOGIN_HINT =
  "הסיסמה לא נשמרת אחרי שהמשקיע מתחבר (אבטחה). לשליחה מחדש: במסך המשתמשים הקלידו סיסמה חדשה, סמנו „פתח וואטסאפ” ושמרו";

export function whatsAppAccessUrl(
  target: AccessShareTarget,
  publicUrl?: string | null,
): string | null {
  const number = toWhatsAppNumber(target.phone);
  if (!number) return null;
  const text = encodeURIComponent(buildAccessWhatsAppMessage(target, publicUrl));
  return `https://wa.me/${number}?text=${text}`;
}

export type PaymentNudgeShare = {
  investorName: string;
  phone?: string | null;
  dueDate: string;
  amount: number;
  href: string;
  businessDaysWaiting: number;
};

export function paymentConfirmAbsoluteUrl(href: string, publicUrl?: string | null): string {
  const base = (publicUrl || (typeof window !== "undefined" ? window.location.origin : "")).replace(
    /\/$/,
    "",
  );
  if (href.startsWith("http")) return href;
  return `${base}${href.startsWith("/") ? href : `/${href}`}`;
}

export function buildPaymentNudgeWhatsAppMessage(
  row: PaymentNudgeShare,
  publicUrl?: string | null,
): string {
  const name = row.investorName.trim() || "שלום";
  const month = row.dueDate.slice(0, 7);
  const [year, mon] = month.split("-");
  const monthLabel = mon && year ? `${mon}/${year}` : row.dueDate;
  const amount = Math.round(row.amount).toLocaleString("he-IL");
  const link = paymentConfirmAbsoluteUrl(row.href, publicUrl);
  return [
    `היי ${name},`,
    "",
    `עברו ${row.businessDaysWaiting} ימי עסקים מאז שנשלחה ההעברה לחודש ${monthLabel} בסך ${amount} ₪.`,
    "אפשר לאשר קבלת התשלום כאן:",
    link,
    "",
    "תודה,",
    "תזרים",
  ].join("\n");
}

export function whatsAppPaymentNudgeUrl(
  row: PaymentNudgeShare,
  publicUrl?: string | null,
): string | null {
  const number = toWhatsAppNumber(row.phone);
  if (!number) return null;
  const text = encodeURIComponent(buildPaymentNudgeWhatsAppMessage(row, publicUrl));
  return `https://wa.me/${number}?text=${text}`;
}

export type OnBehalfConfirmation = {
  investorName: string;
  phone?: string | null;
  dueDate: string;
  amount: number;
};

/** Message the admin sends after confirming receipt on the investor's behalf. */
export function buildOnBehalfConfirmedMessage(row: OnBehalfConfirmation): string {
  const name = row.investorName.trim() || "שלום";
  const [year, mon] = row.dueDate.slice(0, 7).split("-");
  const monthLabel = mon && year ? `${mon}/${year}` : row.dueDate;
  const amount = Math.round(row.amount).toLocaleString("he-IL");
  return [
    `שלום ${name},`,
    "",
    `בהמשך לאישורכם, ההעברה עבור חודש ${monthLabel} על סך ${amount} ₪ אושרה ונרשמה במערכת כהתקבלה.`,
    "האישור מופיע גם בתיק שלכם בתזרים.",
    "אם משהו לא מסתדר — עדכנו אותי ואתקן.",
    "",
    "תודה,",
    "תזרים",
  ].join("\n");
}

export function whatsAppOnBehalfConfirmedUrl(row: OnBehalfConfirmation): string | null {
  const number = toWhatsAppNumber(row.phone);
  if (!number) return null;
  return `https://wa.me/${number}?text=${encodeURIComponent(buildOnBehalfConfirmedMessage(row))}`;
}

export function canSharePdfFile(file: File): boolean {
  const nav = navigator as Navigator & { canShare?: (data: ShareData) => boolean };
  try {
    return typeof nav.canShare === "function" && nav.canShare({ files: [file] });
  } catch {
    return false;
  }
}

export function isShareAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

/** Share sheet with PDF attached — works on many phones (pick WhatsApp). */
export async function shareQuotePdf(
  quote: Quote,
  file: File,
  message = buildQuoteWhatsAppMessage(quote),
): Promise<void> {
  const shareName = quotePdfFileName(quote);
  const shareFile =
    file.name === shareName
      ? file
      : new File([file], shareName, { type: file.type || "application/pdf", lastModified: file.lastModified });
  if (!canSharePdfFile(shareFile) || typeof navigator.share !== "function") {
    throw new Error("הדפדפן לא תומך בשיתוף קובץ — צרפו את ה-PDF ידנית בוואטסאפ");
  }
  await navigator.share({
    files: [shareFile],
    text: message,
    title: shareName.replace(/\.pdf$/i, ""),
  });
}

export async function copyQuoteWhatsAppMessage(quote: Quote): Promise<void> {
  await navigator.clipboard.writeText(buildQuoteWhatsAppMessage(quote));
}

export async function copyAccessWhatsAppMessage(
  target: Investor | AccessShareTarget,
  publicUrl?: string | null,
): Promise<void> {
  await navigator.clipboard.writeText(buildAccessWhatsAppMessage(target, publicUrl));
}
