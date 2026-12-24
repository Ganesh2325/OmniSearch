import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from omnisearch.domain.models import Usage
from omnisearch.pricing.book import PriceBook, PricingError

CONFIG = Path(__file__).resolve().parents[1] / "config" / "pricing.json"


def rec(**o):
    base = dict(provider="p", product="p_search", billing_unit="request", unit_price="0.005", currency="USD",
                effective_date="2026-01-01", source_url="https://example.com/pricing", last_verified="2026-12-01", pricing_type="official")
    return {**base, **o}


def book(*records, **extra):
    return PriceBook.from_dict({"records": list(records), **extra})


def test_shipped_config_loads_and_every_record_has_provenance():
    b = PriceBook.from_file(CONFIG)
    assert b.records()
    for r in b.records():
        assert r.source_url.startswith("https://") and r.last_verified and r.pricing_type in ("official", "manually_configured", "estimated")


def test_per_request_cost_and_scaled_estimates():
    b = PriceBook.from_file(CONFIG)
    assert b.estimate("brave", "brave_search", 1000).total == Decimal("5.000")
    assert b.estimate("brave", "brave_search", 10000).total == Decimal("50.000")
    assert b.cost_of("brave", Usage(requests=1, billing_unit_hint="brave_search")).total == Decimal("0.005")
    assert b.estimate("exa", "exa_mcp_free", 1000).total == Decimal("0")  # keyless MCP tier is free


def test_provider_reported_cost_takes_precedence_and_is_labelled():
    b = PriceBook.from_file(CONFIG)
    c = b.cost_of("exa", Usage(requests=1, billing_unit_hint="exa_search_auto", reported_cost_usd=0.0123, provider_reported=True))
    assert c.total == Decimal("0.0123") and c.basis == "provider_reported" and not c.is_estimate


def test_credit_billing_uses_reported_credits_then_documented_default():
    b = PriceBook.from_file(CONFIG)
    reported = b.cost_of("tavily", Usage(requests=1, credits=2.0, billing_unit_hint="tavily_search_advanced"))
    assert reported.total == Decimal("0.016") and reported.components[0].component == "credits"
    fallback = b.cost_of("tavily", Usage(requests=3, billing_unit_hint="tavily_search_basic"))
    assert fallback.total == Decimal("0.024")  # 3 requests x 1 documented credit x $0.008
    assert fallback.is_estimate  # manually configured price, so never presented as an invoice


def test_traditional_search_never_gets_token_charges():
    b = PriceBook.from_file(CONFIG)
    c = b.cost_of("brave", Usage(requests=1, billing_unit_hint="brave_search"))
    assert [x.component for x in c.components] == ["request"]


def test_token_components_are_separate_from_request_component():
    b = book(rec(provider="ai", product="ai_search", unit_price="0.01"),
             rec(provider="ai", product="ai_search", billing_unit="1m_input_tokens", unit_price="2.00"),
             rec(provider="ai", product="ai_search", billing_unit="1m_output_tokens", unit_price="8.00"))
    c = b.cost_of("ai", Usage(requests=1, input_tokens=500_000, output_tokens=250_000, billing_unit_hint="ai_search"))
    parts = {x.component: x.amount for x in c.components}
    assert parts == {"request": Decimal("0.01"), "input_tokens": Decimal("1.00"), "output_tokens": Decimal("2.00")}
    assert c.total == Decimal("3.01")


def test_missing_price_is_unpriced_not_zero():
    b = PriceBook.from_file(CONFIG)
    c = b.cost_of("brave", Usage(requests=1, billing_unit_hint="brave_unknown_product"))
    assert c.total is None and c.basis == "unpriced" and "No price configured" in c.note
    assert b.cost_of("brave", Usage(requests=1)).total is None


def test_unbilled_request_costs_nothing():
    assert PriceBook.from_file(CONFIG).cost_of("brave", Usage(requests=0, billing_unit_hint="brave_search")).total == 0


def test_effective_date_selects_the_right_price():
    b = book(rec(unit_price="0.010", effective_date="2025-01-01"), rec(unit_price="0.004", effective_date="2026-06-01"))
    assert b.lookup("p", "p_search", "request", date(2026, 1, 1)).unit_price == Decimal("0.010")
    assert b.lookup("p", "p_search", "request", date(2026, 7, 1)).unit_price == Decimal("0.004")
    assert b.lookup("p", "p_search", "request", date(2024, 1, 1)) is None


@pytest.mark.parametrize("bad", [rec(pricing_type="guess"), rec(billing_unit="gallon"), rec(unit_price="-1"), rec(source_url=""), rec(effective_date="nope")])
def test_invalid_records_are_rejected(bad):
    with pytest.raises(PricingError):
        book(bad)


def test_currency_conversion_requires_a_sourced_rate():
    b = PriceBook.from_file(CONFIG)
    with pytest.raises(PricingError):
        b.convert(Decimal(1), "INR")  # shipped config has no rate, and we refuse to guess
    assert b.convert(Decimal(1), "USD") == (Decimal(1), None)
    with pytest.raises(PricingError):
        PriceBook.from_dict({"records": [], "fx": {"rates": {"INR": {"rate": 83, "source": None, "as_of": None}}}})
    ok = PriceBook.from_dict({"records": [], "fx": {"rates": {"INR": {"rate": "84.5", "source": "ops sheet", "as_of": "2026-12-01"}}}})
    amount, fx = ok.convert(Decimal(2), "inr")
    assert amount == Decimal("169.0") and fx.source == "ops sheet"


def test_prices_come_from_data_not_code():
    # Editing the file changes the result with no code change.
    data = json.loads(CONFIG.read_text())
    for r in data["records"]:
        if r["product"] == "brave_search":
            r["unit_price"] = "0.010"
    assert PriceBook.from_dict(data).estimate("brave", "brave_search", 1000).total == Decimal("10.000")
