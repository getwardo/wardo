"""features/facts.py : learned facts, /memory."""
MESSAGES = {
    "identity": "identité",
    "housing": "logement",
    "family and friends": "proches",
    "work": "travail",
    "vehicle": "véhicule",
    "contracts and subscriptions": "contrats et abonnements",
    "service providers": "prestataires",
    "administrative": "administratif",
    "health": "santé",
    "misc": "divers",
    "{mails} emails and {docs} documents to read ({mchars:.2f} M characters), {batches} batches of {size}: "
    "≈ {tok_in:.0f} k input tokens, {tok_out:.0f} k output, estimated cost ≈ {cost:.2f} $ ({model}).":
        "{mails} mails et {docs} documents à lire ({mchars:.2f} M caractères), {batches} lots de {size} : "
        "≈ {tok_in:.0f} k tokens d'entrée, {tok_out:.0f} k de sortie, coût estimé ≈ {cost:.2f} $ ({model}).",
    "Initial pass requested (cap {budget:g} $): the service starts it within 10 minutes and resumes it "
    "on its own after a failure; Telegram message at the end. ":
        "Passe initiale demandée (plafond {budget:g} $) : le service la lance dans les "
        "10 minutes et la reprend seul après une panne ; message Telegram à la fin. ",
    "⏸ Learned facts: cap of {budget:g} $ reached ({spent:.2f} $). Still to read: "
    "{left}\nTo continue: wardo facts-import --budget <amount>.":
        "⏸ Faits appris : plafond de {budget:g} $ atteint ({spent:.2f} $). Il reste "
        "à lire : {left}\nPour continuer : wardo facts-import --budget <montant>.",
    "🧠 Profile done: {added} facts learned from your emails and documents ({read} read, {refined} refined, "
    "{ended} ended, {cost} $).\n{cats}\nThey are hints until you validate them: /memory to see them, delete "
    "some, validate a category.":
        "🧠 Fiche faite : {added} faits appris de tes mails et documents ({read} lus, "
        "{refined} précisés, {ended} terminés, {cost} $).\n{cats}\n"
        "Ce sont des indices tant que tu ne les as pas validés : /memoire pour les voir, en supprimer, "
        "valider une catégorie.",
    "🧠 Learned from your emails:": "🧠 Appris de tes mails :",
    "{i}. 🔚 no longer true since {until:%d/%m/%Y}: {text}": "{i}. 🔚 n'est plus vrai depuis le {until:%d/%m/%Y} : {text}",
    "{i}. ❓ An email says: {text} — you had told me: {old}. Shall I replace it?":
        "{i}. ❓ Un mail dit : {text} — tu m'avais dit : {old}. Je remplace ?",
    "… and {n} other(s): /memory": "… et {n} autre(s) : /memoire",
    "↩️ undoes a change (otherwise it is automatic).": "↩️ annule un changement (c'est automatique sinon).",
    "already done": "déjà fait",
    "forgotten": "oublié",
    "previous version restored": "ancienne version remise",
    "still true": "toujours vrai",
    "already handled": "déjà traité",
    "I keep what you had told me": "je garde ce que tu m'avais dit",
    "replaced": "remplacé",
    "I don't know anything about you yet: tell me what I should remember.":
        "Je ne sais encore rien de toi : dis-moi ce que je dois retenir.",
    "🧠 What I know about you: {n} facts — {said} said by you, {ok} validated, {mails} drawn from your "
    "emails (hints, to validate).\nPick a category:":
        "🧠 Ce que je sais de toi : {n} faits — {said} dits par toi, {ok} validés, "
        "{mails} tirés de tes mails (indices, à valider).\nChoisis une catégorie :",
    "Unknown category.": "Catégorie inconnue.",
    ", page {page}": ", page {page}",
    " — 🗣 said by you, ✅ validated, 📧 drawn from an email": " — 🗣 dit par toi, ✅ validé, 📧 tiré d'un mail",
    " — until {until:%d/%m/%Y}": " — jusqu'au {until:%d/%m/%Y}",
    "✅ Validate all": "✅ Tout valider",
    "➡️ More": "➡️ Suite",
    "🗑 forgets a fact; “Validate all”: these facts become trusted (drafts, bank).":
        "🗑 oublie un fait ; « Tout valider » : ces faits deviennent sûrs (brouillons, banque).",
    "forgotten: {text}": "oublié : {text}",
    "already forgotten": "déjà oublié",
    "unknown category": "catégorie inconnue",
    "{n} fact(s) validated": "{n} fait(s) validé(s)",
    "🗄 Memory: {mails} emails (since {since:%d/%m/%Y}), {docs} documents, {passages} passages "
    "indexed (including {drive} Drive documents).":
        "🗄 Mémoire : {mails} mails (depuis le {since:%d/%m/%Y}), {docs} documents, "
        "{passages} passages indexés (dont {drive} documents du Drive).",
    "🗄 Memory empty.": "🗄 Mémoire vide.",
}
