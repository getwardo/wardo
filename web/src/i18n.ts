// UI text: English in the code, French dictionary chosen at load time from the browser language.
// Keys are the English texts; `{name}` placeholders are filled from `vars`.

/** French translations (key: English text). */
export const FR: Record<string, string> = {
  "Voice": "Voix",
  "Tap to talk": "Touche pour parler",
  "Talk": "Parler",
  "Talk to the assistant": "Parler à l'assistant",
  "Hang up": "Raccrocher",
  "Subtitles": "Sous-titres",
  "Connecting…": "Connexion…",
  "Listening": "Je t'écoute",
  "Listening…": "Je t'écoute…",
  "The assistant is speaking…": "L'assistant parle…",
  "Searching…": "Je cherche…",
  "See you soon.": "À bientôt.",
  "Hung up.": "Raccroché.",
  "Hung up (page left).": "Raccroché (page quittée).",
  "Hung up after a silence.": "Raccroché après un silence.",
  "Maximum call duration reached.": "Durée maximale de l'appel atteinte.",
  "Voice time is up for this call.": "Temps de voix écoulé pour cet appel.",
  "Connection lost.": "Connexion perdue.",
  "OpenAI error": "Erreur OpenAI",
  "OpenAI refused the connection ({status})": "OpenAI refuse la connexion ({status})",
  "Google refused the connection ({status})": "Google refuse la connexion ({status})",
  "Error {status}": "Erreur {status}",
  "Open this page with /voice in Telegram (or its iOS Shortcut): the token is missing.":
    "Ouvre cette page avec /voix dans Telegram (ou son Raccourci iOS) : le jeton manque.",
  "{m}:{ss} · {left} min left": "{m}:{ss} · reste {left} min",
  // instructions for the voice model, sent with response.create
  "Tell the user in one sentence that about one minute of the call is left.":
    "Préviens-le en une phrase qu'il reste environ une minute d'appel.",
  "Greet the user in four words at most, for example “Yes, I'm listening.”":
    "Salue-le en quatre mots au plus, par exemple « Oui, je t'écoute. »",
};

const french = typeof navigator !== "undefined" && (navigator.language || "").toLowerCase().startsWith("fr");

/** Page language ("fr" or "en"). */
export const LANG = french ? "fr" : "en";
/** Locale for dates and times (browser default outside French). */
export const LOCALE: string | undefined = french ? "fr-FR" : undefined;

export function t(english: string, vars?: Record<string, string | number>): string {
  let s = (french && FR[english]) || english;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k]) : m));
  return s;
}
