// Token: in the fragment (#...) opened by the Shortcut; never sent to the server by the browser.
// It is removed from the address bar and kept for the tab (sessionStorage), to survive a reload.

const KEY = "voice-token";

export function readToken(): string {
  let token = "";
  const h = location.hash.slice(1);
  if (h) {
    token = decodeURIComponent(h);
    history.replaceState(null, "", location.pathname);
    try { sessionStorage.setItem(KEY, token); } catch { /* private browsing */ }
  } else {
    try { token = sessionStorage.getItem(KEY) || ""; } catch { /* same */ }
  }
  return token;
}
