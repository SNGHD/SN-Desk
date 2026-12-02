import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def services(tmp_path):
    """Offline services: synthetic prices, temp database, no network."""
    from sndesk.config import load_config
    from sndesk.services import Services

    cfg = load_config(tmp_path / "none.toml", overrides={
        "market_data": {"provider": "synthetic"}, "app": {"data_dir": str(tmp_path), "allowed_hosts": ["testserver"]},
        "paper": {"fill_when_market_closed": True}, "scheduler": {"enabled": False},
        "watchlist": {"symbols": ["SPY", "AAPL"]}})
    s = Services(cfg, offline=True)
    yield s
    s.db.close()


def bars(prices, start="2024-01-02", volume=1_000_000, freq="B", **extra):
    idx = pd.date_range(start, periods=len(prices), freq=freq, tz="UTC")
    df = pd.DataFrame({"open": prices, "high": [p * 1.01 for p in prices], "low": [p * 0.99 for p in prices],
                       "close": prices, "volume": volume}, index=idx)
    for k, v in extra.items():
        df[k] = v
    return df
