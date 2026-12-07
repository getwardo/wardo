// Messages exchanged with OpenAI Realtime on the "oai-events" data channel (only those the page uses).
// Fields come from the network: those the code reads defensively are optional.

// --- page -> OpenAI ---

export interface ResponseCreateEvent {
  type: "response.create";
  response?: { instructions: string };
}

export interface FunctionCallOutputEvent {
  type: "conversation.item.create";
  item: { type: "function_call_output"; call_id: string; output: string };
}

export type ClientEvent = ResponseCreateEvent | FunctionCallOutputEvent;

// --- OpenAI -> page ---

export interface TokenDetails {
  text_tokens?: number;
  audio_tokens?: number;
}

/** Usage of a voice model response (response.done). */
export interface ResponseUsage {
  input_token_details?: TokenDetails & { cached_tokens_details?: TokenDetails };
  output_token_details?: TokenDetails;
}

/** Transcription usage (gpt-4o-mini-transcribe): by duration or by tokens. */
export type TranscriptionUsage =
  | { type: "duration"; seconds?: number }
  | { type: "tokens"; input_tokens?: number; output_tokens?: number };

export interface FunctionCallItem {
  type: "function_call";
  status?: string;
  name: string;
  call_id: string;
  arguments?: string;
}

/** Output item of a response: only tool calls matter to the page. */
export type OutputItem = FunctionCallItem | { type: string; status?: string };

export type ServerEvent =
  | { type: "input_audio_buffer.speech_started" }
  | { type: "conversation.item.input_audio_transcription.completed"; transcript?: string; usage?: TranscriptionUsage }
  | { type: "response.output_audio_transcript.done"; transcript?: string }
  | { type: "output_audio_buffer.started" }
  | { type: "output_audio_buffer.stopped" }
  | { type: "output_audio_buffer.cleared" }
  | { type: "response.done"; response?: { usage?: ResponseUsage; output?: OutputItem[] } }
  | { type: "error"; error?: { message?: string } };

export function isCompletedCall(x: OutputItem): x is FunctionCallItem {
  return x.type === "function_call" && x.status === "completed";
}
