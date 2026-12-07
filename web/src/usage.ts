// Cumulative call counters (tokens and seconds), sent with every heartbeat: the server derives the cost from them
// (voice.USAGE_KEYS, voice.usage_cost) and only counts the increase.
import type { ResponseUsage, TranscriptionUsage } from "./realtime";

export interface Usage {
  in_text: number;
  in_audio: number;
  cached_text: number;
  cached_audio: number;
  out_text: number;
  out_audio: number;
  tr_in: number;
  tr_out: number;
  tr_seconds: number;
}

export const usage: Usage = { in_text: 0, in_audio: 0, cached_text: 0, cached_audio: 0, out_text: 0, out_audio: 0,
  tr_in: 0, tr_out: 0, tr_seconds: 0 };

export function resetUsage(): void {
  for (const k of Object.keys(usage) as (keyof Usage)[]) usage[k] = 0;
}

export function addUsage(u: ResponseUsage | undefined): void {
  if (!u) return;
  const i = u.input_token_details || {}, c = i.cached_tokens_details || {}, o = u.output_token_details || {};
  usage.in_text += i.text_tokens || 0;
  usage.in_audio += i.audio_tokens || 0;
  usage.cached_text += c.text_tokens || 0;
  usage.cached_audio += c.audio_tokens || 0;
  usage.out_text += o.text_tokens || 0;
  usage.out_audio += o.audio_tokens || 0;
}

export function addTranscribeUsage(u: TranscriptionUsage | undefined): void {
  if (!u) return;
  if (u.type === "duration") usage.tr_seconds += u.seconds || 0;
  else { usage.tr_in += u.input_tokens || 0; usage.tr_out += u.output_tokens || 0; }
}
