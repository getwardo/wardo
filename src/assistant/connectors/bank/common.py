"""Bank: categories and normalization shared by the sync, the categorization and the features."""
import re
import unicodedata

from ... import db
from ...i18n import t
from ...settings import settings


# --- the instance's bank: .env first, otherwise what was chosen on Telegram (table settings, features/bank_setup) ----
def _stored(key: str) -> str:
    with db.conn() as c:
        return db.app_settings.get(c, key, default="") or ""


def app_id() -> str:
    """Enable Banking application id."""
    return settings.ENABLEBANKING_APP_ID or _stored("bank_app_id")


def aspsp() -> str:
    """Name of the bank at Enable Banking (e.g. "Revolut")."""
    return settings.BANK_ASPSP or _stored("bank_aspsp")


def country() -> str:
    """Country code of the bank (e.g. "FR")."""
    return settings.BANK_COUNTRY or _stored("bank_country")

# Category keys are stored in the database and returned by the model: never rename them. Labels in English (given to
# the model); shown to the user through category_label().
CATEGORIES = {
    "groceries": "🛒 Groceries", "restaurants": "🍽 Restaurants, bars, delivery", "transport": "🚕 Transport",
    "travel": "✈️ Travel", "housing": "🏠 Housing", "utilities_telecom": "💡 Energy, internet, mobile",
    "subscriptions": "🔁 Subscriptions", "shopping": "🛍 Shopping", "health": "🩺 Health", "leisure": "🎟 Leisure",
    "taxes_admin": "🏛 Taxes, administration", "insurance": "🛡 Insurance", "bank_fees": "🏦 Bank fees",
    "cash": "💶 Cash", "internal_transfers": "🔄 Between my accounts, exchange",
    "transfers": "👥 Transfers from/to people", "income": "💰 Income", "refunds": "↩️ Refunds",
    "personal_care": "💈 Hairdresser, care, beauty", "pets": "🐾 Pets", "car": "🚗 Car (purchase, garage, upkeep)",
    "real_estate": "🏗 Real estate (purchase, sale, works, furnishing)", "other": "📌 Other",
}
EXCLUDED = ("internal_transfers",)  # neither spending nor income (exchange, savings, investments, top-up...)
NON_COURANT = ("real_estate",)       # separate account: it skewed the month's spending (purchase, works, sale)


def category_label(key: str) -> str:
    """Label of a category for the user, in their language (the key itself if unknown)."""
    labels = {
        "groceries": t("🛒 Groceries"), "restaurants": t("🍽 Restaurants, bars, delivery"),
        "transport": t("🚕 Transport"), "travel": t("✈️ Travel"), "housing": t("🏠 Housing"),
        "utilities_telecom": t("💡 Energy, internet, mobile"), "subscriptions": t("🔁 Subscriptions"),
        "shopping": t("🛍 Shopping"), "health": t("🩺 Health"), "leisure": t("🎟 Leisure"),
        "taxes_admin": t("🏛 Taxes, administration"), "insurance": t("🛡 Insurance"),
        "bank_fees": t("🏦 Bank fees"), "cash": t("💶 Cash"),
        "internal_transfers": t("🔄 Between my accounts, exchange"), "transfers": t("👥 Transfers from/to people"),
        "income": t("💰 Income"), "refunds": t("↩️ Refunds"), "personal_care": t("💈 Hairdresser, care, beauty"),
        "pets": t("🐾 Pets"), "car": t("🚗 Car (purchase, garage, upkeep)"),
        "real_estate": t("🏗 Real estate (purchase, sale, works, furnishing)"), "other": t("📌 Other"),
    }
    return labels.get(key, key)


def norm(s: str | None, n: int = 4) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\b([a-z]{3,})\d+\b", r"\1", s)  # alipay otherretail043 -> alipay otherretail
    words = [w for w in s.split() if not re.fullmatch(r"\d+|[a-z]*\d[a-z0-9]{5,}", w)
             and w not in ("cb", "carte", "prlv", "sepa", "vir", "virement", "paiement", "payment", "www", "com", "fr")]
    return " ".join(words[:n])


def eur(x, dec: int = 2, sign: bool = False) -> str:
    """Amount in the French style: 1 234,56"""
    s = f"{x:{'+' if sign else ''},.{dec}f}"
    return s.replace(",", " ").replace(".", ",")
