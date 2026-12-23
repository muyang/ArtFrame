"""Process configuration. Production refuses to start with demo secrets or insecure cookies."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEMO_BOOTSTRAP_TOKEN = 'artframe-local-demo'
LEGAL_PROFILE_KEYS = ('legal_name', 'legal_name_en', 'registered_address', 'registered_address_en', 'contact_email',
                      'complaint_email', 'tax_id', 'invoice_note_zh', 'invoice_note_en')
SPACE_PRICING_DEFAULTS = {'cn': {'currency': 'CNY', 'setup_fee_cents': 169900, 'monthly_fee_cents': 69900},
                          'na': {'currency': 'USD', 'setup_fee_cents': 24900, 'monthly_fee_cents': 9900}}
NORTH_AMERICA_PRICING_DEFAULTS = {'currency': 'USD', 'monthly_cents': 699, 'annual_cents': 6900, 'price_version': 'na-2026-12'}


def _stored_int(key: str, default: int) -> int:
    value = stored(key)
    try:
        return max(0, int(value)) if value is not None else default
    except (TypeError, ValueError):
        return default


def stored(key: str):
    """A value an administrator saved in Website admin > Settings (platform_settings), or None to use the environment."""
    import json
    from . import db
    try:
        with db.connect() as conn:
            row = conn.execute('SELECT value FROM platform_settings WHERE key=?', (key,)).fetchone()
    except Exception:  # before migrations ran (CLI tools, first start): fall back to the environment
        return None
    return json.loads(row['value']) if row else None


def _flag(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value == '':
        return default
    return value.strip().lower() in ('1', 'true', 'yes', 'on')


@dataclass
class Settings:
    env: str = field(default_factory=lambda: os.getenv('ARTFRAME_ENV', 'development').strip().lower())
    bootstrap_token: str = field(default_factory=lambda: os.getenv('ARTFRAME_BOOTSTRAP_TOKEN', DEMO_BOOTSTRAP_TOKEN))
    setup_token: str = field(default_factory=lambda: os.getenv('ARTFRAME_SETUP_TOKEN', ''))
    metrics_token: str = field(default_factory=lambda: os.getenv('ARTFRAME_METRICS_TOKEN', ''))
    session_days: int = field(default_factory=lambda: int(os.getenv('ARTFRAME_SESSION_DAYS', '14')))
    trusted_proxies: int = field(default_factory=lambda: int(os.getenv('ARTFRAME_TRUSTED_PROXY_HOPS', '0')))

    @property
    def production(self) -> bool:
        return self.env == 'production'

    @property
    def cookie_secure(self) -> bool:
        return _flag('ARTFRAME_COOKIE_SECURE', self.production)

    @property
    def open_signup_default(self) -> bool:
        return _flag('ARTFRAME_OPEN_SIGNUP', not self.production)

    @property
    def open_signup(self) -> bool:
        """Anyone may create a new workspace. Off in production unless enabled (environment or admin settings)."""
        value = stored('open_signup')
        return self.open_signup_default if value is None else bool(value)

    @property
    def artist_signup_default(self) -> bool:
        return _flag('ARTFRAME_ARTIST_SIGNUP', not self.production)

    @property
    def artist_signup(self) -> bool:
        """Artists may create their own contributor account. Works still need review before publication."""
        value = stored('artist_signup')
        return self.artist_signup_default if value is None else bool(value)

    @property
    def royalty_rate_default(self) -> int:
        """Artist royalty per display hour on other people's frames, in fen (1/100 CNY). Pilot placeholder: 30 = ¥0.30."""
        try:
            return max(0, int(os.getenv('ARTFRAME_ROYALTY_CENTS_PER_HOUR', '30')))
        except ValueError:
            return 30

    @property
    def royalty_rate(self) -> int:
        value = stored('royalty_cents_per_hour')
        return self.royalty_rate_default if value is None else int(value)

    @property
    def membership_days_default(self) -> int:
        """Days of membership a new hardware frame includes, granted to its home on first activation. 0 turns the grant off."""
        try:
            return max(0, int(os.getenv('ARTFRAME_MEMBERSHIP_DAYS', '365')))
        except ValueError:
            return 365

    @property
    def membership_days(self) -> int:
        value = stored('membership_included_days')
        return self.membership_days_default if value is None else int(value)

    @property
    def membership_grace_days(self) -> int:
        """Days after the end during which a home still counts as a member (time to renew offline)."""
        value = stored('membership_grace_days')
        return 7 if value is None else int(value)

    @property
    def withdrawal_notice_days(self) -> int:
        """Days between an artist asking to withdraw a work members use and the work leaving the catalogue. 0: at once."""
        value = stored('withdrawal_notice_days')
        return 30 if value is None else int(value)

    @property
    def ai_generated_policy(self) -> str:
        """Works their artist declares as mostly AI-generated: 'allowed' (like any work), 'no_editions' (published with the
        label, but not sold as limited editions) or 'refused' (cannot be submitted). AI-assisted works are always accepted."""
        value = stored('ai_generated_policy')
        return value if value in ('allowed', 'no_editions', 'refused') else 'no_editions'

    @property
    def edition_share(self) -> int:
        """The artist's share of an edition's price, in percent."""
        value = stored('edition_artist_share_percent')
        return 70 if value is None else int(value)

    @property
    def fx_rates(self) -> dict:
        """Reference rates for showing CNY amounts in another currency: units of that currency for 1 CNY, e.g. {"USD": 0.14}.
        Set by an administrator; a currency without a rate is shown in CNY. Statements are always settled in CNY."""
        value = stored('fx_rates')
        return {k: float(v) for k, v in value.items()} if isinstance(value, dict) else {}

    @property
    def insight_min_homes(self) -> int:
        """Audience figures for artists are only shown when at least this many homes are behind them."""
        try:
            return max(1, int(os.getenv('ARTFRAME_INSIGHT_MIN_HOMES', '5' if self.production else '1')))
        except ValueError:
            return 5

    @property
    def legal_profile(self) -> dict:
        """Operator identity and invoice fields for legal pages and agreements; all may be empty until confirmed."""
        return {key: (stored(key) if isinstance(stored(key), str) else '') for key in LEGAL_PROFILE_KEYS}

    @property
    def space_pricing(self) -> dict:
        """Current quoted space prices; existing spaces keep the amounts captured when they were activated."""
        return {
            'cn': {'currency': 'CNY',
                   'setup_fee_cents': _stored_int('space_cn_setup_fee_cents', SPACE_PRICING_DEFAULTS['cn']['setup_fee_cents']),
                   'monthly_fee_cents': _stored_int('space_cn_monthly_fee_cents', SPACE_PRICING_DEFAULTS['cn']['monthly_fee_cents'])},
            'na': {'currency': 'USD',
                   'setup_fee_cents': _stored_int('space_na_setup_fee_cents', SPACE_PRICING_DEFAULTS['na']['setup_fee_cents']),
                   'monthly_fee_cents': _stored_int('space_na_monthly_fee_cents', SPACE_PRICING_DEFAULTS['na']['monthly_fee_cents'])},
        }

    @property
    def north_america_pricing(self) -> dict:
        """Current English price-test offer; recorded waitlist rows keep the price they saw."""
        version = stored('north_america_price_version')
        return {'currency': 'USD',
                'monthly_cents': _stored_int('north_america_monthly_cents', NORTH_AMERICA_PRICING_DEFAULTS['monthly_cents']),
                'annual_cents': _stored_int('north_america_annual_cents', NORTH_AMERICA_PRICING_DEFAULTS['annual_cents']),
                'price_version': version.strip() if isinstance(version, str) and version.strip() else NORTH_AMERICA_PRICING_DEFAULTS['price_version']}

    @property
    def web_origins(self) -> list:
        """Browser origins allowed to call the API cross-origin: the buyer website and the content console."""
        raw = os.getenv('ARTFRAME_WEB_ORIGINS')
        if raw is None:
            return [] if self.production else ['http://127.0.0.1:3000', 'http://localhost:3000']
        return [o.strip().rstrip('/') for o in raw.split(',') if o.strip()]

    @property
    def console_origins(self) -> list:
        """The content console's own origins. When set, the admin, ops and artist APIs refuse browser calls from any
        other origin (such as the buyer website), so a problem on the public site cannot reach the back office."""
        raw = os.getenv('ARTFRAME_CONSOLE_ORIGINS', '')
        return [o.strip().rstrip('/') for o in raw.split(',') if o.strip()]

    @property
    def commerce_sandbox(self) -> bool:
        """Test-credit marketplace. Never real money; hidden in production by default."""
        return _flag('ARTFRAME_COMMERCE_SANDBOX', not self.production)

    def problems(self) -> list:
        from . import db
        issues = []
        if not self.production:
            return issues
        if self.bootstrap_token == DEMO_BOOTSTRAP_TOKEN or len(self.bootstrap_token) < 24:
            issues.append('ARTFRAME_BOOTSTRAP_TOKEN must be set to a random value of at least 24 characters')
        if not self.cookie_secure:
            issues.append('ARTFRAME_COOKIE_SECURE must not be disabled in production (serve over HTTPS)')
        if not db.is_postgres():
            issues.append('ARTFRAME_DATABASE_URL must point to PostgreSQL in production')
        if not self.web_origins:
            issues.append('ARTFRAME_WEB_ORIGINS must list the website and console origins, e.g. https://www.example.com,https://console.example.com')
        elif any(not o.startswith('https://') for o in self.web_origins):
            issues.append('ARTFRAME_WEB_ORIGINS must use https:// origins in production')
        if any(not o.startswith('https://') for o in self.console_origins):
            issues.append('ARTFRAME_CONSOLE_ORIGINS must use https:// origins in production')
        if self.setup_token and len(self.setup_token) < 16:
            issues.append('ARTFRAME_SETUP_TOKEN must be at least 16 characters')
        return issues


settings = Settings()


def reload() -> Settings:
    global settings
    settings = Settings()
    return settings
