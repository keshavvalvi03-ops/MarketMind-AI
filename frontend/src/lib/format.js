const CURRENCY = import.meta.env.VITE_CURRENCY || 'INR';
const LOCALE = import.meta.env.VITE_LOCALE || 'en-IN';

const compact = new Intl.NumberFormat(LOCALE, { style: 'currency', currency: CURRENCY, notation: 'compact', maximumSignificantDigits: 3 });
const full = new Intl.NumberFormat(LOCALE, { style: 'currency', currency: CURRENCY, maximumFractionDigits: 0 });
const precise = new Intl.NumberFormat(LOCALE, { style: 'currency', currency: CURRENCY, maximumFractionDigits: 2 });
const number = new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 1 });

// Below 1 lakh (100,000) show the full amount: some locales abbreviate thousands confusingly
// (en-IN compact writes 39,800 as "39.8T"). Larger amounts use compact lakh/crore or K/M forms.
export const money = (v) => (v == null ? '–' : Math.abs(v) < 100000 ? full.format(v) : compact.format(v));
export const moneyFull = (v) => (v == null ? '–' : full.format(v));
export const moneyPrecise = (v) => (v == null ? '–' : precise.format(v));
export const num = (v) => (v == null ? '–' : number.format(v));
export const pct = (v, digits = 1) => (v == null ? '–' : `${Number(v).toFixed(digits)}%`);
export const ratio = (v) => (v == null ? '–' : `${Number(v).toFixed(2)}x`);
export const signedPct = (v) => (v == null ? '–' : `${v > 0 ? '+' : ''}${Number(v).toFixed(0)}%`);

export const shortDate = (iso) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString(LOCALE, { day: 'numeric', month: 'short', year: 'numeric' }) : '';

/** The configured currency's symbol, e.g. "₹", sent to the chatbot so its answers match the UI. */
export const currencySymbol =
  new Intl.NumberFormat(LOCALE, { style: 'currency', currency: CURRENCY }).formatToParts(0).find((p) => p.type === 'currency')?.value || CURRENCY;
