"""Catalogue of US events NEWSINTEL tracks for XAUUSD.

Release times are the agencies' standard publication times in US Eastern time (for example
BLS publishes CPI and the Employment Situation at 8:30 ET). Each release date comes from
the data itself: the ALFRED vintage on which a value first appeared. A derived date
outside the expected window after the reference period is not trusted and the event is
stored with an unknown time.

Values derived from index levels (for example CPI m/m from the CPI index) can differ from
the agency's headline by +/-0.1 because FRED publishes rounded index levels.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# How a headline value is computed from the FRED series.
LEVEL = "level"              # the value itself
DIFF = "diff"                # change from previous period
# LEVEL and DIFF results are divided by EventDef.scale (e.g. persons -> thousands).
LAG_TOLERANCE_DAYS = 40
PCT_CHANGE = "pct_change"    # % change from previous period
YOY_PCT = "yoy_pct"          # % change from the same period one year earlier


@dataclass(frozen=True)
class EventDef:
    code: str
    name: str
    category: str               # inflation, employment, fed, growth, treasury, other
    importance: str             # low, medium, high
    unit: str
    release_time_et: str | None  # 'HH:MM' US Eastern, None when it varies
    fred_series: str | None = None
    transform: str = LEVEL
    scale: float = 1.0
    decimals: int = 1
    # Expected release window, in days after the start of the reference period. Dates up
    # to LAG_TOLERANCE_DAYS later are still accepted (for example releases delayed by a
    # government shutdown).
    lag_days: tuple[int, int] | None = None
    theory_sign: int | None = None   # gold reaction to a higher-than-expected print
    # Titles used by the weekly calendar export, and the factor converting its values
    # (after K/M/B expansion) into this event's unit.
    export_titles: tuple[str, ...] = field(default_factory=tuple)
    export_factor: float = 1.0
    # Expected magnitude of the latest raw FRED value; verified by the live tests.
    raw_range: tuple[float, float] | None = None


CATALOGUE: tuple[EventDef, ...] = (
    # ------------------------------------------------------------------ inflation
    EventDef("US_CPI_MOM", "CPI m/m", "inflation", "high", "%", "08:30", "CPIAUCSL",
             PCT_CHANGE, lag_days=(40, 50), theory_sign=-1, export_titles=("CPI m/m",),
             raw_range=(250, 450)),
    EventDef("US_CPI_YOY", "CPI y/y", "inflation", "high", "%", "08:30", "CPIAUCSL",
             YOY_PCT, lag_days=(40, 50), theory_sign=-1, export_titles=("CPI y/y",),
             raw_range=(250, 450)),
    EventDef("US_CORE_CPI_MOM", "Core CPI m/m", "inflation", "high", "%", "08:30", "CPILFESL",
             PCT_CHANGE, lag_days=(40, 50), theory_sign=-1, export_titles=("Core CPI m/m",),
             raw_range=(250, 450)),
    EventDef("US_PPI_MOM", "PPI m/m", "inflation", "medium", "%", "08:30", "PPIFIS",
             PCT_CHANGE, lag_days=(40, 52), theory_sign=-1, export_titles=("PPI m/m",),
             raw_range=(100, 250)),
    EventDef("US_CORE_PPI_MOM", "Core PPI m/m", "inflation", "medium", "%", "08:30", "PPICOR",
             PCT_CHANGE, lag_days=(40, 52), theory_sign=-1, export_titles=("Core PPI m/m",),
             raw_range=(100, 300)),
    EventDef("US_PCE_MOM", "PCE Price Index m/m", "inflation", "medium", "%", "08:30", "PCEPI",
             PCT_CHANGE, lag_days=(55, 75), theory_sign=-1,
             export_titles=("PCE Price Index m/m",), raw_range=(100, 200)),
    EventDef("US_CORE_PCE_MOM", "Core PCE Price Index m/m", "inflation", "high", "%", "08:30",
             "PCEPILFE", PCT_CHANGE, lag_days=(55, 75), theory_sign=-1,
             export_titles=("Core PCE Price Index m/m",), raw_range=(100, 200)),
    # ------------------------------------------------------------------ employment
    EventDef("US_NFP", "Non-Farm Payrolls", "employment", "high", "K", "08:30", "PAYEMS",
             DIFF, decimals=0, lag_days=(31, 45), theory_sign=-1,
             export_titles=("Non-Farm Employment Change",), export_factor=1e-3,
             raw_range=(140000, 180000)),
    EventDef("US_UNEMPLOYMENT", "Unemployment Rate", "employment", "high", "%", "08:30",
             "UNRATE", LEVEL, lag_days=(31, 45), theory_sign=1,
             export_titles=("Unemployment Rate",), raw_range=(2, 15)),
    EventDef("US_AHE_MOM", "Average Hourly Earnings m/m", "employment", "high", "%", "08:30",
             "CES0500000003", PCT_CHANGE, lag_days=(31, 45), theory_sign=-1,
             export_titles=("Average Hourly Earnings m/m",), raw_range=(25, 50)),
    EventDef("US_INITIAL_CLAIMS", "Initial Jobless Claims", "employment", "medium", "K",
             "08:30", "ICSA", LEVEL, scale=1e3, decimals=0, lag_days=(4, 7), theory_sign=1,
             export_titles=("Unemployment Claims",), export_factor=1e-3,
             raw_range=(100000, 1000000)),
    EventDef("US_CONTINUING_CLAIMS", "Continuing Jobless Claims", "employment", "low", "K",
             "08:30", "CCSA", LEVEL, scale=1e3, decimals=0, lag_days=(11, 14), theory_sign=1,
             raw_range=(1000000, 5000000)),
    EventDef("US_ADP", "ADP Employment Change", "employment", "medium", "K", "08:15",
             "ADPMNUSNERSA", DIFF, scale=1e3, decimals=0, lag_days=(29, 40), theory_sign=-1,
             export_titles=("ADP Non-Farm Employment Change",), export_factor=1e-3,
             raw_range=(100_000_000, 200_000_000)),
    EventDef("US_JOLTS", "JOLTS Job Openings", "employment", "medium", "K", "10:00", "JTSJOL",
             LEVEL, decimals=0, lag_days=(60, 75), theory_sign=-1,
             export_titles=("JOLTS Job Openings",), export_factor=1e-3,
             raw_range=(3000, 15000)),
    # ------------------------------------------------------------------ growth
    EventDef("US_GDP_QOQ", "GDP q/q (annualised)", "growth", "high", "%", "08:30",
             "A191RL1Q225SBEA", LEVEL, lag_days=(110, 125), theory_sign=-1,
             export_titles=("Advance GDP q/q",),
             raw_range=(-40, 40)),
    EventDef("US_RETAIL_SALES_MOM", "Retail Sales m/m", "growth", "high", "%", "08:30",
             "RSAFS", PCT_CHANGE, lag_days=(43, 50), theory_sign=-1,
             export_titles=("Retail Sales m/m",), raw_range=(400000, 1000000)),
    EventDef("US_DURABLE_GOODS_MOM", "Durable Goods Orders m/m", "growth", "medium", "%",
             "08:30", "DGORDER", PCT_CHANGE, lag_days=(53, 62), theory_sign=-1,
             export_titles=("Durable Goods Orders m/m",), raw_range=(150000, 450000)),
    EventDef("US_INDUSTRIAL_PRODUCTION_MOM", "Industrial Production m/m", "growth", "low", "%",
             "09:15", "INDPRO", PCT_CHANGE, lag_days=(44, 50), theory_sign=-1,
             export_titles=("Industrial Production m/m",), raw_range=(80, 130)),
    # Schedule and consensus from the weekly export only; actual values are licensed.
    EventDef("US_ISM_MANUFACTURING", "ISM Manufacturing PMI", "growth", "high", "index",
             "10:00", export_titles=("ISM Manufacturing PMI",), theory_sign=-1),
    EventDef("US_ISM_SERVICES", "ISM Services PMI", "growth", "high", "index", "10:00",
             export_titles=("ISM Services PMI",), theory_sign=-1),
    EventDef("US_CB_CONSUMER_CONFIDENCE", "CB Consumer Confidence", "growth", "medium",
             "index", "10:00", export_titles=("CB Consumer Confidence",), theory_sign=-1),
    EventDef("US_UMICH_SENTIMENT", "UoM Consumer Sentiment", "growth", "medium", "index",
             "10:00", export_titles=("Prelim UoM Consumer Sentiment",
                                     "Revised UoM Consumer Sentiment"), theory_sign=-1),
    # ------------------------------------------------------------------ Federal Reserve
    EventDef("US_FOMC_RATE", "FOMC Rate Decision (upper bound)", "fed", "high", "%", "14:00",
             "DFEDTARU", LEVEL, decimals=2, theory_sign=-1,
             export_titles=("Federal Funds Rate",), raw_range=(0, 10)),
    EventDef("US_FOMC_MINUTES", "FOMC Meeting Minutes", "fed", "high", "text", "14:00",
             export_titles=("FOMC Meeting Minutes",)),
    EventDef("US_FED_CHAIR_SPEECH", "Fed Chair Powell speaks", "fed", "high", "text", None,
             export_titles=("Fed Chair Powell Speaks", "Fed Chair Powell Testifies")),
    EventDef("US_FED_SPEECH", "Federal Reserve speech", "fed", "medium", "text", None),
    # ------------------------------------------------------------------ Treasury
    EventDef("US_AUCTION_2Y", "2-Year Note Auction", "treasury", "low", "%", "13:00",
             decimals=3, export_titles=("2-y Note Auction",)),
    EventDef("US_AUCTION_10Y", "10-Year Note Auction", "treasury", "medium", "%", "13:00",
             decimals=3, export_titles=("10-y Note Auction",)),
    EventDef("US_AUCTION_30Y", "30-Year Bond Auction", "treasury", "medium", "%", "13:00",
             decimals=3, export_titles=("30-y Bond Auction",)),
)

BY_CODE = {e.code: e for e in CATALOGUE}
AUCTION_TERMS = {"2-Year": "US_AUCTION_2Y", "10-Year": "US_AUCTION_10Y",
                 "30-Year": "US_AUCTION_30Y"}


def by_export_title(title: str) -> EventDef | None:
    for e in CATALOGUE:
        if title in e.export_titles:
            return e
    return None
