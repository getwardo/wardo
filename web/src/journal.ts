// Call subtitles: shown on the page and sent to the server in batches of at most 50 (heartbeats).
import type { JournalRequest, Turn } from "./server";
import { line } from "./ui";
import { usage } from "./usage";

let turns: Turn[] = [];
let sent = 0; // turns already accepted by the server

export function resetJournal(): void { turns = []; sent = 0; }

export function addTurn(role: Turn["role"], text: string | undefined): void {
  text = (text || "").trim();
  if (!text) return;
  turns.push({ role, text });
  line(role, text);
}

/** What a heartbeat sends: the turns not yet accepted and the cumulative counters. */
export function payload(sid: number): JournalRequest {
  return { session_id: sid, turns_from: sent, turns: turns.slice(sent, sent + 50), usage };
}

/** The server accepted `p`: the turns sent will not be sent again. */
export function acknowledge(p: JournalRequest): void { sent = p.turns_from + p.turns.length; }
