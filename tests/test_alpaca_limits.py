"""Every request to Alpaca ends. The library sets no time limit, so a dropped connection stopped the caller for good."""

import re
import socket
import time
from pathlib import Path

import pytest

from common.connectors import alpaca_keys

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def silent():
    """A server that takes the connection and never answers."""
    s = socket.create_server(("127.0.0.1", 0))
    yield f"http://127.0.0.1:{s.getsockname()[1]}"
    s.close()


def test_a_silent_broker_ends_in_an_error_and_an_order_there_is_unclear(silent, monkeypatch):
    trading = pytest.importorskip("alpaca.trading.client")
    from alpaca_client import unclear
    monkeypatch.setattr(alpaca_keys, "LIMITS", (0.5, 0.5))
    c = alpaca_keys.bounded(trading.TradingClient("k", "s", paper=True, url_override=silent))
    t = time.monotonic()
    with pytest.raises(Exception) as e:
        c.get_account()
    assert time.monotonic() - t < 5
    assert unclear(e.value)          # the order may have arrived: the next sync asks


def test_no_client_is_made_without_a_limit():
    made = re.compile(r"(?<!import )(?<!, )\b(TradingClient|(?:Stock|Crypto|Option)HistoricalDataClient)\(")
    for f in [*ROOT.glob("agent/**/*.py"), *ROOT.glob("api/**/*.py"), *ROOT.glob("common/**/*.py")]:
        text = f.read_text()
        for m in made.finditer(text):
            assert text[:m.start()].endswith("bounded("), f"{f.relative_to(ROOT)}: {m.group(1)}"
