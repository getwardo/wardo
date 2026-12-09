// Return relay of the authorizations: Google and the bank send the browser back to a fixed public address
// (https://getwardo.com/oauth/google or /bank), the same for every Wardo server. This Worker keeps the query of
// that return (code, state) for 15 minutes; the user's server, which knows the state, fetches it once and deletes it.
// Nothing else is kept. The code alone is useless: exchanging it needs the client secret and the PKCE verifier
// (Google) or the application's private key (Enable Banking), which never leave the user's server.
//
// GET /oauth/health            -> "ok"
// GET /oauth/<kind>?...&state= -> stored, page "go back to Telegram" (kind: google, bank)
// GET /oauth/poll?state=...    -> 200 + the query (once), or 204 while nothing came back

const KINDS = new Set(["google", "bank"]);
const STATE = /^[A-Za-z0-9_-]{16,128}$/;
const TTL = 900;

const HEADERS = {
  "Cache-Control": "no-store",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
};

function text(body, status = 200) {
  return new Response(body, { status, headers: { ...HEADERS, "Content-Type": "text/plain; charset=utf-8" } });
}

function escape(s) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function page(title, body, status = 200) {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>${escape(title)} · Wardo</title>
<style>body{font:17px/1.5 system-ui,sans-serif;max-width:34rem;margin:12vh auto;padding:0 1.2rem;color:#1d1d1f}
h1{font-size:1.5rem}pre{white-space:pre-wrap;word-break:break-all;background:#f2f2f4;padding:.8rem;border-radius:8px;
font-size:.8rem}small{color:#6e6e73}</style></head><body>${body}</body></html>`;
  return new Response(html, {
    status,
    headers: {
      ...HEADERS,
      "Content-Type": "text/html; charset=utf-8",
      "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "GET") return text("method not allowed", 405);
    const kind = url.pathname.replace(/^\/oauth\/?/, "").replace(/\/$/, "");
    const state = url.searchParams.get("state") || "";

    if (kind === "health") return text("ok");

    if (kind === "poll") {
      if (!STATE.test(state)) return text("bad state", 400);
      const query = await env.RETURNS.get(`r:${state}`);
      if (query === null) return new Response(null, { status: 204, headers: HEADERS });
      await env.RETURNS.delete(`r:${state}`);
      return text(query);
    }

    if (!KINDS.has(kind)) return text("not found", 404);
    if (!STATE.test(state) || url.search.length > 4096) {
      return page("Link not valid", "<h1>This link is not valid</h1><p>Go back to Telegram and ask Wardo for a new one.</p>", 400);
    }
    await env.RETURNS.put(`r:${state}`, url.search.slice(1), { expirationTtl: TTL });
    const refused = url.searchParams.has("error");
    return page(refused ? "Not connected" : "Connected", `
<h1>${refused ? "Access not granted" : "✅ Done"}</h1>
<p>${refused ? "Go back to Telegram: Wardo tells you what happened." : "Go back to Telegram: Wardo finishes the connection and confirms it there within a minute."}</p>
<p><small>Nothing in Telegram after two minutes? Copy this text and send it to your bot:</small></p>
<pre>${escape(url.href)}</pre>`);
  },
};
