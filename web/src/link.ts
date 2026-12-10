// Direct WebRTC connection to OpenAI Realtime: audio never goes through the server, which only provides the
// ephemeral key. The "oai-events" data channel carries the JSON events (realtime.ts).
import { t } from "./i18n";
import type { ClientEvent, ServerEvent } from "./realtime";

const CALLS_URL = "https://api.openai.com/v1/realtime/calls";

export interface LinkHandlers {
  onTrack(stream: MediaStream | null): void;
  onConnectionStateChange(): void;
  onEvent(ev: ServerEvent): void;
  onOpen(): void;
}

/** What call.ts needs from a connection to the voice model (OpenAI WebRTC here, Gemini WebSocket: gemini.ts). */
export interface VoiceLink {
  readonly connectionState: string;  // "failed" or "closed": the call is over
  connect(secret: string): Promise<void>;
  send(ev: ClientEvent): void;
  close(): void;
}

export class RealtimeLink implements VoiceLink {
  private readonly pc: RTCPeerConnection;
  private readonly dc: RTCDataChannel;

  /** Sets up the connection with the mic track; `connect` negotiates it. */
  constructor(mic: MediaStream, h: LinkHandlers) {
    this.pc = new RTCPeerConnection();
    this.pc.ontrack = (e) => { h.onTrack(e.streams[0] ?? null); };
    this.pc.onconnectionstatechange = () => { h.onConnectionStateChange(); };
    try {
      // at least one track: getUserMedia({audio}) always returns one; otherwise addTrack throws
      this.pc.addTrack(mic.getTracks()[0]!, mic);
      this.dc = this.pc.createDataChannel("oai-events");
    } catch (e) {
      this.pc.close();  // the caller never gets the object: it could not close it
      throw e;
    }
    this.dc.onmessage = (e: MessageEvent<string>) => {
      try { h.onEvent(JSON.parse(e.data) as ServerEvent); } catch { /* unreadable event */ }
    };
    this.dc.onopen = () => { h.onOpen(); };
  }

  get connectionState(): RTCPeerConnectionState { return this.pc.connectionState; }

  /** SDP offer sent to OpenAI with the ephemeral key; throws if OpenAI refuses. */
  async connect(clientSecret: string): Promise<void> {
    const offer = await this.pc.createOffer();
    await this.pc.setLocalDescription(offer);
    const r = await fetch(CALLS_URL, {
      method: "POST", body: offer.sdp ?? null,
      headers: { "Authorization": "Bearer " + clientSecret, "Content-Type": "application/sdp" },
    });
    if (!r.ok) throw new Error(t("OpenAI refused the connection ({status})", { status: r.status }));
    await this.pc.setRemoteDescription({ type: "answer", sdp: await r.text() });
  }

  /** Sends an event if the channel is open (otherwise it is dropped). */
  send(ev: ClientEvent): void {
    if (this.dc.readyState === "open") this.dc.send(JSON.stringify(ev));
  }

  close(): void {
    try { this.dc.close(); } catch { /* already closed */ }
    try { this.pc.close(); } catch { /* same */ }
  }
}
