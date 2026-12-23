"""Price book and cost attribution.

Prices are data, not code: they load from a JSON file an operator can edit.
Costs are *list price x measured usage*. They are not an invoice, and each
breakdown says whether it came from the provider's own cost field or from the book.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from omnisearch.domain.models import Usage

PRICING_TYPES = {"official", "manually_configured", "estimated"}
BILLING_UNITS = {"request", "credit", "1m_input_tokens", "1m_output_tokens", "page"}
_MILLION = Decimal(1_000_000)


class PricingError(ValueError):
    pass


@dataclass(frozen=True)
class PriceRecord:
    provider: str
    product: str
    billing_unit: str
    unit_price: Decimal
    currency: str
    effective_date: date
    source_url: str
    last_verified: date
    pricing_type: str
    notes: str = ""


@dataclass(frozen=True)
class CostComponent:
    component: str  # request | credits | input_tokens | output_tokens | extracted_pages
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    currency: str
    pricing_type: str


@dataclass(frozen=True)
class CostBreakdown:
    provider: str
    product: str | None
    currency: str
    total: Decimal | None  # None when no price is configured
    components: tuple[CostComponent, ...]
    basis: str  # "provider_reported" | "price_book" | "unpriced"
    note: str = ""

    @property
    def is_estimate(self) -> bool:
        return self.basis != "provider_reported" or any(c.pricing_type != "official" for c in self.components)


@dataclass(frozen=True)
class FxRate:
    currency: str
    rate: Decimal
    source: str
    as_of: date


class PriceBook:
    def __init__(
        self, records: list[PriceRecord], fx: dict[str, FxRate] | None = None, credits_per_call: dict[str, Decimal] | None = None
    ) -> None:
        self._records = records
        self._fx = fx or {}
        self._credits_per_call = credits_per_call or {}

    # ---- loading ------------------------------------------------------
    @classmethod
    def from_file(cls, path: str | Path) -> PriceBook:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PriceBook:
        records = [_parse_record(r) for r in data.get("records", [])]
        fx: dict[str, FxRate] = {}
        for cur, entry in (data.get("fx", {}).get("rates", {}) or {}).items():
            if entry and entry.get("rate") is not None:
                if not entry.get("source") or not entry.get("as_of"):
                    raise PricingError(f"FX rate for {cur} needs a source and as_of date")
                fx[cur.upper()] = FxRate(cur.upper(), Decimal(str(entry["rate"])), entry["source"], date.fromisoformat(entry["as_of"]))
        cpc = {k: Decimal(str(v)) for k, v in (data.get("credits_per_call") or {}).items() if not k.startswith("_")}
        return cls(records, fx, cpc)

    # ---- lookup -------------------------------------------------------
    def records(self) -> list[PriceRecord]:
        return list(self._records)

    def lookup(self, provider: str, product: str, billing_unit: str, on: date | None = None) -> PriceRecord | None:
        on = on or date.today()
        candidates = [
            r for r in self._records
            if r.provider == provider and r.product == product and r.billing_unit == billing_unit and r.effective_date <= on
        ]
        return max(candidates, key=lambda r: r.effective_date) if candidates else None

    # ---- costing ------------------------------------------------------
    def cost_of(self, provider: str, usage: Usage, on: date | None = None) -> CostBreakdown:
        """Cost of one execution. Every applicable billing component is listed separately."""
        product = usage.billing_unit_hint
        if usage.requests == 0 and not usage.credits and not usage.input_tokens and not usage.output_tokens:
            return CostBreakdown(provider, product, "USD", Decimal(0), (), "price_book", "Request was not billed")
        if usage.reported_cost_usd is not None:
            amount = Decimal(str(usage.reported_cost_usd))
            comp = CostComponent("provider_reported_total", Decimal(1), amount, amount, "USD", "official")
            return CostBreakdown(provider, product, "USD", amount, (comp,), "provider_reported", "Cost reported by the provider in its response")
        if product is None:
            return CostBreakdown(provider, None, "USD", None, (), "unpriced", "Usage has no billing product")

        comps: list[CostComponent] = []
        missing: list[str] = []

        def add(component: str, unit: str, qty: Decimal | None) -> None:
            if qty is None or qty == 0:
                return
            rec = self.lookup(provider, product, unit, on)
            if rec is None:
                missing.append(f"{component} ({unit})")
                return
            q = qty / _MILLION if unit.startswith("1m_") else qty
            comps.append(CostComponent(component, qty, rec.unit_price, q * rec.unit_price, rec.currency, rec.pricing_type))

        # A product is billed either per request or per credit; never both.
        if usage.credits is not None and self.lookup(provider, product, "credit", on):
            add("credits", "credit", Decimal(str(usage.credits)))
        elif self.lookup(provider, product, "request", on):
            add("request", "request", Decimal(usage.requests))
        elif self.lookup(provider, product, "credit", on):
            # Credits were not reported; fall back to the product's documented credits-per-call if configured.
            credits = self._default_credits(product)
            if credits is None:
                missing.append("credits (not reported by provider)")
            else:
                add("credits", "credit", credits * usage.requests)
        else:
            missing.append("request")
        add("input_tokens", "1m_input_tokens", Decimal(usage.input_tokens) if usage.input_tokens else None)
        add("output_tokens", "1m_output_tokens", Decimal(usage.output_tokens) if usage.output_tokens else None)
        add("extracted_pages", "page", Decimal(usage.extracted_pages) if usage.extracted_pages else None)

        if missing:
            return CostBreakdown(provider, product, "USD", None, tuple(comps), "unpriced", "No price configured for: " + ", ".join(missing))
        total = sum((c.amount for c in comps), Decimal(0))
        return CostBreakdown(provider, product, comps[0].currency if comps else "USD", total, tuple(comps), "price_book")

    def _default_credits(self, product: str) -> Decimal | None:
        return self._credits_per_call.get(product)

    def estimate(self, provider: str, product: str, requests: int, on: date | None = None) -> CostBreakdown:
        """Estimate for N requests of one product (e.g. 1,000 / 10,000). Always an estimate."""
        usage = Usage(requests=requests, billing_unit_hint=product)
        return self.cost_of(provider, usage, on)

    # ---- currency -----------------------------------------------------
    def convert(self, amount: Decimal, currency: str) -> tuple[Decimal, FxRate | None]:
        """Convert USD to ``currency``. Raises if no FX rate is configured; never guesses."""
        currency = currency.upper()
        if currency == "USD":
            return amount, None
        fx = self._fx.get(currency)
        if fx is None:
            raise PricingError(f"No FX rate configured for {currency}. Ask an administrator to set one in pricing config.")
        return amount * fx.rate, fx


def _parse_record(r: dict[str, Any]) -> PriceRecord:
    try:
        rec = PriceRecord(
            provider=r["provider"], product=r["product"], billing_unit=r["billing_unit"],
            unit_price=Decimal(str(r["unit_price"])), currency=r["currency"].upper(),
            effective_date=date.fromisoformat(r["effective_date"]), source_url=r["source_url"],
            last_verified=date.fromisoformat(r["last_verified"]), pricing_type=r["pricing_type"], notes=r.get("notes", ""),
        )
    except (KeyError, ValueError, ArithmeticError) as exc:
        raise PricingError(f"Invalid price record {r.get('provider')}/{r.get('product')}: {exc}") from exc
    if rec.pricing_type not in PRICING_TYPES:
        raise PricingError(f"Unknown pricing_type {rec.pricing_type!r}")
    if rec.billing_unit not in BILLING_UNITS:
        raise PricingError(f"Unknown billing_unit {rec.billing_unit!r}")
    if rec.unit_price < 0:
        raise PricingError("unit_price must be >= 0")
    if not rec.source_url:
        raise PricingError("source_url is required")
    return rec
