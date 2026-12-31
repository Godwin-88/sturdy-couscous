"""Every outside service the platform can talk to, in one list.

A field names the environment variable it replaces, so code asks `connectors.env("FRED_API_KEY")`
and gets the value saved on the Settings page, or the one in .env if nothing was saved there.
`service_env` is the name under which a relay container receives the field.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    env: str = ""
    kind: str = "text"            # text | secret | url | select | toggle | model
    help: str = ""
    default: str = ""
    required: bool = False
    options: Tuple[Tuple[str, str], ...] = ()
    service_env: str = ""

    @property
    def secret(self) -> bool:
        return self.kind == "secret"


@dataclass(frozen=True)
class Connector:
    id: str
    name: str
    group: str                    # brokers | ai | data | chains | alerts
    summary: str                  # what it is for, in the owner's words
    fields: Tuple[Field, ...]
    orders: Tuple[str, ...] = ()  # which orders it can carry: stocks, crypto
    practice: bool = False        # practice money only
    limits: str = ""              # what it does not do; always shown
    signup: str = ""              # where the keys come from
    service: str = ""             # compose profile of the relay it needs
    llm: Dict[str, object] = field(default_factory=dict)


def _key(env: str = "", label: str = "API key", **kw) -> Field:
    return Field("api_key", label, env, "secret", required=True, **kw)


def _ai(id: str, name: str, url: str, signup: str, summary: str, *, env: str = "", model: str = "",
        url_env: str = "", model_env: str = "", **llm) -> Connector:
    return Connector(id, name, "ai", summary, (
        _key(env),
        Field("model", "Model", model_env, "model", default=model, help="Check the key to see the models it can use."),
        *((Field("base_url", "Address", url_env, "url", default=url),) if url_env else ()),
    ), signup=signup, llm={"url": url, **llm})


_ON = (("1", "On"), ("0", "Off"))

CONNECTORS: List[Connector] = [
    # ── Brokers ──────────────────────────────────────────────────────────────
    Connector("alpaca", "Alpaca", "brokers", "US shares, funds, options and crypto, with free practice accounts.", (
        Field("key_id", "Key ID", "ALPACA_API_KEY_ID", "secret", required=True,
              help="Practice keys start with PK."),
        Field("secret_key", "Secret key", "ALPACA_API_SECRET_KEY", "secret", required=True),
        Field("base_url", "Account", "ALPACA_BASE_URL", "select", default="https://paper-api.alpaca.markets",
              options=(("https://paper-api.alpaca.markets", "Practice (paper money)"),
                       ("https://api.alpaca.markets", "Real money"))),
        Field("market_data", "Use Alpaca for price history", "ALPACA_MARKET_DATA", "toggle", default="0",
              help="Off: price history comes from Yahoo Finance.", options=_ON),
    ), orders=("stocks", "crypto"), signup="https://app.alpaca.markets/paper/dashboard/overview",
        limits="Real-money orders stay off until both live-trading switches in .env are on."),
    Connector("tradier", "Tradier sandbox", "brokers", "Practice orders in US shares and funds.", (
        _key(label="Sandbox access token"),
    ), orders=("stocks",), practice=True, signup="https://developer.tradier.com/user/sign_up",
        limits="Shares and funds only, no options. Its practice prices are 15 minutes old, so connect Alpaca too: "
               "current prices come from there, and orders are refused without them."),
    Connector("binance_testnet", "Binance Spot Testnet", "brokers", "Practice crypto orders with test coins.", (
        _key(), Field("secret_key", "Secret key", "", "secret", required=True),
    ), orders=("crypto",), practice=True, signup="https://testnet.binance.vision",
        limits="Trades against USDT, counted as dollars. Binance wipes the test network about once a month; "
               "sell first, or trading stops because the books no longer match."),
    Connector("bybit_testnet", "Bybit practice", "brokers", "Practice crypto orders with test coins.", (
        _key(), Field("secret_key", "Secret key", "", "secret", required=True),
        Field("base_url", "Environment", "", "select", default="https://api-testnet.bybit.com",
              options=(("https://api-testnet.bybit.com", "Testnet"), ("https://api-demo.bybit.com", "Demo trading"))),
    ), orders=("crypto",), practice=True, signup="https://testnet.bybit.com/app/user/api-management",
        limits="Spot only. Trades against USDT, counted as dollars."),
    Connector("okx_demo", "OKX demo", "brokers", "Practice crypto orders with demo money.", (
        _key(), Field("secret_key", "Secret key", "", "secret", required=True),
        Field("passphrase", "Passphrase", "", "secret", required=True, help="The one you chose when creating the key."),
        Field("base_url", "Region of your account", "", "select", default="https://www.okx.com",
              options=(("https://www.okx.com", "Global"), ("https://eea.okx.com", "Europe"),
                       ("https://us.okx.com", "United States"))),
    ), orders=("crypto",), practice=True, signup="https://www.okx.com/demo-trading",
        limits="Spot only, in cash mode. Trades against USDT, counted as dollars. Create the key inside demo trading."),
    Connector("kraken", "Kraken", "brokers", "Real-money crypto account.", (
        Field("api_key", "API key", "KRAKEN_API_KEY", "secret", required=True),
        Field("api_secret", "Private key", "KRAKEN_API_SECRET", "secret", required=True),
    ), signup="https://pro.kraken.com/app/settings/api",
        limits="Kraken has no practice account for spot crypto. Orders stay off until both live-trading "
               "switches in .env are on."),
    Connector("ibkr", "Interactive Brokers", "brokers", "Checks that your IB Gateway is running.", (
        Field("host", "Gateway host", "IBKR_HOST", default="ib-gateway", required=True),
        Field("port", "Port", "IBKR_PORT", default="4002", required=True, help="4002 practice, 4001 real money."),
    ), service="ibkr", signup="https://www.interactivebrokers.com/en/trading/ibgateway-stable.php",
        limits="Connection check only: the platform cannot send orders to Interactive Brokers yet. "
               "The gateway's own login stays in .env."),

    # ── AI models ────────────────────────────────────────────────────────────
    _ai("anthropic", "Claude (Anthropic)", "https://api.anthropic.com/v1", "https://platform.claude.com/keys/api-keys",
        "Claude models.", model="claude-opus-5-6", headroom=4000, plain=True, list_auth="anthropic"),
    _ai("openai", "OpenAI", "https://api.openai.com/v1", "https://platform.openai.com/api-keys", "GPT models.",
        headroom=4000, plain=True, limit="max_completion_tokens"),
    _ai("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
        "https://aistudio.google.com/apikey", "Gemini models.", headroom=4000),
    _ai("groq", "Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys",
        "Fast open models, with a free tier.", env="GROQ_API_KEY", url_env="GROQ_BASE_URL",
        model_env="GROQ_MODEL", model="llama-3.3-70b-versatile"),
    _ai("mistral", "Mistral", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys", "Mistral models."),
    _ai("deepseek", "DeepSeek", "https://api.deepseek.com", "https://platform.deepseek.com/api_keys",
        "DeepSeek models.", headroom=4000),
    _ai("xai", "xAI Grok", "https://api.x.ai/v1", "https://console.x.ai", "Grok models.", headroom=4000),
    _ai("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "https://openrouter.ai/settings/keys",
        "One key for models from many makers.", headroom=2000),
    _ai("together", "Together AI", "https://api.together.xyz/v1", "https://api.together.ai/settings/api-keys",
        "Open models."),
    _ai("fireworks", "Fireworks AI", "https://api.fireworks.ai/inference/v1",
        "https://app.fireworks.ai/settings/users/api-keys", "Open models."),
    _ai("cerebras", "Cerebras", "https://api.cerebras.ai/v1", "https://cloud.cerebras.ai", "Fast open models."),
    _ai("featherless", "Featherless", "https://api.featherless.ai/v1", "https://featherless.ai/account/api-keys",
        "A large catalogue of open models.", env="FEATHERLESS_API_KEY", url_env="FEATHERLESS_BASE_URL",
        model_env="FEATHERLESS_MODEL"),
    Connector("ollama", "Ollama (on your computer)", "ai", "Models running locally. Free, and nothing leaves the machine.", (
        Field("base_url", "Address", "", "url", default="http://host.docker.internal:11434/v1", required=True),
        Field("model", "Model", "", "model", help="Check the address to see the models you have pulled."),
    ), signup="https://ollama.com/download", llm={"url": "http://host.docker.internal:11434/v1", "headroom": 2000}),
    Connector("custom_ai", "Another AI service", "ai", "Any service that speaks the OpenAI chat format "
              "(vLLM, LM Studio, Azure, a company gateway).", (
        Field("base_url", "Address", "AI_BASE_URL", "url", required=True, help="Ends in /v1 for most services."),
        Field("api_key", "API key", "AI_API_KEY", "secret", help="Leave empty if the service needs none."),
        Field("model", "Model", "AI_MODEL", "model", required=True),
    ), llm={"url": "", "headroom": 2000}),

    # ── Data ─────────────────────────────────────────────────────────────────
    Connector("fred", "FRED", "data", "US economic data: interest rates, inflation, release dates.",
              (_key("FRED_API_KEY"),), signup="https://fredaccount.stlouisfed.org/apikeys"),
    Connector("sec_edgar", "SEC EDGAR", "data", "Annual reports of US companies: which customers they name, and for how much of their revenue.",
              (Field("contact", "Contact e-mail", "SEC_EDGAR_CONTACT", required=True, help="The SEC asks every program for one and shuts out those without. It is sent with each request to sec.gov and nowhere else."),),
              signup="https://www.sec.gov/os/webmaster-faq#developers"),
    Connector("embeddings", "Text embeddings", "data", "Finds passages in your books by meaning, not only by words.", (
        _key("EMBEDDING_API_KEY"),
        Field("base_url", "Address", "EMBEDDING_BASE_URL", "url", default="https://api.jina.ai/v1", required=True),
        Field("model", "Model", "EMBEDDING_MODEL", default="jina-embeddings-v3", required=True),
        Field("dim", "Numbers per text", "EMBEDDING_DIM", default="1024", required=True),
    ), signup="https://jina.ai/embeddings",
        limits="Used when the books are loaded into the graph; load them again after changing the model."),
    Connector("speechmatics", "Speechmatics", "data", "Turns earnings calls into text for the research agent.",
              (_key("SPEECHMATICS_API_KEY"),), signup="https://portal.speechmatics.com/settings/api-keys"),

    # ── Alarms ───────────────────────────────────────────────────────────────
    Connector("email", "Alarms by e-mail", "alerts", "Writes to you when something goes wrong, and once after each session that all is well.", (
        Field("to", "Send alarms to", "ALARM_EMAIL_TO", required=True, help="Your e-mail address."),
        Field("server", "E-mail service", "ALARM_EMAIL_SERVER", "select", default="smtp.gmail.com:587", options=(
            ("smtp.gmail.com:587", "Gmail"), ("smtp.mail.yahoo.com:587", "Yahoo"), ("smtp.mail.me.com:587", "iCloud"),
            ("smtp.zoho.com:587", "Zoho"), ("smtp.fastmail.com:587", "Fastmail"))),
        Field("account", "Sent from this account", "ALARM_EMAIL_ACCOUNT", required=True,
              help="The address you sign in with. It can be the same as above."),
        Field("password", "App password", "ALARM_EMAIL_PASSWORD", "secret", required=True,
              help="Not your normal password. Gmail: turn on 2-Step Verification, then create one at myaccount.google.com/apppasswords."),
    ), signup="https://myaccount.google.com/apppasswords",
        limits="Messages never contain balances or positions. Checking sends one test message."),

    # ── Chains ───────────────────────────────────────────────────────────────
    Connector("dreamdex", "DreamDEX on Somnia", "chains", "Event contracts on the Somnia test network.", (
        Field("enabled", "Let the DreamDEX agent look for trades", "DREAMDEX_ENABLED", "toggle", default="1", options=_ON,
              service_env="DREAMDEX_ENABLED"),
        Field("private_key", "Wallet private key", "", "secret", service_env="SOMNIA_PRIVATE_KEY",
              help="Use a wallet made for testing only. Needed only to send test transactions."),
        Field("wallet", "Wallet address", "SOMNIA_WALLET_ADDRESS", service_env="SOMNIA_WALLET_ADDRESS"),
        Field("rpc_url", "Network address", "SOMNIA_RPC_URL", "url", default="https://dream-rpc.somnia.network",
              service_env="SOMNIA_RPC_URL"),
        Field("send", "Send transactions on the test network", "", "toggle", default="0", options=_ON,
              help="Off: orders are only simulated."),
    ), service="dreamdex", signup="https://testnet.somnia.network",
        limits="Test network only from this page."),
    Connector("creditgraph", "Creditcoin (CreditGraph)", "chains", "Loans and evidence on the Creditcoin test network.", (
        Field("enabled", "Let the credit agent look for loans", "CREDITGRAPH_ENABLED", "toggle", default="1", options=_ON),
        Field("seed", "Wallet seed phrase", "", "secret", service_env="CREDITCOIN_EXECUTOR_SEED",
              help="Use a wallet made for testing only."),
        Field("source_rpc", "Ethereum test network address", "", "url", service_env="SOURCE_RPC_URL",
              default="https://ethereum-sepolia-rpc.publicnode.com"),
        Field("rpc_url", "Creditcoin address", "", "url", service_env="CREDITCOIN_RPC_URL",
              default="https://rpc.cc3-testnet.creditcoin.network"),
        Field("ws_url", "Creditcoin live address", "", "url", service_env="CREDITCOIN_WS_URL",
              default="wss://rpc.cc3-testnet.creditcoin.network"),
    ), service="creditgraph", signup="https://docs.creditcoin.org"),
    Connector("web3", "Ethereum test network (DeFi)", "chains", "Lending, pools and fund attestations on Sepolia.", (
        Field("enabled", "Let the DeFi agent look for trades", "DEFI_ENABLED", "toggle", default="1", options=_ON,
              service_env="WEB3_ENABLED"),
        Field("rpc_url", "Network address", "SEPOLIA_RPC_URL", "url", service_env="WEB3_RPC_URL",
              default="https://ethereum-sepolia-rpc.publicnode.com", required=True),
        Field("private_key", "Wallet private key", "WEB3_ORACLE_AUTHORITY_PRIVATE_KEY", "secret",
              service_env="WEB3_ORACLE_AUTHORITY_PRIVATE_KEY", help="Use a wallet made for testing only."),
        Field("wallet", "Wallet address", "WEB3_WALLET_ADDRESS", service_env="WEB3_WALLET_ADDRESS"),
        Field("nav_anchor", "Fund attestation contract", "NAV_ANCHOR_CONTRACT"),
    ), service="web3", signup="https://sepolia.dev"),
]

BY_ID: Dict[str, Connector] = {c.id: c for c in CONNECTORS}
BY_ENV: Dict[str, Tuple[Connector, Field]] = {f.env: (c, f) for c in CONNECTORS for f in c.fields if f.env}


def get(cid: str) -> Optional[Connector]:
    return BY_ID.get(cid)
