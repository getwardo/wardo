// Live voice: continuous voice conversation (see src/assistant/channels/voice.py).
// The iPhone talks over WebRTC directly to OpenAI Realtime with an ephemeral key requested from the server; everything
// about the user goes through the ask_assistant tool, relayed to /voice/ask (the Claude brain).
import { hangup, init, isLive, NO_TOKEN, start } from "./call";
import { t } from "./i18n";
import { api } from "./server";
import { keepToken, readCredential, telegramReady } from "./token";
import { btn, renderButton, show, translatePage } from "./ui";

translatePage();
telegramReady();
renderButton({ live: false, speaking: false, busy: 0 });

btn.addEventListener("click", () => { if (isLive()) void hangup(t("Hung up.")); else if (!btn.disabled) void start(); });
// phone locked or page left: iOS cuts the mic, hang up cleanly
document.addEventListener("visibilitychange", () => { if (document.hidden && isLive()) void hangup(t("Hung up (page left).")); });
window.addEventListener("pagehide", () => { if (isLive()) void hangup(); });

async function boot(): Promise<void> {
  const cred = readCredential();
  if (cred.kind === "none") { show(NO_TOKEN); return; }
  if (cred.kind === "token") { init(cred.value); return; }
  // opened by /voice (Telegram button or single-use link): exchange for a pass, then call right away
  btn.disabled = true;
  try {
    const r = await api("", "/voice/open", cred.kind === "code" ? { code: cred.value } : { init_data: cred.value });
    keepToken(r.token);
    init(r.token);
  } catch (e) {
    show((e as { message?: string } | null)?.message || String(e));
    return;
  } finally {
    btn.disabled = false;
  }
  void start();  // without a tap: allowed once the mic is captured; otherwise the error shows and the button stays
}

void boot();
