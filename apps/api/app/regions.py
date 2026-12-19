"""Where a person is, and the currency they read amounts in.

People choose their country or region when they create an account (it can be changed under Account); the language is the
one they were using. The platform keeps its books in CNY: prices, statements and payouts are in CNY. For someone in
another country, amounts are also shown in their currency, converted at the reference rate an administrator maintains
(Website admin > Settings). Without a rate for a currency, amounts are shown in CNY only.
"""
from __future__ import annotations

import re

from . import config

BASE = 'CNY'
EURO = ('AT', 'BE', 'CY', 'DE', 'EE', 'ES', 'FI', 'FR', 'GR', 'HR', 'IE', 'IT', 'LT', 'LU', 'LV', 'MT', 'NL', 'PT', 'SI', 'SK')
CURRENCY = {
    'CN': 'CNY', 'HK': 'HKD', 'MO': 'MOP', 'TW': 'TWD', 'JP': 'JPY', 'KR': 'KRW', 'SG': 'SGD', 'MY': 'MYR', 'TH': 'THB',
    'VN': 'VND', 'ID': 'IDR', 'PH': 'PHP', 'IN': 'INR', 'AE': 'AED', 'SA': 'SAR', 'IL': 'ILS', 'TR': 'TRY',
    'US': 'USD', 'CA': 'CAD', 'MX': 'MXN', 'BR': 'BRL', 'GB': 'GBP', 'CH': 'CHF', 'SE': 'SEK', 'NO': 'NOK', 'DK': 'DKK',
    'PL': 'PLN', 'CZ': 'CZK', 'AU': 'AUD', 'NZ': 'NZD', 'ZA': 'ZAR', **{code: 'EUR' for code in EURO},
}
COUNTRIES = sorted(CURRENCY)
CODE = re.compile(r'[A-Z]{2}')
LOCALES = ('zh', 'en')


def clean_country(value: str) -> str:
    """'' (not said) or a country the platform knows. Anything else is refused by the caller's validation."""
    value = (value or '').strip().upper()
    return value if value in CURRENCY else ''


def currency_of(country: str) -> str:
    return CURRENCY.get(country, BASE)


def display(country: str) -> dict:
    """The currency amounts are shown in for this country, and how many of its units one CNY is. Rate 1 = shown in CNY."""
    currency = currency_of(country)
    rate = config.settings.fx_rates.get(currency) if currency != BASE else None
    return {'currency': currency, 'rate': rate} if rate else {'currency': BASE, 'rate': 1}
