"""Symbol lists used by the market overview, screener and stress tests.

The screener uses today's list of large caps. That is fine for screening, but a
backtest over this list has survivorship bias - see backtest/engine.py.
"""
from __future__ import annotations

SP100 = """AAPL ABBV ABT ACN ADBE AIG AMD AMGN AMT AMZN AVGO AXP BA BAC BK BKNG BLK BMY BRK-B C CAT CHTR CL CMCSA COF
COP COST CRM CSCO CVS CVX DE DHR DIS DUK EMR F FDX GD GE GILD GM GOOG GOOGL GS HD HON IBM INTC INTU ISRG JNJ JPM KO
LIN LLY LMT LOW MA MCD MDLZ MDT MET META MMM MO MRK MS MSFT NEE NFLX NKE NOW NVDA ORCL PEP PFE PG PLTR PM PYPL QCOM
RTX SBUX SCHW SO SPG T TGT TMO TMUS TSLA TXN UBER UNH UNP UPS USB V VZ WFC WMT XOM""".split()

INDICES = {"^GSPC": "S&P 500", "^IXIC": "Nasdaq Comp", "^DJI": "Dow Jones", "^RUT": "Russell 2000",
           "^VIX": "VIX", "^GSPTSE": "TSX", "^FTSE": "FTSE 100", "^GDAXI": "DAX", "^FCHI": "CAC 40",
           "^STOXX50E": "Euro Stoxx 50", "OSEBX.OL": "Oslo OSEBX", "^OMX": "OMX Stockholm 30",
           "^N225": "Nikkei 225", "^HSI": "Hang Seng", "000001.SS": "Shanghai Comp", "^BSESN": "Sensex",
           "^AXJO": "ASX 200", "^BVSP": "Bovespa"}

SECTORS = {"XLK": "Technology", "XLC": "Communication", "XLY": "Cons. Discretionary", "XLP": "Cons. Staples",
           "XLF": "Financials", "XLV": "Health Care", "XLI": "Industrials", "XLE": "Energy",
           "XLB": "Materials", "XLU": "Utilities", "XLRE": "Real Estate"}

FX = {"DX-Y.NYB": "Dollar Index", "EURUSD=X": "EUR/USD", "GBPUSD=X": "GBP/USD", "USDJPY=X": "USD/JPY",
      "USDCHF=X": "USD/CHF", "AUDUSD=X": "AUD/USD", "USDCAD=X": "USD/CAD", "USDCNY=X": "USD/CNY",
      "USDNOK=X": "USD/NOK", "EURNOK=X": "EUR/NOK", "USDSEK=X": "USD/SEK", "EURSEK=X": "EUR/SEK"}

COMMODITIES = {"CL=F": "WTI Crude", "BZ=F": "Brent Crude", "NG=F": "Natural Gas", "RB=F": "Gasoline",
               "GC=F": "Gold", "SI=F": "Silver", "PL=F": "Platinum", "HG=F": "Copper", "ZC=F": "Corn",
               "ZW=F": "Wheat", "ZS=F": "Soybeans", "KC=F": "Coffee", "LE=F": "Live Cattle"}

FUTURES = {"ES=F": "S&P 500 E-mini", "NQ=F": "Nasdaq 100 E-mini", "YM=F": "Dow E-mini", "RTY=F": "Russell E-mini",
           "ZT=F": "2Y T-Note", "ZF=F": "5Y T-Note", "ZN=F": "10Y T-Note", "ZB=F": "30Y T-Bond",
           "6E=F": "Euro FX", "6J=F": "Yen", "CL=F": "WTI Crude", "GC=F": "Gold", "VX=F": "VIX Futures"}

CRYPTO = {"BTC-USD": "Bitcoin", "ETH-USD": "Ethereum", "SOL-USD": "Solana", "XRP-USD": "XRP",
          "BNB-USD": "BNB", "DOGE-USD": "Dogecoin", "ADA-USD": "Cardano"}

# ETF proxies for factor analysis (long-short where noted)
FACTOR_ETFS = {"MKT": "SPY", "SIZE": ("IWM", "SPY"), "VALUE": ("IWD", "IWF"), "MOM": ("MTUM", "SPY"),
               "QUAL": ("QUAL", "SPY"), "LOWVOL": ("USMV", "SPY"), "RATES": "IEF", "CREDIT": ("HYG", "IEF")}


def screener_universe(name: str, extra: list[str] | None = None, watchlist: list[str] | None = None) -> list[str]:
    base = SP100 if name.lower() == "sp100" else []
    out = list(dict.fromkeys([*(watchlist or []), *base, *(extra or [])]))
    return [s.upper() for s in out]
