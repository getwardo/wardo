// node relay/worker.test.mjs: the relay with an in-memory KV (no network, no Cloudflare).
import assert from "node:assert/strict";
import worker from "./worker.js";

const store = new Map();
const env = { RETURNS: {
  get: async (k) => (store.has(k) ? store.get(k) : null),
  put: async (k, v) => { store.set(k, v); },
  delete: async (k) => { store.delete(k); },
} };
const get = (path) => worker.fetch(new Request(`https://getwardo.com${path}`), env);
const S = "abcdefghijklmnop1234";

assert.equal(await (await get("/oauth/health")).text(), "ok");
assert.equal((await get(`/oauth/poll?state=${S}`)).status, 204);
let r = await get(`/oauth/google?code=4%2F0Ab&scope=x&state=${S}`);
assert.equal(r.status, 200);
const html = await r.text();
assert.match(html, /Go back to Telegram/);
assert.equal(r.headers.get("Cache-Control"), "no-store");
r = await get(`/oauth/poll?state=${S}`);
assert.equal(await r.text(), `code=4%2F0Ab&scope=x&state=${S}`);
assert.equal((await get(`/oauth/poll?state=${S}`)).status, 204);      // once only
assert.equal((await get("/oauth/google?code=x&state=short")).status, 400);  // guessable state refused
assert.equal((await get(`/oauth/other?state=${S}`)).status, 404);
r = await get(`/oauth/bank?error=access_denied&state=${S}"><script>`);
assert.equal(r.status, 400);                                          // state with markup: refused
r = await get(`/oauth/bank?error=access_denied&state=${S}`);
assert.match(await r.text(), /Access not granted/);
assert.equal((await worker.fetch(new Request("https://getwardo.com/oauth/health", { method: "POST" }), env)).status, 405);
console.log("relay: ok");
