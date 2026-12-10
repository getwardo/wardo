// Direct WebSocket connection to Gemini Live: audio never goes through the server, which only provides a single-use
// token with the session setup locked inside (instructions, tools, voice: voice._gemini_setup).
// Translates Gemini messages into the events call.ts already handles (realtime.ts, the OpenAI shape), so the call
// logic (tools, heartbeats, limits, hang-up) stays the same for both providers.
//  - mic: Web Audio, downsampled to 16 kHz, 16-bit PCM little-endian, base64 (realtimeInput.audio);
//  - voice: 24 kHz PCM chunks (serverContent.modelTurn), queued one after the other; cleared when interrupted;
//  - tools: toolCall -> function_call items; function_call_output -> toolResponse (NON_BLOCKING: the result is
//    said once the voice is idle, WHEN_IDLE);
//  - subtitles: inputTranscription / outputTranscription, accumulated per turn;
//  - usage: usageMetadata of the turn (modality details), sent with the end of the turn.
import { t } from "./i18n";
import type { LinkHandlers, VoiceLink } from "./link";
import type { ClientEvent, FunctionCallItem, ResponseUsage, ServerEvent } from "./realtime";

const IN_RATE = 16000;
const OUT_RATE = 24000;
const BLOCKING = new Set(["hang_up", "send_to_telegram"]);  // voice.GEMINI_BLOCKING: no scheduling in their response

interface ModalityCount { modality?: string; tokenCount?: number }
interface GeminiUsage {
  promptTokensDetails?: ModalityCount[];
  responseTokensDetails?: ModalityCount[];
  cacheTokensDetails?: ModalityCount[];
  thoughtsTokenCount?: number;
}
interface GeminiMessage {
  setupComplete?: object;
  serverContent?: {
    modelTurn?: { parts?: { inlineData?: { mimeType?: string; data?: string } }[] };
    inputTranscription?: { text?: string };
    outputTranscription?: { text?: string };
    interrupted?: boolean;
    turnComplete?: boolean;
  };
  toolCall?: { functionCalls?: { id?: string; name?: string; args?: unknown }[] };
  toolCallCancellation?: { ids?: string[] };
  usageMetadata?: GeminiUsage;
  goAway?: object;
}

type State = "new" | "connecting" | "connected" | "failed" | "closed";

let shared: AudioContext | null = null;

/** Creates (or resumes) the audio context: to call synchronously in the tap's handler (iOS needs a gesture). */
export function unlockAudio(): AudioContext {
  shared ??= new AudioContext();
  void shared.resume().catch(() => {});
  return shared;
}

function sum(list: ModalityCount[] | undefined, modality: string): number {
  return (list || []).filter((d) => d.modality === modality).reduce((a, d) => a + (d.tokenCount || 0), 0);
}

/** Gemini usage of a turn -> the OpenAI shape that usage.ts counts. */
export function toUsage(u: GeminiUsage): ResponseUsage {
  const p = u.promptTokensDetails, c = u.cacheTokensDetails, r = u.responseTokensDetails;
  return {
    input_token_details: { text_tokens: sum(p, "TEXT"), audio_tokens: sum(p, "AUDIO"),
      cached_tokens_details: { text_tokens: sum(c, "TEXT"), audio_tokens: sum(c, "AUDIO") } },
    output_token_details: { text_tokens: sum(r, "TEXT") + (u.thoughtsTokenCount || 0), audio_tokens: sum(r, "AUDIO") },
  };
}

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Float samples at `rate` -> 16 kHz 16-bit PCM (average over each output sample's window). */
export function toPcm16(input: Float32Array, rate: number): Int16Array {
  const ratio = rate / IN_RATE, n = Math.floor(input.length / ratio), out = new Int16Array(n);
  for (let i = 0; i < n; i++) {
    const a = Math.floor(i * ratio), b = Math.max(a + 1, Math.min(input.length, Math.floor((i + 1) * ratio)));
    let s = 0;
    for (let j = a; j < b; j++) s += input[j]!;
    out[i] = Math.round(Math.max(-1, Math.min(1, s / (b - a))) * 0x7fff);
  }
  return out;
}

export class GeminiLink implements VoiceLink {
  private ws: WebSocket | null = null;
  private readonly ctx: AudioContext;
  private source: MediaStreamAudioSourceNode | null = null;
  private proc: ScriptProcessorNode | null = null;
  private state: State = "new";
  private queue: AudioBufferSourceNode[] = [];
  private playAt = 0;
  private speaking = false;
  private heard = "";   // user's words of the current turn
  private said = "";    // voice's words of the current turn
  private usage: GeminiUsage | null = null;
  private readonly names = new Map<string, string>();  // call id -> tool name
  private readonly cancelled = new Set<string>();

  constructor(private readonly mic: MediaStream, private readonly url: string, private readonly model: string,
              private readonly h: LinkHandlers) {
    this.ctx = unlockAudio();
  }

  get connectionState(): string { return this.state; }

  /** Opens the WebSocket with the token and waits for setupComplete; throws if Google refuses. */
  async connect(token: string): Promise<void> {
    this.state = "connecting";
    await this.ctx.resume().catch(() => {});
    if (this.ctx.state !== "running") throw new Error(t("Tap to talk"));  // no gesture yet (iOS): the button stays
    const ws = new WebSocket(this.url + "?access_token=" + encodeURIComponent(token));
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    await new Promise<void>((resolve, reject) => {
      ws.onopen = () => { ws.send(JSON.stringify({ setup: { model: "models/" + this.model } })); };
      ws.onmessage = (e: MessageEvent<string | ArrayBuffer>) => {
        let m: GeminiMessage;
        try {
          m = JSON.parse(typeof e.data === "string" ? e.data : new TextDecoder().decode(e.data)) as GeminiMessage;
        } catch { return; }
        if (m.setupComplete && this.state === "connecting") {
          this.state = "connected";
          this.startMic();
          resolve();
          this.h.onOpen();
          return;
        }
        this.onMessage(m);
      };
      ws.onclose = (e: CloseEvent) => {
        const was = this.state;
        this.state = was === "connecting" ? "failed" : "closed";
        this.stopPlayback();
        if (was === "connecting") {
          reject(new Error(t("Google refused the connection ({status})", { status: e.code })
            + (e.reason ? ": " + e.reason : "")));
        } else if (was === "connected") {
          this.h.onConnectionStateChange();
        }
      };
    });
  }

  private startMic(): void {
    this.source = this.ctx.createMediaStreamSource(this.mic);
    // ScriptProcessor (not AudioWorklet): no extra script to serve under the CSP, and enough for 16 kHz speech
    this.proc = this.ctx.createScriptProcessor(4096, 1, 1);
    this.proc.onaudioprocess = (e: AudioProcessingEvent) => {
      if (this.state !== "connected") return;
      const pcm = toPcm16(e.inputBuffer.getChannelData(0), this.ctx.sampleRate);
      this.sendJson({ realtimeInput: { audio: { data: toBase64(pcm.buffer as ArrayBuffer),
        mimeType: `audio/pcm;rate=${IN_RATE}` } } });
    };
    this.source.connect(this.proc);
    this.proc.connect(this.ctx.destination);  // Safari only processes a connected node (its output is silence)
  }

  private emit(ev: ServerEvent): void { this.h.onEvent(ev); }

  private flushHeard(): void {
    if (this.heard.trim()) this.emit({ type: "conversation.item.input_audio_transcription.completed", transcript: this.heard.trim() });
    this.heard = "";
  }

  private flushSaid(): void {
    if (this.said.trim()) this.emit({ type: "response.output_audio_transcript.done", transcript: this.said.trim() });
    this.said = "";
  }

  private onMessage(m: GeminiMessage): void {
    if (m.usageMetadata) this.usage = m.usageMetadata;  // the turn's count: kept until the end of the turn
    const sc = m.serverContent;
    if (sc) {
      const heard = sc.inputTranscription?.text;
      if (heard) {
        if (!this.heard) this.emit({ type: "input_audio_buffer.speech_started" });
        this.heard += heard;
      }
      for (const p of sc.modelTurn?.parts || []) {
        if (p.inlineData?.data && (p.inlineData.mimeType || "").startsWith("audio/")) {
          this.flushHeard();
          this.play(p.inlineData.data);
        }
      }
      if (sc.outputTranscription?.text) this.said += sc.outputTranscription.text;
      if (sc.interrupted) {
        this.stopPlayback();
        this.emit({ type: "output_audio_buffer.cleared" });
        this.flushSaid();
      }
      if (sc.turnComplete) {
        this.flushHeard();
        this.flushSaid();
        const usage: ResponseUsage | undefined = this.usage ? toUsage(this.usage) : undefined;
        this.usage = null;
        this.emit({ type: "response.done", response: usage ? { usage, output: [] } : { output: [] } });
      }
    }
    for (const id of m.toolCallCancellation?.ids || []) this.cancelled.add(id);
    const calls = m.toolCall?.functionCalls || [];
    if (calls.length) {
      this.flushHeard();
      const items: FunctionCallItem[] = calls.filter((c) => c.id && c.name).map((c) => {
        this.names.set(c.id!, c.name!);
        return { type: "function_call", status: "completed", name: c.name!, call_id: c.id!,
          arguments: JSON.stringify(c.args ?? {}) };
      });
      this.emit({ type: "response.done", response: { output: items } });
    }
  }

  private play(b64: string): void {
    const bin = atob(b64), n = bin.length >> 1, samples = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const v = bin.charCodeAt(2 * i) | (bin.charCodeAt(2 * i + 1) << 8);
      samples[i] = (v >= 0x8000 ? v - 0x10000 : v) / 0x8000;
    }
    const buf = this.ctx.createBuffer(1, n, OUT_RATE);
    buf.copyToChannel(samples, 0);
    const node = this.ctx.createBufferSource();
    node.buffer = buf;
    node.connect(this.ctx.destination);
    const at = Math.max(this.ctx.currentTime + 0.05, this.playAt);
    node.start(at);
    this.playAt = at + buf.duration;
    this.queue.push(node);
    node.onended = () => {
      this.queue = this.queue.filter((x) => x !== node);
      if (!this.queue.length && this.speaking) {
        this.speaking = false;
        this.emit({ type: "output_audio_buffer.stopped" });
      }
    };
    if (!this.speaking) {
      this.speaking = true;
      this.emit({ type: "output_audio_buffer.started" });
    }
  }

  private stopPlayback(): void {
    const q = this.queue;
    this.queue = [];
    for (const node of q) {
      node.onended = null;
      try { node.stop(); } catch { /* not started */ }
    }
    this.playAt = 0;
    this.speaking = false;
  }

  private sendJson(msg: object): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(msg));
  }

  /** OpenAI-shaped client events -> Gemini messages. */
  send(ev: ClientEvent): void {
    if (ev.type === "response.create") {
      // a bare response.create (after a tool result) is not needed: Gemini answers by itself
      if (ev.response?.instructions) {
        this.sendJson({ clientContent: { turns: [{ role: "user", parts: [{ text: `(${ev.response.instructions})` }] }],
          turnComplete: true } });
      }
      return;
    }
    const id = ev.item.call_id, name = this.names.get(id) || "";
    this.names.delete(id);
    if (this.cancelled.delete(id)) return;  // interrupted by the user: Gemini no longer waits for it
    let response: Record<string, unknown>;
    try { response = JSON.parse(ev.item.output) as Record<string, unknown>; } catch { response = { answer: ev.item.output }; }
    if (!BLOCKING.has(name)) response = { ...response, scheduling: "WHEN_IDLE" };
    this.sendJson({ toolResponse: { functionResponses: [{ id, name, response }] } });
  }

  close(): void {
    this.state = "closed";
    this.stopPlayback();
    try { this.proc?.disconnect(); } catch { /* already */ }
    try { this.source?.disconnect(); } catch { /* already */ }
    try { this.ws?.close(); } catch { /* already */ }
    this.ws = null;
  }
}
