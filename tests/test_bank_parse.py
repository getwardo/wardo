"""Parsing of Enable Banking transactions (no database)."""
import json
from decimal import Decimal

from assistant.connectors.bank.client import parse_tx

TX = {"credit_debit_indicator": "DBIT", "transaction_amount": {"amount": "12.50", "currency": "EUR"},
      "creditor": {"name": "Corner Shop"}, "remittance_information": ["CARD 1234"],
      "booking_date": "2026-12-01", "status": "BOOK"}


def test_parse_tx_keeps_the_raw_transaction():
    p = parse_tx(TX)
    assert p["raw"] == TX
    json.dumps(p["raw"])  # stored as jsonb: must serialize
    assert p["amount"] == Decimal("-12.50") and p["counterparty"] == "Corner Shop" and p["day"] == "2026-12-01"
