// Live voice: continuous voice conversation (see src/assistant/channels/voice.py).
// The iPhone talks over WebRTC directly to OpenAI Realtime with an ephemeral key requested from the server; everything
// about the user goes through the ask_assistant tool, relayed to /voice/ask (the Claude brain).
import { hangup, init, isLive, NO_TOKEN, start } from "./call";
import { t } from "./i18n";
import { readToken } from "./token";
import { btn, renderButton, show, translatePage } from "./ui";

translatePage();
const token = readToken();
init(token);

btn.addEventListener("click", () => { if (isLive()) void hangup(t("Hung up.")); else if (!btn.disabled) void start(); });
// phone locked or page left: iOS cuts the mic, hang up cleanly
document.addEventListener("visibilitychange", () => { if (document.hidden && isLive()) void hangup(t("Hung up (page left).")); });
window.addEventListener("pagehide", () => { if (isLive()) void hangup(); });
if (!token) show(NO_TOKEN);
renderButton({ live: false, speaking: false, busy: 0 });
