"""Bank: categorization of transactions (rules, then the model with cross-checking, then web search).

The only place where a connector calls the model (tolerated exception, docs/ARCHITECTURE.md): once per unknown
counterparty, correctable in conversation. Totals are always computed in SQL.
"""
import logging
import re
from collections import defaultdict

from ... import db
from ...i18n import t
from ...llm import tasks
from ...settings import settings
from .common import CATEGORIES, category_label, eur, norm

log = logging.getLogger(__name__)

MCC = [((5411, 5411), "groceries"), ((5422, 5499), "groceries"), ((5812, 5814), "restaurants"),
       ((4111, 4111), "transport"), ((4121, 4121), "transport"), ((4131, 4131), "transport"),
       ((4784, 4789), "transport"), ((5541, 5542), "transport"), ((7523, 7523), "transport"), ((5172, 5172), "transport"),
       ((3000, 3299), "travel"), ((3351, 3999), "travel"), ((4112, 4112), "travel"), ((4411, 4411), "travel"),
       ((4511, 4511), "travel"), ((4722, 4723), "travel"), ((7011, 7012), "travel"), ((7512, 7512), "travel"),
       ((4812, 4816), "utilities_telecom"), ((4900, 4900), "utilities_telecom"), ((4899, 4899), "subscriptions"),
       ((5815, 5818), "subscriptions"), ((5912, 5912), "health"), ((8011, 8099), "health"), ((5975, 5976), "health"),
       ((6010, 6011), "cash"), ((6300, 6399), "insurance"), ((9211, 9399), "taxes_admin"),
       ((7832, 7841), "leisure"), ((7911, 7999), "leisure"), ((5940, 5949), "leisure"),
       ((5200, 5999), "shopping")]
# {bank}: name of the bank (settings.BANK_ASPSP, normalized); patterns: words()
_WORDS = [
    (r"uber ?eats|deliveroo|just ?eat|starbucks|mcdonald|burger king|kfc|subway|domino", "restaurants"),
    (r"carrefour|leclerc|auchan|monoprix|franprix|lidl|aldi|intermarche|picard|casino|super ?u|naturalia|biocoop|"
     r"grand frais|carrefour city|g20|spar|la vie claire", "groceries"),
    (r"\buber\b|bolt|heetch|\bg7\b|ratp|navigo|blablacar|lime|dott|velib|parking|indigo|sanef|vinci autoroute|"
     r"aprr|esso|\bbp\b|totalenergies station", "transport"),
    (r"sncf|ouigo|trainline|air ?france|easyjet|ryanair|transavia|vueling|lufthansa|booking|airbnb|expedia|"
     r"hotel|eurostar|aegean|cyprus airways", "travel"),
    (r"netflix|spotify|deezer|disney|canal ?\+|apple com bill|icloud|google one|youtube|prime video|amazon prime|"
     r"openai|anthropic|claude|chatgpt|github|notion|dropbox|adobe|microsoft|1password|bitwarden|nordvpn|"
     r"contabo|backblaze|tailscale|ovh|hetzner|cloudflare", "subscriptions"),
    (r"\bedf\b|engie|totalenergies electricite|free ?mobile|\bfree\b|orange|\bsfr\b|bouygues|sosh|red by sfr|"
     r"eau de|veolia|suez", "utilities_telecom"),
    (r"pharmacie|doctolib|medecin|dentiste|ameli|cpam|mutuelle|laboratoire|opticien", "health"),
    (r"dgfip|impots|tresor public|amende|\bants\b|urssaf|caf\b", "taxes_admin"),
    (r"\baxa\b|maif|macif|allianz|alan insurance|alan sa\b|luko|matmut|groupama|generali|assurance", "insurance"),
    (r"loyer|syndic|foncia|nexity|charges copro|notaire", "housing"),
    (r"cash withdrawal|retrait|\batm\b", "cash"),
    (r"barber|coiff|\bhair\b|\bspa\b|nails?\b|esthetique|beauty|beaute|salon de|manucure|massage", "personal_care"),
    (r"\bvet\b|veterinai|\bpets?\b|animalerie|zooplus|pet bazaar|pet care|toilettage", "pets"),
    (r"car wash|lavage|garage|controle technique|norauto|feu vert|car sales|pneu|midas|speedy|carrosserie", "car"),
    (r"exchanged to|to eur|to usd|to gbp|savings|vault|coffre|epargne|top ?up|recharge|apple pay top|"
     r"pocket|transfer to {bank}|money added", "internal_transfers"),
    (r"{bank}.*(fee|frais)|frais bancaires|commission|cotisation carte|plan fee|premium plan|metal plan", "bank_fees"),
    (r"salaire|salary|payroll|\bpaie\b", "income"),
    (r"refund|rembours", "refunds"),
]


def words() -> list[tuple[str, str]]:
    """Keyword patterns per category (the instance's bank name inserted where needed)."""
    bank = re.escape(norm(settings.BANK_ASPSP, 6))
    return [(pat.replace("{bank}", bank), cat) for pat, cat in _WORDS]


def rule_category(tx: dict) -> str | None:
    text = norm(f"{tx['counterparty'] or ''} {tx['label'] or ''}", 40) + " " + (tx["counterparty"] or "").lower()
    for pat, cat in words():
        if re.search(pat, text):
            if cat in ("refunds",) and tx["amount"] < 0:
                continue
            return cat
    if tx.get("mcc") and str(tx["mcc"]).isdigit():
        m = int(tx["mcc"])
        for (lo, hi), cat in MCC:
            if lo <= m <= hi:
                return "refunds" if tx["amount"] > 0 and cat not in ("cash",) else cat
    return None


def _hints(c, key: str, rows: list[dict]) -> str:
    """Cross-checking to categorize a counterparty: emails that mention it, calendar and trips at those dates,
    currency."""
    out = []
    days = sorted({r["day"] for r in rows})[-4:]
    amts = ", ".join(f"{eur(r['amount'])} on {r['day']:%d/%m/%Y}" for r in rows[-4:])
    out.append(f"{len(rows)} transaction(s): {amts}")
    rates = [x for x in {(r["raw"].get("exchange_rate") or {}).get("exchange_rate") for r in rows}
             if x and abs(float(x) - 1) > 0.02]
    if rates:
        out.append(f"payment in a foreign currency (exchange rate {float(rates[0]):.3f} for 1 EUR)")
    name = rows[0]["counterparty"] or key
    words = " ".join(w for w in norm(name, 6).split() if len(w) > 2)
    if words:
        mails = db.messages.mentioning(c, words, near=days[-1], limit=2)
        for m in mails:
            out.append(f"email of {m['sent_at']:%d/%m/%Y} from {m['from_name'] or '?'}: \"{m['subject'] or ''}\" — "
                       f"{(m['summary'] or '')[:160]}")
    for d in days[-2:]:
        evs = db.events.agenda_hints_around(c, d)
        if evs:
            out.append(f"calendar around {d:%d/%m}: " + "; ".join(f"{e['t']}" + (f" ({e['l']})" if e["l"] else "") for e in evs))
    return "\n".join(out)


def categorize_pending(c, budget_calls: int = 20, web: bool = True) -> int:
    """Categorizes uncategorized transactions: lookup table, rules, then Haiku with cross-checking (emails, calendar,
    currency); what stays uncertain or "other": Sonnet with web search (settings.BANK_WEB_BUDGET at most)."""
    rows = db.bank.uncategorized(c)
    if not rows:
        return 0
    known = db.bank.known_categories(c)
    unknown = defaultdict(list)
    for r in rows:
        k = ("+" if r["amount"] > 0 else "-") + r["counterparty_key"]
        cat = known.get(k)
        if cat:
            db.bank.set_category(c, r["id"], category=cat, source="table")
            continue
        cat = rule_category({"counterparty": r["counterparty"], "label": r["label"], "mcc": r["mcc"], "amount": r["amount"]})
        if cat:
            db.bank.set_category(c, r["id"], category=cat, source="rule")
            continue
        unknown[k].append(r)

    def item(k):
        r0 = unknown[k][0]
        return {"key": k, "counterparty": r0["counterparty"], "label": (r0["label"] or "")[:120],
                "type": r0["bank_code"], "direction": "income" if r0["amount"] > 0 else "spending",
                "indices": _hints(c, k, unknown[k])}

    def save(res, source):
        for it in res:
            if it["key"] in unknown and it["category"] in CATEGORIES:
                db.bank.save_category(c, it["key"], category=it["category"], source=source, note=it.get("explanation"))

    facts = "\n".join(f"- {text}" for text in db.facts.trusted_current_texts(c))
    keys = list(unknown)
    doubtful = []
    for i in range(0, min(len(keys), budget_calls * 40), 40):
        batch = keys[i:i + 40]
        res = tasks.bank_categories([item(k) for k in batch], CATEGORIES, facts)
        save(res, "haiku")  # uncertain ones are kept until something better (web search below)
        sure = {x["key"] for x in res if x["confidence"] == "high" and x["category"] != "other"}
        doubtful += [k for k in batch if k not in sure]
    if web and doubtful:
        # largest amounts first: that is where a mistake costs
        doubtful.sort(key=lambda k: -sum(abs(r["amount"]) for r in unknown[k]))
        doubtful = [k for k in doubtful if sum(abs(r["amount"]) for r in unknown[k]) >= 10]  # not for 3 €
        for i in range(0, min(len(doubtful), settings.BANK_WEB_BUDGET), 10):
            batch = doubtful[i:i + 10]
            try:
                save(tasks.bank_research([item(k) for k in batch], CATEGORIES, facts), "sonnet_web")
            except Exception as e:
                log.warning("web search of counterparties: %s: %s", type(e).__name__, e)
                break
    # everything that could not be categorized: "other" (recategorized if the user corrects it)
    known_src = db.bank.known_categories_with_source(c)
    n = 0
    for k, rs in unknown.items():
        cat, src = known_src.get(k, ("other", "default"))
        db.bank.set_category_many(c, [r["id"] for r in rs], category=cat, source=src)
        n += len(rs)
    return n


def refine() -> str:
    """Targeted categorization, redoing nothing already categorized: uncategorized transactions (Haiku with
    cross-checking), then web search for the counterparties left in "other" only (>= 10 €)."""
    with db.conn() as c:
        n = categorize_pending(c, budget_calls=100, web=False)
        rows = db.bank.doubtful_others(c)
        unknown = defaultdict(list)
        for r in rows:
            unknown[("+" if r["amount"] > 0 else "-") + r["counterparty_key"]].append(r)
        keys = sorted((k for k in unknown if sum(abs(r["amount"]) for r in unknown[k]) >= 10),
                      key=lambda k: -sum(abs(r["amount"]) for r in unknown[k]))[:settings.BANK_WEB_BUDGET]
        facts = "\n".join(f"- {text}" for text in db.facts.trusted_current_texts(c))
        found = 0
        for i in range(0, len(keys), 10):
            batch = keys[i:i + 10]
            items = [{"key": k, "counterparty": unknown[k][0]["counterparty"], "label": (unknown[k][0]["label"] or "")[:120],
                      "type": unknown[k][0]["bank_code"], "direction": "income" if unknown[k][0]["amount"] > 0 else "spending",
                      "indices": _hints(c, k, unknown[k])} for k in batch]
            for it in tasks.bank_research(items, CATEGORIES, facts):
                if it["key"] in unknown and it["category"] in CATEGORIES:
                    db.bank.save_category(c, it["key"], category=it["category"], source="sonnet_web", note=it.get("explanation"))
                    db.bank.set_category_many(c, [r["id"] for r in unknown[it["key"]]], category=it["category"], source="sonnet_web")
                    found += it["category"] != "other"
        autre = db.bank.others_total(c)
    return t("{n} uncategorized transactions categorized; {searched} \"other\" counterparties searched on the web, "
             "{found} identified; left in \"other\": {left} ({left_total} €)",
             n=n, searched=len(keys), found=found, left=autre["n"], left_total=eur(autre["s"]))


def reclassify() -> str:
    """WARNING: redoes ALL the automatic categorization (pays Haiku and the web search again, ~2-3 $); keeps the
    user's corrections. To complete without redoing everything: refine()."""
    with db.conn() as c:
        for r in db.bank.all_counterparties(c):  # up-to-date normalization
            db.bank.set_counterparty_key(c, r["id"], norm(r["counterparty"]) or norm(r["label"]) or "unknown")
        db.bank.reset_auto_categories(c)
        n = categorize_pending(c, budget_calls=100)
        rows = db.bank.count_by_category_source(c)
        autre = db.bank.others_total(c)
    return (t("{n} transactions recategorized; ", n=n) + ", ".join(f"{r['category_src']} {r['n']}" for r in rows)
            + t("; left in \"other\": {left} ({left_total} €)", left=autre["n"], left_total=eur(autre["s"])))


def set_category(counterparty: str, category: str) -> str:
    """User's correction: all the transactions of this counterparty (past and future)."""
    if category not in CATEGORIES:
        raise ValueError(f"unknown category: {category}")
    key = norm(counterparty)
    if not key:
        raise ValueError("empty counterparty")
    with db.conn() as c:
        rows = db.bank.keys_like(c, key)
        if not rows:
            return t("No transaction found for “{counterparty}”.", counterparty=counterparty)
        for r in rows:
            k = ("+" if r["credit"] else "-") + r["counterparty_key"]
            db.bank.save_user_category(c, k, category=category)
        n = db.bank.set_user_category_like(c, key, category=category)
    return t("“{counterparty}” filed under {category} ({n} transaction(s)).", counterparty=counterparty,
             category=category_label(category), n=n)
