"""connectors/bank (categories, authorization, categorization) and features/banking.py: /bank, alerts."""
MESSAGES = {
    # connectors/bank/common.py
    "🛒 Groceries": "🛒 Courses",
    "🍽 Restaurants, bars, delivery": "🍽 Restos, bars, livraison",
    "🚕 Transport": "🚕 Transport",
    "✈️ Travel": "✈️ Voyages",
    "🏠 Housing": "🏠 Logement",
    "💡 Energy, internet, mobile": "💡 Énergie, internet, mobile",
    "🔁 Subscriptions": "🔁 Abonnements",
    "🛍 Shopping": "🛍 Shopping",
    "🩺 Health": "🩺 Santé",
    "🎟 Leisure": "🎟 Loisirs",
    "🏛 Taxes, administration": "🏛 Impôts, administration",
    "🛡 Insurance": "🛡 Assurances",
    "🏦 Bank fees": "🏦 Frais bancaires",
    "💶 Cash": "💶 Espèces",
    "🔄 Between my accounts, exchange": "🔄 Entre mes comptes, change",
    "👥 Transfers from/to people": "👥 Virements de/à des personnes",
    "💰 Income": "💰 Revenus",
    "↩️ Refunds": "↩️ Remboursements",
    "💈 Hairdresser, care, beauty": "💈 Coiffeur, soins, beauté",
    "🐾 Pets": "🐾 Animaux",
    "🚗 Car (purchase, garage, upkeep)": "🚗 Voiture (achat, garage, entretien)",
    "🏗 Real estate (purchase, sale, works, furnishing)": "🏗 Immobilier (achat, vente, travaux, ameublement)",
    "📌 Other": "📌 Autre",
    # connectors/bank/client.py
    "Unknown, already used or expired authorization link: do /bank connect again.":
        "Lien d'autorisation inconnu, déjà utilisé ou expiré : refais /banque connecter.",
    "Authorization refused or cancelled by the bank ({error}).":
        "Autorisation refusée ou annulée par la banque ({error}).",
    "until {until:%d/%m/%Y}": "jusqu'au {until:%d/%m/%Y}",
    "✅ {bank} connected ({n} account(s), read-only access{end}). I'm importing all the available history: "
    "I'll let you know when it's done.":
        "✅ {bank} connecté ({n} compte(s), accès en lecture seule{end}). J'importe tout l'historique "
        "disponible : je te préviens à la fin.",
    # connectors/bank/categorize.py
    "{n} uncategorized transactions categorized; {searched} \"other\" counterparties searched on the web, "
    "{found} identified; left in \"other\": {left} ({left_total} €)":
        "{n} operations sans categorie classees ; {searched} contreparties « autre » cherchees sur le web, "
        "{found} identifiees ; reste en « autre » : {left} ({left_total} €)",
    "{n} transactions recategorized; ": "{n} operations reclassees ; ",
    "; left in \"other\": {left} ({left_total} €)": " ; reste en « autre » : {left} ({left_total} €)",
    "No transaction found for “{counterparty}”.": "Aucune opération trouvée pour « {counterparty} ».",
    "“{counterparty}” filed under {category} ({n} transaction(s)).":
        "« {counterparty} » classé en {category} ({n} opération(s)).",
    # features/banking.py
    "🏦 {bank} import finished: {accounts} account(s), {new} transactions ":
        "🏦 Import {bank} terminé : {accounts} compte(s), {new} opérations ",
    "since {since:%d/%m/%Y}": "depuis le {since:%d/%m/%Y}",
    "I check your accounts 4 times a day; /bank for details.":
        "Je relève tes comptes 4 fois par jour ; /banque pour le détail.",
    "⚠️ {bank} import interrupted ({error}). I'll try again at the next check (over the "
    "last 90 days only if the 5-minute window has passed).":
        "⚠️ Import {bank} interrompu ({error}). Je réessaie au prochain relevé (sur les 90 derniers jours "
        "seulement si la fenêtre de 5 minutes est passée).",
    "🏦 Access to {bank} has expired or been withdrawn: I no longer check your accounts (the "
    "history is kept). To resume: /bank connect.":
        "🏦 L'accès à {bank} a expiré ou a été retiré : je ne relève plus tes comptes (l'historique est gardé). "
        "Pour reprendre : /banque connecter.",
    "today": "aujourd'hui",
    "on {day} at {time}": "le {day} à {time}",
    "🏦 Your {bank} access expires {when} (180-day rule). To renew it (2 min, approval in the "
    "bank's app): /bank connect. Nothing is lost otherwise: I just stop checking.":
        "🏦 Ton accès {bank} expire {when} (règle des 180 jours). Pour le renouveler (2 min, validation dans "
        "l'app de la banque) : /banque connecter. Rien n'est perdu sinon : je m'arrête juste de relever.",
    "big expense": "grosse dépense",
    "low balance": "solde bas",
    "“{label}” threshold: {amount:.0f} €.": "Seuil « {label} » : {amount:.0f} €.",
    "pending": "en attente",
    "amount and counterparty": "montant et contrepartie",
    "counterparty": "contrepartie",
    "amount": "montant",
    "Refund received": "Remboursement reçu",
    "Payment": "Paiement",
    "Shall I close the follow-up?": "Je clos le suivi ?",
    "Invoice paid: shall I close the follow-up?": "Facture payée : je clos le suivi ?",
    "💸 {verb}: {tx}\nMatches the follow-up “{title}” ({why}). {question}":
        "💸 {verb} : {tx}\nCorrespond au suivi « {title} » ({why}). {question}",
    "✅ Yes, close": "✅ Oui, clore",
    "No": "Non",
    "👯 Possible duplicate: same amount, same counterparty as the transaction of "
    "{day:%d/%m}.":
        "👯 Doublon possible : même montant, même contrepartie que l'opération du {day:%d/%m}.",
    "💳 Big expense (threshold {threshold:.0f} €).": "💳 Grosse dépense (seuil {threshold:.0f} €).",
    "🆕 New direct debit: the first time this creditor debits you.":
        "🆕 Nouveau prélèvement : première fois que cet émetteur te prélève.",
    "📈 Amount going up: usually {usual} €.": "📈 Montant en hausse : {usual} € d'habitude.",
    "🪫 Low balance on {name}: {balance} € (threshold {threshold:.0f} €).":
        "🪫 Solde bas sur {name} : {balance} € (seuil {threshold:.0f} €).",
    "your account": "ton compte",
    "already handled": "déjà traité",
    "no: the follow-up stays open": "non : le suivi reste ouvert",
    "(bank) received: {tx}": "(banque) reçu : {tx}",
    "(bank) paid: {tx}": "(banque) payé : {tx}",
    "follow-up closed": "suivi clos",
    "(as of {at:%d/%m %H:%M})": "(au {at:%d/%m %H:%M})",
    "Account": "Compte",
    "(no account)": "(aucun compte)",
    "The bank is not configured: ENABLEBANKING_APP_ID is missing in {env_file} or the key "
    "{key_file} (see docs/CONNECTORS.md).":
        "La banque n'est pas configurée : il manque ENABLEBANKING_APP_ID dans {env_file} "
        "ou la clé {key_file} (voir docs/CONNECTORS.md).",
    "🏦 {bank} is not connected (or the access has expired). /bank connect to link it.":
        "🏦 {bank} n'est pas connecté (ou l'accès a expiré). /banque connecter pour le relier.",
    "This month (as of {today:%d/%m}): {spent} € of everyday spending":
        "Ce mois-ci (au {today:%d/%m}) : {spent} € de dépenses courantes",
    "{label}: {amount} € ({n})": "{label} : {amount} € ({n})",
    "excluding everyday spending": "hors dépenses courantes",
    "Access valid until {until:%d/%m/%Y}": "Accès valable jusqu'au {until:%d/%m/%Y}",
    "Access active": "Accès actif",
    "; last check: {last:%d/%m %H:%M}": " ; dernier relevé : {last:%d/%m %H:%M}",
    " (checks at {hours}).": " (relevés à {hours}).",
    "💳 Yesterday: {n} transaction(s), {spent} € spent": "💳 Hier : {n} opération(s), {spent} € dépensés",
    ", {got} € received": ", {got} € reçus",
    "1. Open this link on the iPhone (Tailscale connected) and approve in the {bank} app "
    "(read-only access to your personal account, 180 days).\n"
    "2. You come back to a “connected” page: that's it. If it doesn't show up, copy its "
    "full address and paste it here (valid 30 min; be quick: the full history is only "
    "readable for 5 minutes after your approval).":
        "1. Ouvre ce lien sur l'iPhone (Tailscale connecté) et valide dans l'app {bank} "
        "(accès en lecture seule à ton compte perso, 180 jours).\n"
        "2. Tu reviens sur une page « connecté » : c'est fini. Si elle ne s'affiche pas, copie "
        "son adresse complète et colle-la ici (valable 30 min ; fais-le vite : l'historique "
        "complet n'est lisible que 5 minutes après ta validation).",
    "Incomplete address: copy it in full.": "Adresse incomplète : recopie-la en entier.",
}
