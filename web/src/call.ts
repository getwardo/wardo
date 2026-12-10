// Call flow: opening (mic, ephemeral key, WebRTC), voice model events, tools,
// heartbeats (every 15 s and after each response), limits (duration, silence) and hang-up.
// The server clock is authoritative (voice.heartbeat): the page only warns and hangs up earlier.
import { acknowledge, addTurn, payload, resetJournal } from "./journal";
import { t } from "./i18n";
import { GeminiLink, unlockAudio } from "./gemini";
import { RealtimeLink, type LinkHandlers, type VoiceLink } from "./link";
import { isCompletedCall, type ClientEvent, type FunctionCallItem, type ServerEvent } from "./realtime";
import { api, type JournalRequest, type JournalResponse } from "./server";
import { ASK_TOOL, askAssistant, COPY_TOOL, copyToTelegram, HANGUP_TOOL, UNKNOWN_TOOL, type ToolOutput } from "./tools";
import { btn, formatClock, out, renderButton, separatorIfNeeded, setState, setTime, show } from "./ui";
import { addTranscribeUsage, addUsage, resetUsage } from "./usage";
import { keepScreenOn, releaseScreen } from "./wakelock";

const HEARTBEAT_MS = 15000;
const BYE = t("See you soon.");
export const NO_TOKEN = t("Open this page with /voice in Telegram (or its iOS Shortcut): the token is missing.");

let token = "";
let link: VoiceLink | null = null;
let mic: MediaStream | null = null;

let sid = 0;                 // voice_sessions.id; 0 outside a call
let live = false;            // connected to OpenAI
let ending = false;          // hang-up in progress or done (reset on the next call)
let speaking = false;        // the voice model is speaking (output audio buffer)
let busy = 0;                // tools in progress
let hangAfter = false;       // hang-up requested: wait for the goodbye sentence to finish
let warned = false;          // "one minute left" already said
let startedAt = 0, lastActivity = 0, maxS = 0, idleS = 60;
let beat = 0, clock = 0;     // setInterval

export function init(tok: string): void { token = tok; }
export function isLive(): boolean { return live; }

function ui(): void { renderButton({ live, speaking, busy }); }
function send(ev: ClientEvent): void { link?.send(ev); }

function postJournal(path: "/voice/log" | "/voice/end", p: JournalRequest, keepalive?: boolean): Promise<JournalResponse> {
  return api(token, path, p, keepalive);
}

async function heartbeat(): Promise<void> {
  if (!sid) return;
  const p = payload(sid);
  try {
    const d = await postJournal("/voice/log", p);
    acknowledge(p);
    if (d.ended) void hangup(t("Voice time is up for this call."));
  } catch { /* network: the next heartbeat resends everything */ }
}

async function handleCalls(calls: FunctionCallItem[]): Promise<void> {
  let hang = false;
  busy++;
  ui();
  try {
    for (const c of calls) {
      let res: ToolOutput;
      if (c.name === HANGUP_TOOL) {
        hang = true;
        res = { ok: true };
      } else if (c.name === ASK_TOOL) {
        res = await askAssistant(c, async (question) => (await api(token, "/voice/ask", { session_id: sid, question })).answer);
      } else if (c.name === COPY_TOOL) {
        res = await copyToTelegram(c, async (text) => (await api(token, "/voice/copy", { session_id: sid, text })).answer);
      } else {
        res = UNKNOWN_TOOL;
      }
      send({ type: "conversation.item.create",
        item: { type: "function_call_output", call_id: c.call_id, output: JSON.stringify(res) } });
    }
  } finally {
    busy--;
    lastActivity = Date.now();
    ui();
  }
  if (hang) {
    hangAfter = true;
    if (!speaking) setTimeout(() => void hangup(BYE), 1500);
    setTimeout(() => void hangup(BYE), 8000);  // in case the end of playback is not signalled
    return;
  }
  send({ type: "response.create" });
}

function onEvent(ev: ServerEvent): void {
  switch (ev.type) {
    case "input_audio_buffer.speech_started":
      lastActivity = Date.now();
      setState(t("Listening…"));
      break;
    case "conversation.item.input_audio_transcription.completed":
      addTurn("user", ev.transcript);
      addTranscribeUsage(ev.usage);
      break;
    case "response.output_audio_transcript.done":
      addTurn("assistant", ev.transcript);
      break;
    case "output_audio_buffer.started":
      speaking = true;
      lastActivity = Date.now();
      setState(t("The assistant is speaking…"));
      ui();
      break;
    case "output_audio_buffer.stopped":
    case "output_audio_buffer.cleared":
      speaking = false;
      lastActivity = Date.now();
      if (!busy) setState(t("Listening"));
      ui();
      if (hangAfter) setTimeout(() => void hangup(BYE), 400);
      break;
    case "response.done": {
      const r = ev.response || {};
      addUsage(r.usage);
      const calls = (r.output || []).filter(isCompletedCall);
      if (calls.length) void handleCalls(calls);
      void heartbeat();
      break;
    }
    case "error":
      show((ev.error && ev.error.message) || t("OpenAI error"));
      break;
    default:
      break;
  }
}

function tickClock(): void {
  if (!live) return;
  const el = (Date.now() - startedAt) / 1000, left = Math.max(0, maxS - el);
  setTime(formatClock(el, left));
  if (left <= 60 && !warned && !speaking && !busy) {
    warned = true;
    send({ type: "response.create",
      response: { instructions: t("Tell the user in one sentence that about one minute of the call is left.") } });
  }
  if (left <= 0) { void hangup(t("Maximum call duration reached.")); return; }
  if (!speaking && !busy && Date.now() - lastActivity > idleS * 1000) void hangup(t("Hung up after a silence."));
}

function errorText(e: unknown): string {
  return (e as { message?: string } | null)?.message || String(e);
}

export async function start(): Promise<void> {
  if (!token) { show(NO_TOKEN); return; }
  show("");
  // the conversation stays on screen from one call to the next (no longer sent to Telegram): just a separator
  separatorIfNeeded();
  resetJournal(); sid = 0; warned = false; hangAfter = false; ending = false; speaking = false; busy = 0;
  resetUsage();
  btn.disabled = true;
  setState(t("Connecting…"));
  try {
    out.play().catch(() => {});  // unlocks playback on iOS (user gesture)
    unlockAudio();               // same for Web Audio (Gemini voice), before any await
    mic = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    const s = await api(token, "/voice/session");
    sid = s.session_id; maxS = s.max_seconds; idleS = s.idle_seconds || 60;
    const handlers: LinkHandlers = {
      onTrack: (stream) => { out.srcObject = stream; },
      onConnectionStateChange: () => {
        if (link && (link.connectionState === "failed" || link.connectionState === "closed")) void hangup(t("Connection lost."));
      },
      onEvent,
      onOpen: () => send({ type: "response.create",
        response: { instructions: t("Greet the user in four words at most, for example “Yes, I'm listening.”") } }),
    };
    link = s.provider === "gemini" && s.ws_url ? new GeminiLink(mic, s.ws_url, s.model, handlers)
      : new RealtimeLink(mic, handlers);
    await link.connect(s.client_secret);
    live = true;
    startedAt = lastActivity = Date.now();
    beat = setInterval(() => void heartbeat(), HEARTBEAT_MS);
    clock = setInterval(tickClock, 1000);
    await keepScreenOn();
    setState(t("Listening"));
  } catch (e) {
    show(errorText(e));
    setState(t("Tap to talk"));
    await hangup(null, true);
  } finally {
    btn.disabled = false;
    ui();
  }
}

export async function hangup(msg?: string | null, quiet?: boolean): Promise<void> {
  if (ending) return;
  ending = true;
  live = false; speaking = false;
  clearInterval(beat); clearInterval(clock);
  link?.close();
  if (mic) mic.getTracks().forEach((tr) => tr.stop());
  releaseScreen();
  link = null; mic = null;
  out.srcObject = null;
  if (sid) {
    const p = payload(sid);
    try { await postJournal("/voice/end", p, true); } catch { /* the server will close the call on its own */ }
    sid = 0;
  }
  if (!quiet) { setState(t("Tap to talk")); if (msg) show(msg); }
  setTime("");
  ui();
}

