"""Point-in-time headline values from ALFRED vintages.

For each reference period P the release is the first vintage in which P has a value.
At that moment NEWSINTEL records:
- the actual: the headline computed only from values published that day;
- the previous: the prior period's headline as it was known the day before;
- later revisions of P's headline, each as a separate row with its vintage date.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from newsintel.calendar.catalogue import (
    DIFF,
    LAG_TOLERANCE_DAYS,
    LEVEL,
    PCT_CHANGE,
    YOY_PCT,
    EventDef,
)
from newsintel.providers.fred import VintageObservation
from newsintel.timeutil import to_utc_iso

EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Revision:
    vintage_date: str
    value: float | None


@dataclass(frozen=True)
class ReleaseRecord:
    period: str                  # observation date, YYYY-MM-DD
    release_date: str            # first vintage date (US Eastern calendar date)
    scheduled_at_utc: str | None
    time_source: str
    actual: float | None
    previous: float | None
    revisions: tuple[Revision, ...]


class VintageTable:
    def __init__(self, vintages: list[VintageObservation]) -> None:
        self._by_date: dict[str, list[VintageObservation]] = defaultdict(list)
        for v in vintages:
            self._by_date[v.date].append(v)
        for rows in self._by_date.values():
            rows.sort(key=lambda r: r.realtime_start)
        self.dates = sorted(self._by_date)

    def as_of(self, obs_date: str, day: str) -> float | None:
        for v in self._by_date.get(obs_date, ()):
            if v.realtime_start <= day <= v.realtime_end:
                return v.value
        return None

    def first_release(self, obs_date: str) -> str | None:
        for v in self._by_date.get(obs_date, ()):
            if v.value is not None:
                return v.realtime_start
        return None

    def vintage_days(self, obs_date: str) -> list[str]:
        return [v.realtime_start for v in self._by_date.get(obs_date, ())]


def _previous_date(dates: list[str], obs_date: str) -> str | None:
    i = dates.index(obs_date)
    return dates[i - 1] if i > 0 else None


def _year_earlier(obs_date: str) -> str:
    d = date.fromisoformat(obs_date)
    return d.replace(year=d.year - 1).isoformat()


def headline(defn: EventDef, table: VintageTable, obs_date: str, day: str) -> float | None:
    """The headline value for ``obs_date`` using only values published on ``day``."""
    value = table.as_of(obs_date, day)
    if value is None:
        return None
    if defn.transform == LEVEL:
        result = value / defn.scale
    elif defn.transform in (DIFF, PCT_CHANGE):
        prev_date = _previous_date(table.dates, obs_date)
        prev = table.as_of(prev_date, day) if prev_date else None
        if prev is None:
            return None
        if defn.transform == DIFF:
            result = (value - prev) / defn.scale
        else:
            if prev == 0:
                return None
            result = (value / prev - 1.0) * 100.0
    elif defn.transform == YOY_PCT:
        base = table.as_of(_year_earlier(obs_date), day)
        if base is None or base == 0:
            return None
        result = (value / base - 1.0) * 100.0
    else:
        raise ValueError(f"unknown transform {defn.transform}")
    return round(result, defn.decimals)


def scheduled_utc(defn: EventDef, obs_date: str, release_date: str) -> tuple[str | None, str]:
    """Combine the release date with the standard release time, if the date is plausible."""
    if defn.release_time_et is None:
        return None, "release time varies"
    lag = (date.fromisoformat(release_date) - date.fromisoformat(obs_date)).days
    if defn.lag_days is not None:
        low, high = defn.lag_days
        if not low <= lag <= high + LAG_TOLERANCE_DAYS:
            return None, f"vintage date {release_date} outside expected release window"
    if date.fromisoformat(release_date).weekday() >= 5:
        return None, f"vintage date {release_date} falls on a weekend"
    hh, mm = (int(x) for x in defn.release_time_et.split(":"))
    d = date.fromisoformat(release_date)
    local = datetime(d.year, d.month, d.day, hh, mm, tzinfo=EASTERN)
    return to_utc_iso(local), "ALFRED first-vintage date + agency standard release time (ET)"


def derive_releases(defn: EventDef, vintages: list[VintageObservation],
                    since: str) -> list[ReleaseRecord]:
    table = VintageTable(vintages)
    records = []
    for obs_date in table.dates:
        release = table.first_release(obs_date)
        if release is None or release < since:
            continue
        actual = headline(defn, table, obs_date, release)
        prev_date = _previous_date(table.dates, obs_date)
        day_before = (date.fromisoformat(release) - timedelta(days=1)).isoformat()
        previous = headline(defn, table, prev_date, day_before) if prev_date else None
        revisions: list[Revision] = []
        last = actual
        later_days = sorted({d for d in table.vintage_days(obs_date) if d > release}
                            | ({d for d in table.vintage_days(prev_date) if d > release}
                               if prev_date else set()))
        for day in later_days:
            value = headline(defn, table, obs_date, day)
            if value is not None and value != last:
                revisions.append(Revision(day, value))
                last = value
        when, source = scheduled_utc(defn, obs_date, release)
        records.append(ReleaseRecord(obs_date, release, when, source, actual, previous,
                                     tuple(revisions)))
    return records
