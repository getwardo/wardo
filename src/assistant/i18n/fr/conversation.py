"""features/actions.py and features/conversation/ : action confirmations, brain, deep search ("🔎 Dig deeper")."""
MESSAGES = {
    # features/actions.py
    "Close the follow-up {ref}": "Clore le suivi {ref}",
    "Pause the follow-up {ref} ({days} d)": "Mettre en pause le suivi {ref} ({days} j)",
    "New due date for the follow-up {ref}: {date}": "Nouvelle échéance du suivi {ref} : {date}",
    "Mark the task done: {task}": "Marquer la tâche faite : {task}",
    "Forget: “{fact}”": "Oublier : « {fact} »",
    "Large expense threshold: {amount} €": "Seuil de grosse dépense : {amount} €",
    "Low balance threshold: {amount} €": "Seuil de solde bas : {amount} €",
    "Categorize “{text}” as {category}": "Classer « {text} » en {category}",
    "Cancel reminder #{reminder_id}": "Annuler le rappel #{reminder_id}",
    "Location: {text}": "Lieu : {text}",
    "🔐 I read emails or documents to answer: I'd rather you confirm.\n{desc}":
        "🔐 J'ai lu des mails ou documents pour répondre : je préfère que tu confirmes.\n{desc}",
    "🔐 Please confirm:\n{desc}": "🔐 Confirme, s'il te plaît :\n{desc}",
    "✅ Confirm": "✅ Confirmer",
    "✖️ No": "✖️ Non",
    "already handled (or expired)": "déjà traité (ou expiré)",
    "nothing is changed": "rien n'est changé",
    "done ✅": "fait ✅",
    "missing parameters": "parametres manquants",
    "unknown follow-up {id}": "suivi {id} inconnu",
    "(user) {text}": "(utilisateur) {text}",
    "closed": "clos",
    "🔎 Deep search: “{text}” (Sonnet, up to {n} web searches, {cost}). Shall I start?":
        "🔎 Recherche approfondie : « {text} » (Sonnet, jusqu'à {n} recherches web, {cost}). Je lance ?",
    "🔎 Dig deeper": "🔎 Creuser",
    # features/conversation/brain.py
    "⚠️ Action “{action}” failed: {error}": "⚠️ Action « {action} » impossible : {error}",
    # features/conversation/deep.py
    "≈ 20 to {max:.0f} ct": "≈ 20 à {max:.0f} ct",
    "Search already done (or expired): ask the question again.":
        "Recherche déjà faite (ou expirée) : repose la question.",
    "\n\n🔎 Deep search: {searches} web search(es), {fetches} page(s) read, {cost:.0f} ct.":
        "\n\n🔎 Recherche approfondie : {searches} recherche(s) web, {fetches} page(s) lue(s), {cost:.0f} ct.",
    "deep search done": "recherche approfondie faite",
    "deep search failed": "recherche approfondie impossible",
    "⚠️ Deep search failed: {error}": "⚠️ Recherche approfondie impossible : {error}",
    "Digging… (one to three minutes)": "Je creuse… (une à trois minutes)",
    "deep search in progress…": "recherche approfondie en cours…",
}
