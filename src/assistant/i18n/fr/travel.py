"""clock.py, features/where.py (/location), features/reminders.py (/reminders), features/travel.py (flights, parcels),
connectors/flights, connectors/parcels, connectors/weather."""
MESSAGES = {
    # clock.py
    "Mon": "lun.",
    "Tue": "mar.",
    "Wed": "mer.",
    "Thu": "jeu.",
    "Fri": "ven.",
    "Sat": "sam.",
    "Sun": "dim.",
    "same time as {city}": "même heure qu'à {city}",
    "{sign}{hours:g} h compared with {city}": "{sign}{hours:g} h par rapport à {city}",
    # features/where.py
    "✅ Yes": "✅ Oui",
    "✖️ No": "✖️ Non",
    "📍 You put “{summary}” ({location}) on {day} at {hour}, {city} time ({gap}).\n"
    "Will you be there? I would then switch your reminders and your review to local time.":
        "📍 Tu as mis « {summary} » ({location}) le {day} à {hour}, heure de {city} ({gap}).\n"
        "Tu seras là-bas ? Je passerai alors tes rappels et ton bilan à l'heure locale.",
    "in {city}": "à {city}",
    "in {country}": "en {country}",
    "💳 Foreign currency payments on {day} ({names}): are you {place}? I would switch to local time ({tz}, {gap}).":
        "💳 Paiements en devise le {day} ({names}) : tu es {place} ? Je passerais à l'heure locale ({tz}, {gap}).",
    "📍 I still think you are in {place}, with no news since {day}. Is that still the case?":
        "📍 Je te crois toujours à {place}, sans nouvelle depuis le {day}. C'est toujours le cas ?",
    "🏠 Back in {city}": "🏠 Rentré à {city}",
    "📍 Still there": "📍 Toujours là",
    "🏠 Back in {city}: switching back to {country} time.":
        "🏠 Retour à {city} : je repasse à l'heure de {country}.",
    "🛬 You are in {place}: switching to local time (review at {hour:02d}:00, night silence, reminders). "
    "If that's wrong, tell me.":
        "🛬 Tu es à {place} : je passe à l'heure locale (bilan à {hour:02d}:00, silence de nuit, rappels). "
        "Si c'est faux, dis-le-moi.",
    "already handled": "déjà traité",
    "noted: {city}": "noté : {city}",
    "ok, I'll ignore it": "ok, je n'en tiens pas compte",
    "welcome to {city}": "bienvenue à {city}",
    "noted, I won't ask again for 10 days": "noté, je ne redemande pas avant 10 jours",
    "unknown time zone for the place": "fuseau du lieu inconnu",
    "the end is before the start": "la fin est avant le début",
    " from {day}": " du {day}",
    " to {day}": " au {day}",
    "📍 Noted: {city} ({tz}, {gap}){span}.": "📍 Noté : {city} ({tz}, {gap}){span}.",
    "flight/train": "vol/train",
    "hotel": "hôtel",
    "you": "toi",
    "back home": "retour",
    "calendar": "agenda",
    "payments": "paiements",
    "home": "domicile",
    " until {day}": " jusqu'au {day}",
    "📍 Right now: {place} (source: {source}).": "📍 En ce moment : {place} (source : {source}).",
    "Last 60 days and upcoming:": "Depuis 60 jours et à venir :",
    "No known trip.": "Aucun voyage connu.",
    "I work it out from the flights and hotels in your emails; tell me “I'm in … until …” if I'm wrong.":
        "Je le déduis des vols et hôtels de tes mails ; dis-moi « je suis à … jusqu'à … » si je me trompe.",
    # features/reminders.py
    " — local time, i.e. {hour} in {place}": " — heure locale, soit {hour} à {place}",
    "your time": "ton heure",
    "today": "aujourd'hui",
    "tomorrow": "demain",
    "on {day}": "le {day}",
    "🧳 Departure {when}: {event}": "🧳 Départ {when} : {event}",
    "✈️ Departure in 3 h: {event}": "✈️ Départ dans 3 h : {event}",
    "Time to leave for the airport.": "Pense à partir pour l'aéroport.",
    "🛂 Online check-in should be open (usually {hours} h before): {event}":
        "🛂 L'enregistrement en ligne doit être ouvert (en général {hours} h avant) : {event}",
    "Reference: {reference}": "Référence : {reference}",
    "Name: {name}\n(airline website or app)": "Nom : {name}\n(site ou app de la compagnie)",
    "📅 In {hours} h: {event}": "📅 Dans {hours} h : {event}",
    "Live: {status}": "En direct : {status}",
    "⏰ Reminder: {text}": "⏰ Rappel : {text}",
    "(due {when})": "(prévu {when})",
    "🔔 Other reminders:": "🔔 Autres rappels :",
    "unreadable reminder time: {when!r}": "heure du rappel illisible : {when!r}",
    "{when} has already passed": "{when} est déjà passé",
    "⏰ Reminder #{id} set: {when} — {text}": "⏰ Rappel n°{id} programmé : {when} — {text}",
    "🗑 Reminder cancelled: {text}": "🗑 Rappel annulé : {text}",
    "No pending reminder #{id}.": "Aucun rappel n°{id} en attente.",
    "Unknown reminder": "Rappel inconnu",
    "I'll remind you at {hour}": "je te le redis à {hour}",
    "🗑 Cancel": "🗑 Annuler",
    "eve of departure": "veille du départ",
    "3 h before": "3 h avant",
    "before the appointment": "avant le RDV",
    "check-in": "enregistrement",
    "{n} requested reminder(s).": "{n} rappel(s) demandé(s).",
    "No requested reminder (tell me “remind me…”).": "Aucun rappel demandé (dis-moi « rappelle-moi… »).",
    "Planned automatic reminders (3 days):": "Rappels automatiques prévus (3 jours) :",
    "No automatic reminder in the next 3 days (departures, appointments with a location).":
        "Aucun rappel automatique dans les 3 jours (départs, rendez-vous avec un lieu).",
    "Night silence {start}–{end}; birthdays and deadlines: 08:00 review.":
        "Silence de nuit {start}–{end} ; anniversaires et échéances : bilan de 08:00.",
    "in 7 days ({day})": "dans 7 jours ({day})",
    "🎂 Birthday {when}: {names}": "🎂 Anniversaire {when} : {names}",
    "⏰ Deadlines:": "⏰ Échéances :",
    "⏰ Today's reminders:": "⏰ Rappels du jour :",
    # features/travel.py
    "✈️ Flight tracking paused: {reason}. It resumes next month.":
        "✈️ Suivi des vols en pause : {reason}. Il reprend le mois prochain.",
    "🚚 Out for delivery": "🚚 En cours de livraison",
    "📮 Available at a pickup point": "📮 Disponible en point de retrait",
    "✅ Delivered": "✅ Livré",
    "⚠️ Delivery failed": "⚠️ Échec de livraison",
    "⚠️ Incident": "⚠️ Incident",
    "parcel {number}": "colis {number}",
    "🛃 Customs / fees to pay?": "🛃 Douane / frais à régler ?",
    "⏳ No news from the carrier for 7 days": "⏳ Aucune nouvelle du transporteur depuis 7 jours",
    "Last event: {event}": "Dernier événement : {event}",
    "✅ Close the follow-up": "✅ Clore le suivi",
    "✍️ Reminder draft": "✍️ Brouillon de relance",
    "📦 17TRACK credit almost used up ({left} numbers left, kept for your requests): new parcels are no longer "
    "tracked on their own. Top up the 17TRACK account or change service.":
        "📦 Crédit 17TRACK presque épuisé ({left} numéros restants, gardés pour tes demandes) : les nouveaux colis "
        "ne sont plus suivis seuls. Recharger le compte 17TRACK ou changer de service.",
    "📦 Cap of {cap} new parcels tracked this month reached (PARCEL_MONTHLY_REGISTER): new ones will wait until "
    "next month.":
        "📦 Plafond de {cap} nouveaux colis suivis ce mois-ci atteint (PARCEL_MONTHLY_REGISTER) : les nouveaux "
        "attendront le mois prochain.",
    "“{number}” doesn't look like a tracking number.": "« {number} » ne ressemble pas à un numéro de suivi.",
    "📦 I'm watching parcel {number}: I'll tell you when it's out for delivery, delivered or stuck.":
        "📦 Je surveille le colis {number} : je te préviens quand il est en livraison, livré ou bloqué.",
    " (live tracking not configured yet: TRACK17_API_KEY)": " (suivi en direct pas encore configuré : TRACK17_API_KEY)",
    # connectors/flights
    "flights (FlightAware)": "vols (FlightAware)",
    "key present": "cle presente",
    "not configured (FLIGHTAWARE_API_KEY)": "non configure (FLIGHTAWARE_API_KEY)",
    "cap of {cap} FlightAware requests this month (FLIGHT_MONTHLY_CALLS)":
        "plafond de {cap} requêtes FlightAware ce mois-ci (FLIGHT_MONTHLY_CALLS)",
    "❌ CANCELLED": "❌ ANNULÉ",
    "↪️ diverted": "↪️ dérouté",
    "{what} {hour} instead of {planned} (delay {lag} min)": "{what} {hour} au lieu de {planned} (retard {lag} min)",
    "left": "parti",
    "departure": "départ",
    "left at": "parti à",
    "departure on time,": "départ à l’heure,",
    "terminal {terminal}": "terminal {terminal}",
    "gate {gate}": "porte {gate}",
    "landed": "arrivé",
    "expected arrival": "arrivée prévue",
    "{what} {hour} (local time)": "{what} {hour} (heure locale)",
    ", belt {belt}": ", tapis {belt}",
    "FlightAware: {status}": "FlightAware : {status}",
    "❌ Flight cancelled (according to FlightAware). Check your emails / the airline's app for the rebooking.":
        "❌ Vol annulé (d'après FlightAware). Regarde tes mails / l'app de la compagnie pour le report.",
    "↪️ Flight diverted.": "↪️ Vol dérouté.",
    "⚠️ The flight's schedule ({scheduled}) differs from your booking ({booked}): schedule changed?":
        "⚠️ L'horaire du vol ({scheduled}) diffère de ta réservation ({booked}) : horaire modifié ?",
    "⏱ Delay of {lag} min: estimated departure {hour}.": "⏱ Retard de {lag} min : départ estimé {hour}.",
    "✅ Back on time.": "✅ De nouveau à l'heure.",
    "🚪 Gate {gate}": "🚪 Porte {gate}",
    " (terminal {terminal})": " (terminal {terminal})",
    " — changed, before: {gate}": " — changement, avant : {gate}",
    "🏢 Terminal change: {terminal} (before: {before}).": "🏢 Changement de terminal : {terminal} (avant : {before}).",
    # connectors/parcels
    "parcels (17TRACK)": "colis (17TRACK)",
    "not configured (TRACK17_API_KEY)": "non configure (TRACK17_API_KEY)",
    # connectors/weather
    ", rain {rain} %": ", pluie {rain} %",
    "Weather in {city}: ": "Météo à {city} : ",
}
