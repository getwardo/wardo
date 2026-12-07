"""features/usage.py : /cost, /budget."""
MESSAGES = {
    "🎙 {name}: {n} call(s), {mins:.0f} min ≈ {cost:.2f} $ (included in the total)":
        "🎙 {name} : {n} appel(s), {mins:.0f} min ≈ {cost:.2f} $ (compris dans le total)",
    "This month's cost:": "Coût du mois :",
    "• nothing": "• rien",
    "Total ≈ {total:.2f} $": "Total ≈ {total:.2f} $",
    "Give an amount in dollars between 0 and 200, e.g. /budget 10":
        "Donne un montant en dollars entre 0 et 200, ex. /budget 10",
    "💸 Today: {spent:.2f} $ out of a cap of {limit:.2f} $ per day (sorting, indexing, bank, reminders). "
    "Conversation, drafts and the review are never blocked.\nChange it: /budget 10":
        "💸 Aujourd'hui : {spent:.2f} $ sur un plafond de {limit:.2f} $ par jour (tri, indexation, banque, "
        "rappels). La conversation, les brouillons et le bilan ne sont jamais bloqués.\nChanger : /budget 10",
}
