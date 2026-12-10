// How the page proves it is the user's (the fragment #... is never sent to the server by the browser):
//  - Telegram Mini App (/voice button): Telegram puts its signed initData in the fragment (#tgWebAppData=...);
//  - single-use link of /voice: #c=<code>;
//  - iOS Shortcut: #<ASSISTANT_VOICE_TOKEN>.
// The first two are exchanged by POST /voice/open for a pass, used afterwards like the token. The fragment is removed
// from the address bar; the token (or pass) is kept for the tab (sessionStorage), to survive a reload.

const KEY = "voice-token";

export type Credential =
  | { kind: "token"; value: string }      // ready to use
  | { kind: "code"; value: string }       // to exchange (/voice/open)
  | { kind: "telegram"; value: string }   // to exchange (/voice/open)
  | { kind: "none"; value: "" };

/** Reads the fragment (or the token kept for the tab). */
export function readCredential(hash: string = location.hash): Credential {
  const h = hash.slice(1);
  if (h) {
    history.replaceState(null, "", location.pathname);
    const p = new URLSearchParams(h);
    const tg = p.get("tgWebAppData");
    if (tg) return { kind: "telegram", value: tg };
    const code = p.get("c");
    if (code) return { kind: "code", value: code };
    const token = decodeURIComponent(h);
    keepToken(token);
    return { kind: "token", value: token };
  }
  let token = "";
  try { token = sessionStorage.getItem(KEY) || ""; } catch { /* private browsing */ }
  return token ? { kind: "token", value: token } : { kind: "none", value: "" };
}

export function keepToken(token: string): void {
  try { sessionStorage.setItem(KEY, token); } catch { /* private browsing */ }
}

/** Inside Telegram (iOS/Android webview): tells it the page is ready and asks for the full height. No script from
 * telegram.org (the CSP only allows the server and OpenAI): the documented postEvent bridge of the webview. */
export function telegramReady(): void {
  const proxy = (window as unknown as { TelegramWebviewProxy?: { postEvent(t: string, d: string): void } })
    .TelegramWebviewProxy;
  try {
    proxy?.postEvent("web_app_ready", "");
    proxy?.postEvent("web_app_expand", "");
  } catch { /* outside Telegram */ }
}
