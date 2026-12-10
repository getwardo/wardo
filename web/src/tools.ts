// Bridge to the tools declared to the voice model (voice._session_config):
//  - ask_assistant: the question goes to the Claude brain (POST /voice/ask), its answer goes back to the model;
//  - send_to_telegram: the text goes to the user's Telegram (POST /voice/copy);
//  - hang_up: nothing to ask, the caller hangs up once the goodbye sentence has been said.
// Tool names and output keys are a contract with the server: never translate them.
import { t } from "./i18n";
import type { FunctionCallItem } from "./realtime";
import { line, setState } from "./ui";

export const HANGUP_TOOL = "hang_up";
export const ASK_TOOL = "ask_assistant";
export const COPY_TOOL = "send_to_telegram";

/** Result returned to the model (function_call_output), serialized as JSON. */
export type ToolOutput = { ok: true } | { answer: string } | { error: string | undefined };

// sent to the voice model as is (same contract as the tool names)
export const UNKNOWN_TOOL: ToolOutput = { error: "unknown tool" };

/** Message of a thrown error (undefined if it is not an object with a message: the key disappears from the JSON). */
function messageOf(e: unknown): string | undefined {
  return (e as { message?: string } | null)?.message;
}

/** send_to_telegram: shows the text and sends it; an error is returned to the model, not thrown. */
export async function copyToTelegram(c: FunctionCallItem, copy: (text: string) => Promise<string>): Promise<ToolOutput> {
  let text = "";
  try { text = (JSON.parse(c.arguments || "{}") as { text?: string }).text || ""; } catch { /* invalid arguments */ }
  line("tool", "✉︎ " + text);
  try {
    return { answer: await copy(text) };
  } catch (e) {
    return { error: messageOf(e) };
  }
}

/** ask_assistant: shows the question and asks the brain; an error is returned to the model, not thrown. */
export async function askAssistant(c: FunctionCallItem, ask: (question: string) => Promise<string>): Promise<ToolOutput> {
  let q = "";
  try { q = (JSON.parse(c.arguments || "{}") as { question?: string }).question || ""; } catch { /* invalid arguments */ }
  setState(t("Searching…"));
  line("tool", "→ " + q);
  try {
    return { answer: await ask(q) };
  } catch (e) {
    return { error: messageOf(e) };
  }
}
