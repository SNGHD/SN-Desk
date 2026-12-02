"""The invented world used by demo mode.

Everything in here is made up: companies, tickers, indices, currencies, commodities, people and funds.
Any resemblance to a real company, person or price is a coincidence. Prices are synthetic random walks
that are scaled to land on the ``price`` below.
"""
from __future__ import annotations

from dataclasses import dataclass

TAG = "(DEMO)"


@dataclass(frozen=True)
class Company:
    ticker: str
    name: str
    sector: str
    industry: str
    price: float          # where the synthetic chart ends
    shares_m: float       # shares outstanding, millions
    ps: float             # price / sales
    margin: float         # net margin
    growth: float         # revenue growth
    beta: float
    summary: str
    seed: str = ""        # changes the shape of the synthetic chart


COMPANIES: list[Company] = [
    Company("NVRA", "Northvale Semiconductors Inc.", "Technology", "Semiconductors", 142.30, 2400, 9.5, 0.26, 0.31, 1.45,
            "Northvale designs fictional processors for imaginary data centres. It does not exist; this text, its "
            "numbers and its people are invented for the SN Desk demo.", "a"),
    Company("HLCN", "Halcyon Cloud Systems Inc.", "Technology", "Software - Infrastructure", 318.40, 700, 11.2, 0.31, 0.16, 1.05,
            "Halcyon sells invented cloud software. All figures are made up for the demo.", "b"),
    Company("QNTX", "Quantix Networks Corp.", "Technology", "Communication Equipment", 87.15, 520, 4.1, 0.14, 0.07, 1.20,
            "Quantix makes fictional network switches for a fictional world.", "c"),
    Company("ZELV", "Zelverton Biotherapeutics Inc.", "Healthcare", "Biotechnology", 46.80, 310, 6.8, -0.08, 0.22, 1.60,
            "Zelverton is an invented clinical-stage biotech. Nothing here is real.", "d"),
    Company("MDHL", "Meadowlark Health Group", "Healthcare", "Healthcare Plans", 212.60, 260, 0.9, 0.04, 0.09, 0.62,
            "Meadowlark is an imaginary health insurer used only to fill the demo screens.", "e"),
    Company("BLWK", "Bluewater Kinetics Corp.", "Industrials", "Aerospace & Defense", 176.20, 410, 2.1, 0.09, 0.06, 0.88,
            "Bluewater builds invented flying machines for an invented customer.", "f"),
    Company("TRFX", "Trafalgar Freight Lines", "Industrials", "Trucking", 64.35, 190, 1.0, 0.05, 0.02, 1.10,
            "Trafalgar moves invented freight along invented highways.", "g"),
    Company("AVLN", "Avalon Ridge Energy Co.", "Energy", "Oil & Gas E&P", 58.90, 880, 1.7, 0.12, 0.03, 1.00,
            "Avalon Ridge drills imaginary wells. The reserves, like the company, do not exist.", "h"),
    Company("CRSB", "Crestbridge Financial Group", "Financials", "Banks - Regional", 71.45, 640, 2.6, 0.23, 0.05, 1.15,
            "Crestbridge is an invented regional bank.", "i"),
    Company("LMNR", "Lumenar Retail Holdings", "Consumer Cyclical", "Specialty Retail", 39.70, 330, 0.8, 0.04, 0.03, 1.30,
            "Lumenar runs invented shops selling invented lamps.", "j"),
    Company("GRVY", "Grovely Foods Inc.", "Consumer Defensive", "Packaged Foods", 54.20, 450, 1.4, 0.08, 0.02, 0.45,
            "Grovely makes imaginary breakfast cereal.", "k"),
    Company("VTRN", "Vantern Utilities Corp.", "Utilities", "Utilities - Regulated Electric", 83.10, 360, 2.3, 0.11, 0.03, 0.40,
            "Vantern is an invented power company.", "l"),
    Company("ORBQ", "Orbital Quarry Materials", "Basic Materials", "Specialty Chemicals", 121.55, 150, 2.8, 0.13, 0.04, 1.05,
            "Orbital Quarry mixes invented chemicals.", "m"),
    Company("KYTE", "Kyteline Media Group", "Communication Services", "Entertainment", 28.40, 900, 1.9, 0.06, 0.04, 1.25,
            "Kyteline streams imaginary television.", "n"),
    Company("PXLR", "Pixelrun Interactive", "Communication Services", "Electronic Gaming & Multimedia", 96.00, 270, 5.2, 0.17, 0.12, 1.35,
            "Pixelrun publishes invented video games.", "o"),
    Company("WSTR", "Westerly Properties Trust", "Real Estate", "REIT - Diversified", 47.35, 500, 5.9, 0.19, 0.03, 0.85,
            "Westerly owns invented buildings in invented cities.", "p"),
]
BY_TICKER = {c.ticker: c for c in COMPANIES}
TICKERS = [c.ticker for c in COMPANIES]
MAIN = "NVRA"
WATCHLIST = ["NVRA", "HLCN", "QNTX", "ZELV", "BLWK", "CRSB", "KYTE", "WSTR"]

# --------------------------------------------------------------------------------- market overview
INDICES = {"^DM500": "Demo Large Cap 500", "^DMTECH": "Demo Tech Composite", "^DM30": "Demo Industrials 30",
           "^DMSMALL": "Demo Small Cap 2000", "^DMVOL": "Demo Volatility", "^DMNORD": "Nordland All-Share",
           "^DMATL": "Atlantis 100", "^DMMER": "Meridia 40", "^DMPAC": "Pacifica 225", "^DMGOLD": "Goldcoast 50",
           "^DMAND": "Andesia Composite", "^DMSAH": "Sahelia 30"}
SECTORS = {"DMTC": "Technology", "DMCM": "Communication", "DMCD": "Cons. Discretionary", "DMCS": "Cons. Staples",
           "DMFN": "Financials", "DMHC": "Health Care", "DMIN": "Industrials", "DMEN": "Energy",
           "DMMT": "Materials", "DMUT": "Utilities", "DMRE": "Real Estate"}
FX = {"DMDXY": "Demo Dollar Index", "ALRUSD=X": "ALR/USD", "BXNUSD=X": "BXN/USD", "USDCRV=X": "USD/CRV",
      "USDDLN=X": "USD/DLN", "ESKUSD=X": "ESK/USD", "USDFJR=X": "USD/FJR", "USDGLD=X": "USD/GLD",
      "ALRBXN=X": "ALR/BXN", "ALRESK=X": "ALR/ESK"}
COMMODITIES = {"DMCLA=F": "Crude Oil A", "DMCLB=F": "Crude Oil B", "DMNG=F": "Natural Gas", "DMRB=F": "Gasoline",
               "DMGC=F": "Gold", "DMSI=F": "Silver", "DMPL=F": "Platinum", "DMHG=F": "Copper", "DMZC=F": "Corn",
               "DMZW=F": "Wheat", "DMZS=F": "Soybeans"}
FUTURES = {"DMES=F": "Large Cap E-mini", "DMNQ=F": "Tech E-mini", "DMYM=F": "Industrials E-mini",
           "DMVX=F": "Volatility Futures"}
CRYPTO = {"ORB-USD": "Orbit", "LTC1-USD": "Lattice", "NMB-USD": "Nimbus", "QRZ-USD": "Quartz", "EMB-USD": "Ember",
          "FTH-USD": "Fathom", "GLN-USD": "Glint"}

# where each synthetic series should end (arbitrary numbers, not real levels)
ANCHORS = {c.ticker: c.price for c in COMPANIES} | {
    "^DM500": 4310.0, "^DMTECH": 13120.0, "^DM30": 33250.0, "^DMSMALL": 1795.0, "^DMVOL": 17.4, "^DMNORD": 1530.0,
    "^DMATL": 7020.0, "^DMMER": 6105.0, "^DMPAC": 28440.0, "^DMGOLD": 3210.0, "^DMAND": 108250.0, "^DMSAH": 2260.0,
    "DMTC": 178.0, "DMCM": 71.5, "DMCD": 164.0, "DMCS": 69.0, "DMFN": 36.5, "DMHC": 132.0, "DMIN": 104.0,
    "DMEN": 83.0, "DMMT": 77.5, "DMUT": 65.0, "DMRE": 38.5,
    "DMDXY": 101.4, "ALRUSD=X": 1.12, "BXNUSD=X": 1.27, "USDCRV=X": 143.5, "USDDLN=X": 0.91, "ESKUSD=X": 0.66,
    "USDFJR=X": 7.45, "USDGLD=X": 10.2, "ALRBXN=X": 0.88, "ALRESK=X": 6.1,
    "DMCLA=F": 74.2, "DMCLB=F": 78.9, "DMNG=F": 2.85, "DMRB=F": 2.31, "DMGC=F": 1960.0, "DMSI=F": 23.4,
    "DMPL=F": 1010.0, "DMHG=F": 3.92, "DMZC=F": 512.0, "DMZW=F": 641.0, "DMZS=F": 1325.0,
    "DMES=F": 4325.0, "DMNQ=F": 13200.0, "DMYM=F": 33300.0, "DMVX=F": 17.9,
    "ORB-USD": 41250.0, "LTC1-USD": 2480.0, "NMB-USD": 118.0, "QRZ-USD": 0.54, "EMB-USD": 295.0, "FTH-USD": 0.083,
    "GLN-USD": 0.41,
}

# --------------------------------------------------------------------------------- invented people & firms
FIRST = ["Tamsin", "Corwin", "Imani", "Leif", "Odalys", "Bram", "Ines", "Joaquin", "Nadia", "Teodor", "Saoirse", "Emeka",
         "Linnea", "Rafferty", "Mireille", "Casimir", "Yara", "Dario", "Hollis", "Anneke", "Lucan", "Priya", "Soren",
         "Marisol", "Ignatius", "Winnie", "Tobias", "Adaeze", "Fenwick", "Calla"]
LAST = ["Ashgrove", "Brindlewood", "Corvane", "Dunhallow", "Everly-Voss", "Fennimore", "Galbraith-Lund", "Harrowgate",
        "Iverbrook", "Kestrelmoor", "Lowenvale", "Marrowby", "Nightingale-Roe", "Oakhurst", "Pennywhistle", "Quillfeather",
        "Ravensdale", "Stonebridge", "Thistlewood", "Underhill-Ngata", "Vandermeer-Okoye", "Whitlock-Hart", "Yarrowby",
        "Zimmerlane", "Abernethy-Sol", "Blackwater-Ito", "Cranmoor", "Dellacroix-Mbeki", "Eastwick", "Foxcombe"]

FUNDS = {
    "HARBORLIGHT": ("Harborlight Capital Partners (DEMO)", "9100000001"),
    "SILVERPINE": ("Silverpine Asset Management (DEMO)", "9100000002"),
    "GREYSTONE": ("Greystone Family Office (DEMO)", "9100000003"),
    "OAKMERE": ("Oakmere Value Fund (DEMO)", "9100000004"),
    "TALLSHIP": ("Tallship Global Macro (DEMO)", "9100000005"),
    "REDWILLOW": ("Red Willow Investors (DEMO)", "9100000006"),
}
FIRMS = ["Meridian Research", "Kestrel Securities", "Lindgren & Cole", "Harbor Point Capital", "Northgate Partners",
         "Bluebell Analytics", "Stonehaven Equity Research", "Corvus Markets"]
NEWS_SOURCES = ["Demo Wire", "Example Newswire", "Imaginary Times", "Placeholder Post", "Fictional Financial"]
CONGRESS_MEMBERS = [("House", "Rep. Alder Fenwick-Lowe"), ("House", "Rep. Marisol Quillby"), ("Senate", "Sen. Tobias Harrowgate-Nye"),
                    ("Senate", "Sen. Winnie Oakhurst-Bell"), ("House", "Rep. Casimir Dunhallow")]

# which random 'shape' each synthetic series uses (picked so the demo charts look reasonable)
SALTS = {
    "NVRA": "n71", "HLCN": "s19", "QNTX": "s2", "ZELV": "s62", "MDHL": "s28", "BLWK": "s27", "TRFX": "s7",
    "AVLN": "s24", "CRSB": "s1", "LMNR": "s28", "GRVY": "s44", "VTRN": "s74", "ORBQ": "s3", "KYTE": "s12",
    "PXLR": "s63", "WSTR": "s27", "^DM500": "s15", "^DMTECH": "s68", "^DM30": "s50", "^DMSMALL": "s15",
    "^DMVOL": "s71", "^DMNORD": "s47", "^DMATL": "s34", "^DMMER": "s75", "^DMPAC": "s29", "^DMGOLD": "s52",
    "^DMAND": "s61", "^DMSAH": "s35", "DMTC": "s72", "DMCM": "s3", "DMCD": "s32", "DMCS": "s27", "DMFN": "s26",
    "DMHC": "s64", "DMIN": "s48", "DMEN": "s68", "DMMT": "s63", "DMUT": "s62", "DMRE": "s20", "DMDXY": "s73",
    "ALRUSD=X": "s54", "BXNUSD=X": "s56", "USDCRV=X": "s74", "USDDLN=X": "s57", "ESKUSD=X": "s60", "USDFJR=X": "s46",
    "USDGLD=X": "s76", "ALRBXN=X": "s67", "ALRESK=X": "s28", "DMCLA=F": "s31", "DMCLB=F": "s18", "DMNG=F": "s29",
    "DMRB=F": "s16", "DMGC=F": "s73", "DMSI=F": "s70", "DMPL=F": "s1", "DMHG=F": "s47", "DMZC=F": "s22",
    "DMZW=F": "s32", "DMZS=F": "s62", "DMES=F": "s32", "DMNQ=F": "s15", "DMYM=F": "s22", "DMVX=F": "s28",
    "ORB-USD": "s60", "LTC1-USD": "s4", "NMB-USD": "s2", "QRZ-USD": "s61", "EMB-USD": "s23", "FTH-USD": "s31",
    "GLN-USD": "s38",
}
