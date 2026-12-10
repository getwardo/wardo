"""Core: channels (Telegram, relay, voice), web server, CLI, LLM costs."""
MESSAGES = {
    # channels/telegram/router.py
    "Commands:\n"
    "/connect — your connections: calendar, documents, bank, voice\n"
    "/history — loading of your past emails (pause, resume)\n"
    "/followups — open follow-ups\n"
    "/tasks — open tasks\n"
    "/agenda — the next 30 days (Google Calendar + flights, trains, hotels, appointments taken from emails)\n"
    "/google — connect Google (Calendar, Drive read-only)\n"
    "/bank — accounts and this month's spending (/bank connect: link or renew the access, read-only)\n"
    "/location — where I think you are (time zone followed from your trips)\n"
    "/reminders — scheduled reminders (“remind me Thursday at 2 pm to call the notary” to add one)\n"
    "/review — take stock again now\n"
    "/cost — this month's cost\n"
    "/budget — today's spending cap for background work (/budget 10 to change it)\n"
    "The buttons under each message let you act (draft, pause, close…).\n"
    "You can also write to me freely, or reply to one of my messages: “got it”, “chase them politely”,\n"
    "“remember that I prefer formal address”…\n"
    "/memory — what I know about you (by category: delete, confirm)\n"
    "🌐 I also search the web (opening hours, practical info); “🔎 Dig deeper” under an answer for a deeper "
    "search.\n"
    "✈️📦 I watch your flights (delay, gate) and your parcels (delivery) taken from emails; ask me “where is my "
    "parcel?”.\n"
    "/name — my name (/name Friday to change it)\n"
    "🎙 /voice — talk with me live (voice call opened from Telegram). You can also send me a voice message, or "
    "talk to me from your phone: “Hey Siri, {name}”.":
        "Commandes :\n"
        "/connecter — tes connexions : agenda, documents, banque, voix\n"
        "/historique — chargement de tes anciens mails (pause, reprise)\n"
        "/suivis — suivis ouverts\n"
        "/taches — tâches ouvertes\n"
        "/agenda — les 30 prochains jours (Google Agenda + vols, trains, hôtels, RDV tirés des mails)\n"
        "/google — connecter Google (Agenda, Drive en lecture)\n"
        "/banque — comptes et dépenses du mois (/banque connecter : relier ou renouveler l'accès, lecture "
        "seule)\n"
        "/lieu — où je te crois (fuseau suivi d'après tes voyages)\n"
        "/rappels — rappels prévus (« rappelle-moi jeudi à 14 h d'appeler le notaire » pour en ajouter)\n"
        "/bilan — refaire le point maintenant\n"
        "/cout — coût du mois\n"
        "/budget — plafond de dépense du jour pour le travail de fond (/budget 10 pour le changer)\n"
        "Les boutons sous chaque message permettent d'agir (brouillon, pause, clore…).\n"
        "Tu peux aussi m'écrire librement, ou répondre à un de mes messages : « c'est reçu », « relance-les "
        "poliment »,\n"
        "« rappelle-toi que je préfère le vouvoiement »…\n"
        "/memoire — ce que je sais de toi (par catégorie : supprimer, valider)\n"
        "🌐 Je cherche aussi sur le web (horaires, infos pratiques) ; « 🔎 Creuser » sous une réponse pour une "
        "recherche plus poussée.\n"
        "✈️📦 Je surveille tes vols (retard, porte) et tes colis (livraison) tirés des mails ; demande-moi « où "
        "en est mon colis ? ».\n"
        "/nom — mon nom (/nom Vendredi pour le changer)\n"
        "🎙 /voix — me parler en direct (appel vocal ouvert depuis Telegram). Tu peux aussi m'envoyer un vocal, ou "
        "me parler depuis ton téléphone : « Dis Siri, {name} ».",
    "Already done": "Déjà fait",
    "Error": "Erreur",
    "⚠️ Action failed: {error}": "⚠️ Action impossible : {error}",
    "🎙 I can't listen to voice messages yet: OPENAI_API_KEY is missing from {env_file}. "
    "Write to me in the meantime.":
        "🎙 Je ne sais pas encore écouter les vocaux : il manque OPENAI_API_KEY dans {env_file}. "
        "Écris-moi en attendant.",
    "🎙 Voice message too long for me (10 min at most).": "🎙 Vocal trop long pour moi (10 min au plus).",
    "🎙 I heard nothing in this voice message.": "🎙 Je n'ai rien entendu dans ce vocal.",
    "🎙 I understood: “{text}”": "🎙 j'ai compris : « {text} »",
    "📷 I don't know what to do with a photo yet.": "📷 Je ne sais pas encore quoi faire d'une photo.",
    "⚠️ Voice message not handled: {error}": "⚠️ Vocal non traité : {error}",
    "⚠️ Photo not handled: {error}": "⚠️ Photo non traitée : {error}",
    "⚠️ Error: {error}": "⚠️ Erreur : {error}",
    # channels/relay.py
    "🗣 {channel}: “{text}”": "🗣 {channel} : « {text} »",
    " (“{text}”)": " (« {text} »)",
    "⚠️ {channel} question not handled{q}: {error}": "⚠️ Question {channel} non traitée{q} : {error}",
    "I can't think right now, try again in a few minutes.":
        "Je n'arrive pas à réfléchir pour l'instant, réessaie dans quelques minutes.",
    # channels/voice.py
    "{name} is not configured (token or key of the voice model missing).":
        "{name} n'est pas configuré (jeton ou clé du modèle vocal manquants).",
    "Google refuses the call ({status}): {message}": "Google refuse l'appel ({status}) : {message}",
    "Google unreachable: try again in a moment.": "Google injoignable : réessaie dans un instant.",
    "Many calls this hour: try again a bit later.": "Beaucoup d'appels cette heure-ci : réessaie un peu plus tard.",
    "{name}'s cap of {minutes} min reached today. Siri and Telegram still work.":
        "Plafond de {minutes} min de {name} atteint aujourd'hui. Siri et Telegram marchent toujours.",
    "OpenAI refuses the call ({status}): {message}": "OpenAI refuse l'appel ({status}) : {message}",
    "OpenAI unreachable: try again in a moment.": "OpenAI injoignable : réessaie dans un instant.",
    "Unknown call.": "Appel inconnu.",
    "Nothing to send.": "Rien à envoyer.",
    "Sent to Telegram.": "Envoyé dans Telegram.",
    "The voice call is not set up (VOICE_URL, ASSISTANT_VOICE_TOKEN or the key of the voice model missing).":
        "L'appel vocal n'est pas configuré (il manque VOICE_URL, ASSISTANT_VOICE_TOKEN ou la clé du modèle vocal).",
    "🎙 Talk to {name}: tap the button (Tailscale connected). The link in the second button works "
    "once, for 5 minutes.":
        "🎙 Parler à {name} : touche le bouton (Tailscale connecté). Le lien du second bouton sert une fois, "
        "pendant 5 minutes.",
    "🎙 Talk": "🎙 Parler",
    # command menu of the bot (Command.describe)
    "What I can do, and the commands": "Ce que je sais faire, et les commandes",
    "This month's cost": "Coût du mois",
    "Daily spending cap": "Plafond de dépense du jour",
    "Take stock again now": "Refaire le point maintenant",
    "Scheduled reminders": "Rappels prévus",
    "Accounts and this month's spending": "Comptes et dépenses du mois",
    "Open tasks": "Tâches ouvertes",
    "Your connections": "Tes connexions",
    "What I know about you": "Ce que je sais de toi",
    "The next 30 days": "Les 30 prochains jours",
    "Connect Google (Calendar, Drive)": "Connecter Google (Agenda, Drive)",
    "Loading of your old emails": "Chargement de tes anciens mails",
    "Where I think you are": "Où je te crois",
    "Talk with me live": "Me parler en direct",
    "Open follow-ups": "Suivis ouverts",
    "My name": "Mon nom",
    "Female voice": "Voix féminine",
    "Male voice": "Voix masculine",
    "Female voice from the next call": "Voix féminine dès le prochain appel",
    "Male voice from the next call": "Voix masculine dès le prochain appel",
    "I'm called {name}. To change it: /name Friday (letters, 24 at most). Your bot's name in the "
    "Telegram list is changed in @BotFather.":
        "Je m'appelle {name}. Pour changer : /nom Vendredi (lettres, 24 au plus). Le nom de ton bot dans la liste "
        "Telegram se change dans @BotFather.",
    "This name does not suit: letters, spaces or hyphens, 24 at most.":
        "Ce nom ne convient pas : lettres, espaces ou traits d'union, 24 au plus.",
    "From now on I'm {name}: say “thanks {name}” to hang up a call. Your bot's name in the Telegram "
    "list is changed in @BotFather.":
        "Désormais je m'appelle {name} : dis « merci {name} » pour raccrocher un appel. Le nom de ton bot dans la "
        "liste Telegram se change dans @BotFather.",
    "Open in the browser": "Ouvrir dans le navigateur",
    "Link expired or already used: type /voice again.": "Lien expiré ou déjà utilisé : refais /voix.",
    "I didn't get an answer for now: ask me the question again a bit later.":
        "Je n'ai pas obtenu de réponse pour l'instant : repose-moi la question un peu plus tard.",
    "I didn't understand the question.": "Je n'ai pas compris la question.",
    "Call over or too many questions: hang up and call again.":
        "Appel terminé ou trop de questions : raccroche et rappelle.",
    "🎙 {name}: {mins} min {secs:02d} s, ≈ {cents:.0f} ct (today: {today} min out of {cap})":
        "🎙 {name} : {mins} min {secs:02d} s, ≈ {cents:.0f} ct (aujourd'hui : {today} min sur {cap})",
    # web/app.py
    "not found": "introuvable",
    "Access denied.": "Accès refusé.",
    "Too many refused attempts: try again in an hour.": "Trop d'essais refusés : réessaie dans une heure.",
    "Invalid request.": "Requête invalide.",
    "Server error (details in the logs).": "Erreur du serveur (détails dans les logs).",
    "Too many attempts": "Trop d'essais",
    "Try again in an hour.": "Réessaie dans une heure.",
    "Access denied": "Accès refusé",
    "Open this link from your iPhone connected to Tailscale, or paste this page's address back into Telegram.":
        "Ouvre ce lien depuis ton iPhone connecté à Tailscale, ou recolle l'adresse de cette page dans Telegram.",
    "Failed: {error}": "Échec : {error}",
    "⚠️ Bank: {message}": "⚠️ Banque : {message}",
    "Bank connected": "Banque connectée",
    "Bank not connected": "Banque non connectée",
    " You can close this page.": " Tu peux fermer cette page.",
    "I'm busy, ask again in a moment.": "Je suis occupé, redemande dans un instant.",
    "Server error.": "Erreur du serveur.",
    "I'm busy, try again in a moment.": "Je suis occupé, réessaie dans un instant.",
    "Empty or too long question.": "Question vide ou trop longue.",
    "I didn't receive a question.": "Je n'ai pas reçu de question.",
    "You asked me a lot of questions this hour: try again a bit later.":
        "Tu m'as posé beaucoup de questions cette heure-ci : réessaie un peu plus tard.",
    # cli/commands.py
    "👋 I'm your assistant. Connection checked; I'll soon start reading your emails. /help for the commands.":
        "👋 Je suis ton assistant. Connexion vérifiée ; je commence bientôt à lire tes mails. /aide pour les "
        "commandes.",
    # cli/service.py
    "⚠️ assistant: {text}": "⚠️ assistant : {text}",
    "{job} ({n} failures in a row): {error}": "{job} ({n} échecs de suite) : {error}",
    "🗄 History archive done: {archived} emails memorized, {indexed} indexed, {chunks} passages, "
    "{errors} error(s), {cost} $.":
        "🗄 Archive de l'historique terminée : {archived} mails mémorisés, {indexed} indexés, {chunks} passages, "
        "{errors} erreur(s), {cost} $.",
    # memory/rag.py
    "sensitive file (backup codes, recovery keys, recovery codes, two-factor authentication 2FA, "
    "passwords or keys): content deliberately not memorized, to be looked up directly in the Drive":
        "fichier sensible (codes de secours, clés de récupération, codes de récupération, double "
        "authentification 2FA, mots de passe ou clés) : contenu volontairement non mémorisé, à consulter "
        "directement dans le Drive",
    "content not memorized ({why}: format not read)": "contenu non mémorisé ({why} : format non lu)",
    "root": "racine",
    ", {size:.1f} MB": ", {size:.1f} Mo",
    ", {size} KB": ", {size} Ko",
    "File present in {owner}'s Google Drive: “{name}” ({words}; {label}{size}). "
    "Location: My Drive / {where}. ":
        "Fichier présent dans le Google Drive de {owner} : « {name} » ({words} ; {label}{size}). "
        "Emplacement : Mon Drive / {where}. ",
    "Modified on {date}. ": "Modifié le {date}. ",
    "{why}. Link: {link}": "{why}. Lien : {link}",
    # llm/costs.py
    "web searches: {n:.0f} ≈ {cost:.2f} $": "recherches web : {n:.0f} ≈ {cost:.2f} $",
    "{api}: {n:.0f} requests ≈ {cost:.2f} $": "{api} : {n:.0f} requêtes ≈ {cost:.2f} $",
    "transcription {model}: {calls} times, {mins:.1f} min ≈ {cost:.2f} $":
        "transcription {model} : {calls} fois, {mins:.1f} min ≈ {cost:.2f} $",
    "voice {model} ({kind}): {i:,.0f} / {o:,.0f} tokens (cache: {cr:,.0f}) ≈ {cost:.2f} $":
        "voix {model} ({kind}) : {i:,.0f} / {o:,.0f} tokens (cache : {cr:,.0f}) ≈ {cost:.2f} $",
    " (cache: {cr:,.0f} read, {cw:,.0f} written)": " (cache : {cr:,.0f} relus, {cw:,.0f} écrits)",
    "{model}: {calls} calls, {i:,.0f} / {o:,.0f} tokens{cache} ≈ {cost:.2f} $":
        "{model} : {calls} appels, {i:,.0f} / {o:,.0f} tokens{cache} ≈ {cost:.2f} $",
    "today's spending cap reached ({cost:.2f} $ out of {limit:.2f} $): background work "
    "(sorting, indexing, bank…) resumes tomorrow. The conversation still works. Raise the cap: /budget 10":
        "plafond de dépense du jour atteint ({cost:.2f} $ sur {limit:.2f} $) : le travail de fond (tri, "
        "indexation, banque…) reprend demain. La conversation marche toujours. Relever le plafond : /budget 10",
}
