"""Onboarding: Telegram pairing, /connect, history of the first start."""
MESSAGES = {
    # channels/telegram/router.py
    "👋 Hi {name}, I'm {assistant}: from now on I only obey you, here.\n\n{help}":
        "👋 Salut {name}, je suis {assistant} : désormais je n'obéis qu'à toi, ici.\n\n{help}",
    "Tap /connect to link your calendar, documents, bank and voice. /help lists everything I can do.":
        "Touche /connecter pour relier ton agenda, tes documents, ta banque et la voix. /aide liste tout ce que je sais "
        "faire.",
    # features/connect.py
    "🔌 Your connections": "🔌 Tes connexions",
    "✅ Email (Gmail): {address}": "✅ Mail (Gmail) : {address}",
    "✅ Google Calendar and Drive": "✅ Google Agenda et Drive",
    "➕ Google Calendar and Drive: tap the button, allow access, done.":
        "➕ Google Agenda et Drive : touche le bouton, autorise l'accès, c'est fait.",
    "➕ Google Calendar and Drive: a Google client of your own to create once (free, about 10 minutes): I guide you.":
        "➕ Google Agenda et Drive : un client Google à toi, à créer une fois (gratuit, environ 10 minutes) : je te "
        "guide.",
    "📅 Set up Google": "📅 Configurer Google",
    "📅 Connect Google": "📅 Connecter Google",
    "✅ Bank (read only): /bank for your accounts": "✅ Banque (lecture seule) : /banque pour tes comptes",
    "➕ Bank (read only): tap the button and approve in your bank's app.":
        "➕ Banque (lecture seule) : touche le bouton et valide dans l'app de ta banque.",
    "💳 Connect my bank": "💳 Connecter ma banque",
    "✅ Live voice: /voice": "✅ Voix en direct : /voix",
    "➕ Live voice: needs a Gemini key, `./wardo setup voice` on the server.":
        "➕ Voix en direct : il faut une clé Gemini, `./wardo setup voice` sur le serveur.",
    "✅ Voice messages": "✅ Vocaux",
    "➕ Voice messages: need an OpenAI key, `./wardo setup voice` on the server.":
        "➕ Vocaux : il faut une clé OpenAI, `./wardo setup voice` sur le serveur.",
    "📱 Siri and the live voice page: reachable from your phone through Tailscale (see the install guide).":
        "📱 Siri et la page de voix en direct : accessibles depuis ton téléphone par Tailscale (voir le guide "
        "d'installation).",
    # features/history.py
    "{n} year(s)": "{n} an(s)",
    "{n} month(s)": "{n} mois",
    "{n} day(s)": "{n} jour(s)",
    "📚 I'm loading your last {span} so that I know your context from today: {emails} emails (and their "
    "attachments), your follow-ups of the last {recent} days, then what I learn about you.\n"
    "Estimated cost ≈ {cost:.2f} $ (Anthropic API), at most {budget:g} $ a day: about {days} day(s). "
    "I'll tell you when it's done. Your calendar and bank come with their connection (/connect).":
        "📚 Je charge tes {span} derniers pour connaître ton contexte dès aujourd'hui : {emails} mails (et leurs pièces "
        "jointes), tes suivis des {recent} derniers jours, puis ce que j'apprends sur toi.\n"
        "Coût estimé ≈ {cost:.2f} $ (API Anthropic), au plus {budget:g} $ par jour : environ {days} jour(s). Je te "
        "préviens quand c'est fini. Ton agenda et ta banque viennent avec leur connexion (/connecter).",
    "⏸ Pause": "⏸ Pause",
    "▶️ Resume": "▶️ Reprendre",
    "✅ Your history is loaded: ask me anything about your last {span} (“what did the plumber say in March?”, “when "
    "does my lease end?”). /memory shows what I learnt about you.":
        "✅ Ton historique est chargé : demande-moi ce que tu veux sur tes {span} derniers (« qu'a dit le plombier en "
        "mars ? », « quand finit mon bail ? »). /memoire montre ce que j'ai appris sur toi.",
    "📚 History: off (HISTORY_DAYS=0)": "📚 Historique : désactivé (HISTORY_DAYS=0)",
    "📚 History: loaded": "📚 Historique : chargé",
    "📚 History: paused": "📚 Historique : en pause",
    "📚 History: loading ({stage})": "📚 Historique : en cours ({stage})",
    "starting": "démarrage",
    "recent follow-ups": "suivis récents",
    "emails and attachments": "mails et pièces jointes",
    "learning about you": "ce que j'apprends sur toi",
    "Paused": "En pause",
    "paused: /history to resume": "en pause : /historique pour reprendre",
    "Resumed": "Reprise",
    "resumed": "repris",
    # channels/telegram/router.py (files)
    "📎 This file is too big for me.": "📎 Ce fichier est trop gros pour moi.",
    "📎 I don't know what to do with this file yet.": "📎 Je ne sais pas encore quoi faire de ce fichier.",
    "⚠️ File not handled: {error}": "⚠️ Fichier non traité : {error}",
    # connectors/google/oauth.py
    "Google is not configured any more: send the client file again.":
        "Google n'est plus configuré : renvoie le fichier du client.",
    "This is not the JSON file of a Google client.": "Ce n'est pas le fichier JSON d'un client Google.",
    "This is a “web application” client, but the return relay is off (OAUTH_RELAY): create a “Desktop app” client "
    "instead.":
        "C'est un client « Application Web », mais le relais de retour est coupé (OAUTH_RELAY) : crée plutôt un client "
        "« Application de bureau ».",
    "Add this authorized redirect URI to the client, save, download the JSON again and send it: {uri}":
        "Ajoute cette URI de redirection autorisée au client, enregistre, retélécharge le JSON et envoie-le : {uri}",
    # features/agenda.py
    "type “Web application”; under “Authorized redirect URIs”, Add URI and paste `{uri}`; Create":
        "type « Application Web » ; sous « URI de redirection autorisés », Ajouter un URI et colle `{uri}` ; Créer",
    "type “Desktop app”; Create": "type « Application de bureau » ; Créer",
    "📅 To read your calendar and Drive, Google needs a client of your own (free, about 10 minutes, once; you are "
    "its only user). On a computer, signed in to your Google account:\n"
    "1. Create a project named Wardo: https://console.cloud.google.com/projectcreate\n"
    "2. Enable the two APIs (Wardo project selected at the top), button Enable on each page:\n"
    "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com\n"
    "https://console.cloud.google.com/apis/library/drive.googleapis.com\n"
    "3. Consent screen: https://console.cloud.google.com/auth/branding → Get started: name Wardo, your email, "
    "audience External, Create. Then Audience → Publish app → Confirm (otherwise the access ends after 7 days).\n"
    "4. Client: https://console.cloud.google.com/auth/clients → Create client, {kind}. Then download its JSON "
    "file (⬇ button).\n"
    "5. Send me that file here (📎 → File). I'll answer with the link to allow access.":
        "📅 Pour lire ton agenda et ton Drive, Google demande un client à toi (gratuit, environ 10 minutes, une fois ; "
        "tu en es le seul utilisateur). Sur un ordinateur, connecté à ton compte Google :\n"
        "1. Crée un projet nommé Wardo : https://console.cloud.google.com/projectcreate\n"
        "2. Active les deux API (projet Wardo choisi en haut), bouton Activer sur chaque page :\n"
        "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com\n"
        "https://console.cloud.google.com/apis/library/drive.googleapis.com\n"
        "3. Écran de consentement : https://console.cloud.google.com/auth/branding → Commencer : nom Wardo, ton e-mail, "
        "audience Externe, Créer. Puis Audience → Publier l'application → Confirmer (sinon l'accès s'arrête au bout "
        "de 7 jours).\n"
        "4. Client : https://console.cloud.google.com/auth/clients → Créer un client, {kind}. Puis télécharge son "
        "fichier JSON (bouton ⬇).\n"
        "5. Envoie-moi ce fichier ici (📎 → Fichier). Je te réponds avec le lien pour autoriser l'accès.",
    "✅ Google client saved (I removed the file from this chat).":
        "✅ Client Google enregistré (j'ai retiré le fichier de cette discussion).",
    "Open this link and allow access (on the “Google hasn't verified this app” screen: Advanced → Go to Wardo; it is "
    "your own client). I'll confirm here.":
        "Ouvre ce lien et autorise l'accès (sur l'écran « Google n'a pas validé cette application » : Paramètres "
        "avancés → Accéder à Wardo ; c'est ton propre client). Je te confirme ici.",
    # features/banking.py
    "Open this link on your phone and approve in your bank's app ({bank}: read-only access, up to 180 days). I'll "
    "confirm here and import your history.":
        "Ouvre ce lien sur ton téléphone et valide dans l'app de ta banque ({bank} : accès en lecture seule, jusqu'à "
        "180 jours). Je te confirme ici et j'importe ton historique.",
    # features/connect.py, features/banking.py (bank set up from Telegram)
    "➕ Bank (read only, Europe): set it up with me, about 10 minutes, once.":
        "➕ Banque (lecture seule, Europe) : on la configure ensemble, environ 10 minutes, une fois.",
    "💳 Set up my bank": "💳 Configurer ma banque",
    "The bank is not set up yet: /connect → “Set up my bank”, I guide you (about 10 minutes, once).":
        "La banque n'est pas encore configurée : /connecter → « Configurer ma banque », je te guide (environ "
        "10 minutes, une fois).",
    # features/bank_setup.py
    "💳 To read your bank (read only, it can never move money), I go through Enable Banking, a licensed European "
    "aggregator, free for your own accounts. Once, about 10 minutes, on a computer:\n"
    "1. Create your account: https://enablebanking.com/sign-in/\n"
    "2. Control Panel → Applications → Register a new application: environment Production, name Wardo, your "
    "email; allowed redirect URL: `{redirect}`; privacy and terms addresses: https://getwardo.com.\n"
    "3. For the key, choose to upload a certificate and give the file I send below (wardo-certificate.pem).\n"
    "4. Send me here the application ID it shows (it looks like 1a2b3c4d-5e6f-…).":
        "💳 Pour lire ta banque (en lecture seule, je ne peux jamais déplacer d'argent), je passe par Enable Banking, "
        "un agrégateur européen agréé, gratuit pour tes propres comptes. Une fois, environ 10 minutes, sur un "
        "ordinateur :\n"
        "1. Crée ton compte : https://enablebanking.com/sign-in/\n"
        "2. Control Panel → Applications → enregistre une nouvelle application : environnement Production, nom Wardo, "
        "ton e-mail ; adresse de retour autorisée (redirect URL) : `{redirect}` ; adresses de confidentialité et de "
        "conditions : https://getwardo.com.\n"
        "3. Pour la clé, choisis d'envoyer un certificat et donne le fichier que je t'envoie juste après "
        "(wardo-certificate.pem).\n"
        "4. Envoie-moi ici l'identifiant de l'application qu'il affiche (il ressemble à 1a2b3c4d-5e6f-…).",
    "Certificate of your Wardo for Enable Banking (public: no secret in it).":
        "Certificat de ton Wardo pour Enable Banking (public : aucun secret dedans).",
    "⚠️ Enable Banking does not recognize this application with my certificate. Check the ID, and that the "
    "certificate uploaded is the file wardo-certificate.pem I sent. Then send the ID again.":
        "⚠️ Enable Banking ne reconnaît pas cette application avec mon certificat. Vérifie l'identifiant, et que le "
        "certificat envoyé est bien le fichier wardo-certificate.pem que je t'ai donné. Puis renvoie l'identifiant.",
    "✅ Application “{name}” recognized.\n"
    "Last step on Enable Banking: open the application → Link accounts, choose your bank and approve in its app (in "
    "this mode, only the linked accounts can be read). Then pick your bank's country below.":
        "✅ Application « {name} » reconnue.\n"
        "Dernière étape sur Enable Banking : ouvre l'application → Link accounts, choisis ta banque et valide dans son "
        "app (dans ce mode, seuls les comptes reliés sont lisibles). Puis choisis le pays de ta banque ci-dessous.",
    "🏦 Country of your bank?": "🏦 Pays de ta banque ?",
    "Type your bank's name (e.g. Revolut, BNP Paribas, ING).": "Écris le nom de ta banque (ex. Revolut, BNP Paribas, ING).",
    "⚠️ I couldn't get the list of banks from Enable Banking ({error}). Type the name again in a moment.":
        "⚠️ Je n'ai pas pu obtenir la liste des banques d'Enable Banking ({error}). Réécris le nom dans un moment.",
    "No bank named “{query}” in {country} at Enable Banking. Try another spelling (or the name of the group).":
        "Aucune banque nommée « {query} » en {country} chez Enable Banking. Essaie une autre orthographe (ou le nom du "
        "groupe).",
    "Which one?": "Laquelle ?",
    "Type the name again": "Réécris le nom",
}
