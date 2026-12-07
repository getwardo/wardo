// UI: voice.html elements, displayed state, button, subtitles.
import { LANG, LOCALE, t } from "./i18n";

function byId<T extends HTMLElement>(id: string, type: new () => T): T {
  const el = document.getElementById(id);
  if (!(el instanceof type)) throw new Error("voice.html: missing element #" + id);
  return el;
}

export const btn = byId("btn", HTMLButtonElement);
const label = byId("label", HTMLSpanElement);
const stateEl = byId("state", HTMLParagraphElement);
const timeEl = byId("time", HTMLParagraphElement);
const msgEl = byId("msg", HTMLParagraphElement);
const logEl = byId("log", HTMLOListElement);
export const out = byId("out", HTMLAudioElement);

/** Static texts of voice.html, in the page language (the HTML holds the English ones). */
export function translatePage(): void {
  document.documentElement.lang = LANG;
  document.title = t("Voice");
  const h1 = document.querySelector("h1");
  if (h1) h1.textContent = t("Voice");
  stateEl.textContent = t("Tap to talk");
  logEl.setAttribute("aria-label", t("Subtitles"));
}

/** Class of a log line (see voice.css: #log li.user, .sep, .tool). */
export type LineKind = "user" | "assistant" | "tool" | "sep";

/** What decides how the button looks. */
export interface ButtonState {
  live: boolean;
  speaking: boolean;
  busy: number;
}

/** State line above the button ("Listening", "The assistant is speaking…"...). */
export function setState(text: string): void { stateEl.textContent = text; }

/** Message below the button (errors, end of call); empty clears it. */
export function show(text?: string | null): void { msgEl.textContent = text || ""; }

export function setTime(text: string): void { timeEl.textContent = text; }

export function renderButton(s: ButtonState): void {
  btn.classList.toggle("live", s.live);
  btn.classList.toggle("speaking", s.live && s.speaking);
  btn.classList.toggle("listening", s.live && !s.speaking && !s.busy);
  label.textContent = s.live ? t("Hang up") : t("Talk");
  btn.setAttribute("aria-label", s.live ? t("Hang up") : t("Talk to the assistant"));
}

export function line(cls: LineKind, text: string): void {
  const li = document.createElement("li");
  li.className = cls;
  li.textContent = text;
  logEl.appendChild(li);
  li.scrollIntoView({ block: "end", behavior: "smooth" });
}

/** Subtitles stay on screen from one call to the next: a timestamped separator marks the new call. */
export function separatorIfNeeded(): void {
  if (logEl.childElementCount) line("sep", "— " + new Date().toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" }) + " —");
}

/** "m:ss · N min left" */
export function formatClock(elapsedS: number, leftS: number): string {
  return t("{m}:{ss} · {left} min left", {
    m: Math.floor(elapsedS / 60), ss: String(Math.floor(elapsedS % 60)).padStart(2, "0"), left: Math.ceil(leftS / 60) });
}
