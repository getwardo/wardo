"""features/review.py, triage.py, followups.py, todos.py, agenda.py, drive.py, archive.py ; connectors/gcal, gdrive,
google, gmail : review, mail triage, follow-ups, tasks, agenda, Google Drive and Calendar."""
MESSAGES = {
    # features/review.py
    "☀️ Review for {day:%d/%m}: {n} topic(s) to look at out of {total} open follow-up(s).":
        "☀️ Point du {day:%d/%m} : {n} sujet(s) à regarder sur {total} suivi(s) ouvert(s).",
    "🗓 Today and tomorrow:": "🗓 Aujourd'hui et demain :",
    "☑️ Tasks:": "☑️ Tâches :",
    " (before {due:%d/%m})": " (avant le {due:%d/%m})",
    "Nothing to report.": "Rien à signaler.",
    "✍️ Draft": "✍️ Brouillon",
    "📦 Received": "📦 Reçu",
    "✅ Closed": "✅ Clos",
    "💤 3 d": "💤 3 j",
    "Suggestion: {action}\n(reply to this message to tell me what to do)":
        "Suggestion : {action}\n(réponds à ce message pour me dire quoi faire)",
    "January": "janvier",
    "February": "février",
    "March": "mars",
    "April": "avril",
    "May": "mai",
    "June": "juin",
    "July": "juillet",
    "August": "août",
    "September": "septembre",
    "October": "octobre",
    "November": "novembre",
    "December": "décembre",
    "📊 Bank review for {month} {year}": "📊 Bilan bancaire de {month} {year}",
    "Spending: {spent} €": "Dépenses : {spent} €",
    " (previous month: {prev} €)": " (mois précédent : {prev} €)",
    "; income: {income} €": " ; entrées : {income} €",
    "By category:": "Par catégorie :",
    "  {category}: {amount} €{delta}": "  {category} : {amount} €{delta}",
    "{category}, outside everyday spending: {total} € ({n} transaction(s))":
        "{category}, hors dépenses courantes : {total} € ({n} opération(s))",
    "Largest counterparties: ": "Plus grosses contreparties : ",
    "🔁 Ongoing recurring spending (about {total} €/month):":
        "🔁 Dépenses récurrentes en cours ({total} €/mois environ) :",
    "  {name}: {amount} € (last on {day:%d/%m})": "  {name} : {amount} € (dernier le {day:%d/%m})",
    "✅ Follow-ups settled by the bank: ": "✅ Suivis réglés par la banque : ",
    "Reviewing…": "Je fais le point…",
    # features/todos.py
    "No open tasks.": "Aucune tâche ouverte.",
    "✅ Done": "✅ Fait",
    "Task added": "Tâche ajoutée",
    "task added": "tâche ajoutée",
    "Done ✅": "Fait ✅",
    "done": "fait",
    # features/followups.py
    "follow-up not found": "suivi introuvable",
    "no email attached to this follow-up": "aucun email rattaché à ce suivi",
    "⚠️ The email asks for replies to another address than its sender ({sender}): check the recipient.":
        "⚠️ Le mail demande qu'on réponde à une autre adresse que celle de l'expéditeur ({sender}) : vérifie le "
        "destinataire.",
    "⚠️ Address that looks like a noreply: check the recipient.":
        "⚠️ Adresse qui ressemble à un noreply : vérifie le destinataire.",
    "📝 Draft saved in Gmail (Drafts)\nTo: {to}\nSubject: {subject}":
        "📝 Brouillon déposé dans Gmail (Brouillons)\nÀ : {to}\nObjet : {subject}",
    "(reply to this message to edit it)": "(réponds à ce message pour le modifier)",
    "✏️ Edit": "✏️ Modifier",
    "🗑 Delete": "🗑 Supprimer",
    "No open follow-ups.": "Aucun suivi ouvert.",
    "Open follow-ups:": "Suivis ouverts :",
    " — expected on {day:%d/%m}": " — attendu le {day:%d/%m}",
    " (paused until {day:%d/%m})": " (en pause jusqu'au {day:%d/%m})",
    "Writing…": "Rédaction en cours…",
    "draft in progress…": "brouillon en cours…",
    "draft ready": "brouillon préparé",
    "Reply to the draft message with your instructions (e.g. “firmer, ask for a refund”).":
        "Réponds au message du brouillon avec tes consignes (ex. « plus ferme, demande un remboursement »).",
    "Deleted": "Supprimé",
    "Already deleted": "Déjà supprimé",
    "draft deleted": "brouillon supprimé",
    "Paused for 3 days": "En pause 3 jours",
    "paused for 3 days": "en pause 3 jours",
    "Closed": "Clos",
    "closed": "clos",
    "Will not be followed": "Ne sera pas suivi",
    "not followed": "non suivi",
    # features/agenda.py
    " · ref. {reference}": " · réf. {reference}",
    "❌ CANCELLED · ": "❌ ANNULÉ · ",
    " (from a mail)": " (tiré d'un mail)",
    "Nothing in the agenda.": "Rien à l'agenda.",
    "(Google Calendar not connected: /google)": "(Google Agenda non connecté : /google)",
    "… and {n} more": "… et {n} autres",
    "Agenda ({days} days):": "Agenda ({days} jours) :",
    "✖️ No": "✖️ Non",
    "📅 Google Calendar imported: {events} events in {calendars} calendar(s). "
    "You can ask me “what do I have this week?”, “when am I free on Thursday?”, “add…”, “move…”.":
        "📅 Google Agenda importé : {events} événements sur {calendars} agenda(s). "
        "Tu peux me demander « qu'est-ce que j'ai cette semaine ? », « quand suis-je libre jeudi ? », "
        "« ajoute… », « décale… ».",
    "⚠️ Google Calendar: the authorization no longer works ({error}). Run /google again to reconnect.":
        "⚠️ Google Agenda : l'autorisation ne marche plus ({error}). Refais /google pour reconnecter.",
    "📨 Invitation from {organizer}:": "📨 Invitation de {organizer} :",
    "With: {attendees}": "Avec : {attendees}",
    "(answer it in Google Calendar; ask me if it overlaps with anything)":
        "(réponds-y dans Google Agenda ; demande-moi si ça chevauche quelque chose)",
    "Google is not configured: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are missing from {env_file} (see docs/CONNECTORS.md).":
        "Google n'est pas configuré : il manque GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET dans {env_file} "
        "(voir docs/CONNECTORS.md).",
    "1. Open this link and allow access (on the “Google hasn't verified this app” screen: Advanced → Go to…; "
    "it is your own client).\n"
    "2. Your browser lands on a page that does not load (127.0.0.1): that is expected. "
    "Copy the full address of that page and paste it here (valid for 30 min).":
        "1. Ouvre ce lien et autorise l'accès (écran « Google n'a pas validé cette application » : "
        "Paramètres avancés → Accéder à… ; c'est ton propre client).\n"
        "2. Ton navigateur arrive sur une page qui ne s'affiche pas (127.0.0.1) : c'est normal. "
        "Copie l'adresse complète de cette page et colle-la ici (valable 30 min).",
    "Incomplete address: copy it in full.": "Adresse incomplète : recopie-la en entier.",
    "Google Calendar…": "Google Agenda…",
    "Nothing changed": "Rien n'est changé",
    "no": "non",
    # features/drive.py
    "🗂 {count} new files in your Drive, folder “{folder}”:\n{names}\nShall I remember them?":
        "🗂 {count} nouveaux fichiers dans ton Drive, dossier « {folder} » :\n{names}\nJe les mémorise ?",
    "root": "racine",
    "📥 Remember all": "📥 Mémoriser tout",
    "🙈 Ignore": "🙈 Ignorer",
    "🗂 New file in your Drive: “{path}”{size}. Shall I remember it?":
        "🗂 Nouveau fichier dans ton Drive : « {path} »{size}. Je le mémorise ?",
    "📥 Remember": "📥 Mémoriser",
    "⏸ Drive import paused: budget of {budget:g} $ reached, {left} file(s) left. "
    "To continue: wardo drive-import --budget <amount> (see docs/INSTALL.md).":
        "⏸ Import du Drive en pause : budget de {budget:g} $ atteint, {left} fichier(s) restant(s). "
        "Pour continuer : wardo drive-import --budget <montant> (voir docs/INSTALL.md).",
    "🗂 Drive import done: {ok} files remembered, {passages} passages, {err} error(s), {cost:.2f} $. "
    "Files added or changed in these folders are followed; for a new file elsewhere in the Drive, I will ask you.":
        "🗂 Import du Drive terminé : {ok} fichiers mémorisés, {passages} passages, {err} erreur(s), {cost:.2f} $. "
        "Les fichiers ajoutés ou modifiés dans ces dossiers sont suivis ; pour un nouveau fichier ailleurs dans le "
        "Drive, je te demanderai.",
    "remembering it ({k} file(s), within 5 min)": "je mémorise ({k} fichier(s), dans les 5 min)",
    "ignored": "ignoré",
    "already handled": "déjà traité",
    # features/triage.py
    "Follow-up opened: {title}": "Suivi ouvert : {title}",
    " (expected on {day:%d/%m})": " (attendu le {day:%d/%m})",
    "🤔 This mail seems to close the follow-up “{title}”, but it does not come from the usual counterpart: "
    "I only close it if you confirm.":
        "🤔 Ce mail semble clore le suivi « {title} », mais il ne vient pas de l'interlocuteur habituel : "
        "je ne le clos que si tu confirmes.",
    "☑️ Proposed task: {todo}": "☑️ Tâche proposée : {todo}",
    "✍️ Reply draft": "✍️ Brouillon de réponse",
    "➕ Add the task": "➕ Ajouter la tâche",
    "🙈 Do not follow": "🙈 Ne pas suivre",
    "✅ Yes, close the follow-up": "✅ Oui, clore le suivi",
    "⚠️ Change: {event}": "⚠️ Changement : {event}",
    " (before: {at:%d/%m %H:%M})": " (avant : {at:%d/%m %H:%M})",
    "Added to the agenda: {event}": "Ajouté à l'agenda : {event}",
    "Ref. {reference}": "Réf. {reference}",
    "(added by the assistant from a mail)": "(ajouté par l'assistant depuis un mail)",
    "📅 Add: {title}": "📅 Ajouter : {title}",
    "🗑 Remove from the agenda: {title}": "🗑 Retirer de l'agenda : {title}",
    "✏️ Update in the agenda: {title}": "✏️ Reporter dans l'agenda : {title}",
    "⚠️ Email not analyzed ({sender} — {subject}): {error}": "⚠️ Email non analysé ({sender} — {subject}) : {error}",
    "⚠️ Email not analyzed after 3 tries ({sender} — {subject}): {error}":
        "⚠️ Email non analysé après 3 essais ({sender} — {subject}) : {error}",
    # connectors/gcal
    "not connected": "non connecte",
    " (no GOOGLE_CLIENT_ID)": " (GOOGLE_CLIENT_ID absent)",
    "ok ({detail})": "ok ({detail})",
    "(untitled)": "(sans titre)",
    " (local time {at:%H:%M} {tz})": " (heure locale {at:%H:%M} {tz})",
    " [unanswered invitation]": " [invitation sans réponse]",
    " [maybe]": " [peut-être]",
    " [declined]": " [refusé]",
    " · with: {attendees}": " · avec : {attendees}",
    " · calendar “{name}”": " · agenda « {name} »",
    " (all day)": " (journée)",
    "Google Calendar is not connected (command /google)": "Google Agenda n'est pas connecté (commande /google)",
    "event gcal_id={gcal_id} not found": "événement gcal_id={gcal_id} introuvable",
    "a title and a date are needed at least": "il faut au moins un titre et une date",
    "📅 Add to Google Calendar?": "📅 Ajouter à Google Agenda ?",
    "📅 Add": "📅 Ajouter",
    "title: {title}": "titre : {title}",
    "when: {when}": "quand : {when}",
    "end: {end:%d/%m %H:%M}": "fin : {end:%d/%m %H:%M}",
    "place: {place}": "lieu : {place}",
    "(no location)": "(aucun)",
    "note added to the description": "note ajoutée à la description",
    "no change given": "aucune modification indiquée",
    "✏️ Change in Google Calendar?": "✏️ Modifier dans Google Agenda ?",
    "(the guests will be notified by Google)": "(les invités seront prévenus par Google)",
    "✅ Change": "✅ Modifier",
    "🗑 Delete from Google Calendar?": "🗑 Supprimer de Google Agenda ?",
    "(this occurrence only)": "(cette occurrence seulement)",
    "(you are not the organizer: the event only disappears from your calendar)":
        "(tu n'es pas l'organisateur : l'événement disparaît de ton agenda seulement)",
    "added to Google Calendar": "ajouté à Google Agenda",
    "changed in Google Calendar": "modifié dans Google Agenda",
    "deleted from Google Calendar": "supprimé de Google Agenda",
    "{n} calendar(s): ": "{n} agenda(s) : ",
    # connectors/gdrive/__init__.py, connectors/gmail/__init__.py
    "authorized (read only)": "autorise (lecture seule)",
    "not authorized yet (run /google again)": "pas encore autorise (refaire /google)",
    "ok (folders {folders}, ~{n} messages)": "ok (dossiers {folders}, ~{n} messages)",
    # connectors/google/oauth.py
    "Unknown or expired authorization link: run /google again.": "Lien d'autorisation inconnu ou expiré : refais /google.",
    "Authorization refused by Google ({error}).": "Autorisation refusée par Google ({error}).",
    "Authorization failed: {error}": "Échec de l'autorisation : {error}",
    "Some permissions are missing: tick all the boxes (calendars, events and Google Drive), then run /google again.":
        "Il manque des autorisations : coche bien toutes les cases (agendas, événements et Google Drive), "
        "puis refais /google.",
    "✅ Google reconnected (Calendar, and Drive read only). Your calendar is already imported: nothing is done again.":
        "✅ Google reconnecté (Agenda, et Drive en lecture seule). Ton agenda est déjà importé : rien n'est refait.",
    "✅ Google connected (Calendar, and Drive read only). I'm importing your calendars (2 years of history, "
    "13 months ahead): I'll let you know when it's done.":
        "✅ Google connecté (Agenda, et Drive en lecture seule). J'importe tes agendas (2 ans d'historique, "
        "13 mois à venir) : je te préviens à la fin.",
    # connectors/gdrive/client.py
    "Google is not connected: run /google in Telegram.": "Google n'est pas connecté : fais /google dans Telegram.",
    "The Google token does not have the Drive right yet: run /google again in Telegram (and tick Google Drive).":
        "Le jeton Google n'a pas encore le droit Drive : refais /google dans Telegram (et coche Google Drive).",
    "The Google Drive API is not enabled in the Google Cloud project of the OAuth client: "
    "console.cloud.google.com → APIs & Services → Library → Google Drive API → Enable, "
    "then try again a few minutes later.":
        "L'API Google Drive n'est pas activée dans le projet Google Cloud du client OAuth : "
        "console.cloud.google.com → API et services → Bibliothèque → Google Drive API → Activer, "
        "puis réessayer quelques minutes plus tard.",
    "My Drive": "Mon Drive",
    "(root)": "(racine)",
    "Shared drive “{name}”": "Drive partagé « {name} »",
    "Shared with me": "Partagés avec moi",
    "{mb} MB": "{mb} Mo",
    "GOOGLE DRIVE INVENTORY — {n} files, {folders} folders (trash excluded; nothing was downloaded)":
        "INVENTAIRE GOOGLE DRIVE — {n} fichiers, {folders} dossiers (corbeille exclue ; rien n'a été téléchargé)",
    "Unit costs measured on the mails: summary {summary:.2f} ct, transcription {transcription:.2f} ct/call "
    "(10 pages or 1 image), scanned PDFs {scans:.0%} (~{pages:.0f} p.)":
        "Coûts unitaires mesurés sur les mails : résumé {summary:.2f} ct, transcription {transcription:.2f} ct/appel "
        "(10 pages ou 1 image), PDF scannés {scans:.0%} (~{pages:.0f} p.)",
    "== {space}: {n} files, {size}, {idx} indexable, ≈ {cost:.2f} $":
        "== {space} : {n} fichiers, {size}, {idx} indexables, ≈ {cost:.2f} $",
    "== Folders (levels 1 and 2, 40 largest by number of files): files | indexable | images | ≈ cost":
        "== Dossiers (niveaux 1 et 2, 40 plus gros en nombre de fichiers) : fichiers | indexables | images | ≈ coût",
    "Shortcuts in the Drive: {files} to files, {folders} to folders.":
        "Raccourcis dans le Drive : {files} vers des fichiers, {folders} vers des dossiers.",
    "Files I own but stored outside My Drive: {n}.": "Fichiers m'appartenant mais rangés hors de Mon Drive : {n}.",
    "Files that cannot be downloaded (owner restriction): {n}.":
        "Fichiers non téléchargeables (restriction du propriétaire) : {n}.",
    "Files > {mb} MB ({n}): ": "Fichiers > {mb} Mo ({n}) : ",
    ", {kb} KB": ", {kb} Ko",
    "Folder not found in My Drive: {name}": "Dossier introuvable dans Mon Drive : {name}",
    "Scope: {roots}; never: {never}. The service takes care of it at the next pass (≤ 5 min).":
        "Périmètre : {roots} ; jamais : {never}. Le service s'en charge au prochain passage (≤ 5 min).",
}
