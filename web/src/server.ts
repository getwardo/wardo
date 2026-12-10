// Contract with the server (src/assistant/web/app.py, src/assistant/channels/voice.py): POST JSON, Authorization: Bearer <token>.
import { t } from "./i18n";
import type { Usage } from "./usage";

/** A transcribed speech turn (subtitle), sent to the server by heartbeats. */
export interface Turn {
  role: "user" | "assistant";
  text: string;
}

/** Response of POST /voice/session (voice.start). */
export interface SessionResponse {
  session_id: number;
  client_secret: string; // OpenAI Realtime ephemeral key, or Gemini Live single-use token; valid for 60 s
  provider?: "openai" | "gemini";
  ws_url?: string;       // Gemini Live WebSocket address
  model: string;
  max_seconds: number;
  idle_seconds?: number;
}

/** Body of POST /voice/log and /voice/end (voice.heartbeat). */
export interface JournalRequest {
  session_id: number;
  turns_from: number;
  turns: Turn[];
  usage: Usage;
}

/** Response of /voice/log and /voice/end. */
export interface JournalResponse {
  ended: boolean;
  left: number;
}

/** Body of POST /voice/ask (voice.ask, the Claude brain). */
export interface ToolRequest {
  session_id: number;
  question: string;
}

/** Body of POST /voice/copy (voice.copy: to the user's Telegram). */
export interface CopyRequest {
  session_id: number;
  text: string;
}

export interface ToolResponse {
  answer: string;
}

/** Error body (4xx/5xx codes). */
export interface ErrorResponse {
  error?: string;
}

/** Body and response of POST /voice/open (features/voice_access.open_page). */
export interface OpenRequest {
  code?: string;
  init_data?: string;
}

export interface OpenResponse {
  token: string; // pass of the page, used as its Bearer token
}

interface Endpoints {
  "/voice/open": { req: OpenRequest; res: OpenResponse };
  "/voice/session": { req: Record<string, never>; res: SessionResponse };
  "/voice/ask": { req: ToolRequest; res: ToolResponse };
  "/voice/copy": { req: CopyRequest; res: ToolResponse };
  "/voice/log": { req: JournalRequest; res: JournalResponse };
  "/voice/end": { req: JournalRequest; res: JournalResponse };
}

export type Endpoint = keyof Endpoints;

/**
 * POST to the server. Throws an Error whose message is the server's (`error`) or "Error <code>".
 * The body is serialized at call time (before the first await): a heartbeat sends the state of that instant.
 */
export async function api<P extends Endpoint>(
  token: string,
  path: P,
  body?: Endpoints[P]["req"],
  keepalive?: boolean,
): Promise<Endpoints[P]["res"]> {
  const r = await fetch(path, {
    method: "POST", keepalive: !!keepalive,
    headers: { "Authorization": "Bearer " + token, "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  let d: unknown = {};
  try { d = await r.json(); } catch { /* empty body */ }
  if (!r.ok) throw new Error((d as ErrorResponse).error || t("Error {status}", { status: r.status }));
  return d as Endpoints[P]["res"];
}
