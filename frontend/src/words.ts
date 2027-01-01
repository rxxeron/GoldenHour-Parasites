/** Turns amounts, times and the backend's codes into words. */

import { createContext, useContext } from "react";

export const BankNames = createContext<Record<string, string>>({});

export function useBankNames() {
  return useContext(BankNames);
}

export function taka(amount: number): string {
  return `${amount.toLocaleString("en-US")} Tk`;
}

export function dollars(amount: number): string {
  return `$${amount.toFixed(amount > 0 && amount < 0.1 ? 4 : 2)}`;
}

/** Never rounds up to 100% when part < total. */
export function percent(part: number, total: number): string {
  if (total <= 0) return "—";
  if (part >= total) return "100%";
  if (part <= 0) return "0%";
  const share = (100 * part) / total;
  return share < 1 ? "<1%" : `${Math.floor(share)}%`;
}

const CITY = { timeZone: "Asia/Dhaka" } as const;

/** Events carry the city's time, so every officer reads the same clock. */
export function clock(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-US", { ...CITY, hour: "numeric", minute: "2-digit" });
}

export function clockSeconds(date: Date): string {
  return date.toLocaleTimeString("en-US", { ...CITY, hour: "numeric", minute: "2-digit", second: "2-digit" });
}

export function day(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { ...CITY, day: "numeric", month: "long", year: "numeric" });
}

export function count(amount: number, one: string, many = `${one}s`): string {
  return `${amount} ${amount === 1 ? one : many}`;
}

export type Tone = "urgent" | "unsure" | "working" | "frozen" | "good" | "plain";

const OUTCOMES: Record<string, [string, Tone]> = {
  RECOVERED: ["Recovered", "good"],
  PARTIAL: ["Partly recovered", "working"],
  LOST: ["Lost", "plain"],
  REJECTED: ["Not a theft", "plain"],
  DUPLICATE: ["Same as another case", "plain"],
  RELEASED: ["Released", "good"],
  RELEASE_REFUSED: ["Stays frozen", "plain"],
};

export function outcome(code: string): [string, Tone] {
  return OUTCOMES[code] ?? [sentence(code), "plain"];
}

/** SOME_CODE becomes "Some code". */
export function sentence(code: string): string {
  const text = code.replaceAll("_", " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Bank ids become names, and codes such as HOW_IT_HAPPENED become words. */
export function plain(text: string, names: Record<string, string>): string {
  const inWords = (code: string) => (code.includes("_") ? code.replaceAll("_", " ").toLowerCase() : code);
  return text
    .replace(/\bClosed as ([A-Z_]+)/g, (_, code: string) => `Closed the case: ${outcome(code)[0].toLowerCase()}`)
    .replace(/\b[A-Z]{3,}(?:_[A-Z]+)*\b/g, (code) => names[code] ?? inWords(code))
    .replace(/\bCRIMINAL\b/g, "looks criminal")
    .replace(/\bHONEST\b/g, "looks honest")
    .replace(/\bUNSURE\b/g, "unsure");
}

export function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
