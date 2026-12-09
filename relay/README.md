# Authorization return relay

Google and the bank send your browser back to an address that must be declared in advance. Your Wardo server
usually has no public address, so this small Cloudflare Worker gives everyone the same one:
`https://getwardo.com/oauth/google` and `https://getwardo.com/oauth/bank`.

1. You approve on Google or in your bank's app; your browser lands on the relay, which keeps the return
   (`code`, `state`) for 15 minutes and tells you to go back to Telegram.
2. Your server, which created the `state`, asks the relay for it (`/oauth/poll?state=…`) every few seconds while
   it waits, gets it once (it is deleted right away) and finishes the connection.

What the relay sees: an authorization code and a random state, nothing else. The code is useless on its own:
exchanging it needs your Google client secret and a one-time PKCE verifier, or your Enable Banking private key,
which never leave your server. No account, no token, no email and no transaction goes through it.

Don't want it? Set `OAUTH_RELAY=` (empty) in `.env`: Google then uses a "Desktop app" client and you paste the return
address into Telegram, and the bank returns to your own server (`BANK_REDIRECT`, through Tailscale).

## Deploy (maintainers)

```bash
cd relay
npx wrangler kv namespace create RETURNS   # once: put the id in wrangler.toml
npx wrangler deploy
curl https://getwardo.com/oauth/health      # ok
```

Runs within the Cloudflare free plan (one write and a few reads per connection).
