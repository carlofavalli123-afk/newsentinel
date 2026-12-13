"""The startup synchronisation pipeline: which units run, in which order."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from newsintel.calendar import importers
from newsintel.calendar.catalogue import CATALOGUE
from newsintel.calendar.store import EXTENDED_START, ensure_reference_data, provider_id
from newsintel.config.settings import Settings
from newsintel.db.backup import create_backup
from newsintel.db.integrity import check_integrity
from newsintel.market import store as market_store
from newsintel.providers import dukascopy, fed, ffexport, fred, treasury
from newsintel.providers.base import ProviderUnavailable
from newsintel.sync.engine import SyncUnit, UnitContext, get_checkpoint, set_checkpoint


@dataclass
class Clients:
    fred: fred.FredClient
    treasury: treasury.TreasuryClient
    fed: fed.FedClient
    weekly: ffexport.WeeklyExportClient
    dukascopy: dukascopy.DukascopyClient

    @classmethod
    def create(cls, settings: Settings) -> Clients:
        return cls(
            fred=fred.FredClient(settings.api_key("fred"), fred.make_http()),
            treasury=treasury.TreasuryClient(treasury.make_http()),
            fed=fed.FedClient(fed.make_http()),
            weekly=ffexport.WeeklyExportClient(ffexport.make_http()),
            dukascopy=dukascopy.DukascopyClient(dukascopy.make_http()),
        )

    def close(self) -> None:
        for client in (self.fred, self.treasury, self.fed, self.weekly, self.dukascopy):
            client.http.close()


def _one(_: sqlite3.Connection) -> int:
    return 1


def _yesterday() -> date:
    return datetime.now(UTC).date() - timedelta(days=1)


def database_unit(settings: Settings) -> SyncUnit:
    def run(ctx: UnitContext) -> str:
        report = check_integrity(ctx.conn)
        if not report.ok:
            raise RuntimeError("; ".join(report.problems[:3]))
        path = create_backup(ctx.conn, settings.backup_dir, settings.backup_keep)
        ctx.step()
        return f"integrity ok, backup {path.name}"

    return SyncUnit("database", "Controllo del database...", _one, run, optional=False)


def economic_units(clients: Clients, since: str) -> list[SyncUnit]:
    units = []
    names = {e.fred_series: e.name for e in reversed(CATALOGUE) if e.fred_series}
    for series, defs in importers.economic_series_defs().items():
        def run(ctx: UnitContext, series=series, defs=defs) -> str:
            stats = importers.import_economic_series(ctx.conn, clients.fred, series, defs, since)
            ctx.step()
            return str(stats)

        units.append(SyncUnit(f"calendar:{series}",
                              f"Sincronizzando il calendario economico ({names[series]})...",
                              _one, run))
    return units


def simple_unit(name: str, label: str, fn) -> SyncUnit:
    def run(ctx: UnitContext) -> str:
        result = fn(ctx.conn)
        ctx.step()
        return str(result)

    return SyncUnit(name, label, _one, run)


def price_unit(clients: Clients, symbol: str, label: str, since: str) -> SyncUnit:
    spec = dukascopy.INSTRUMENTS[symbol]
    dataset = f"bars:{spec.display_symbol}:1m"

    def first_missing(conn: sqlite3.Connection) -> date:
        prov = provider_id(conn, "dukascopy")
        covered = get_checkpoint(conn, prov, dataset)
        start = max(date.fromisoformat(since), spec.first_day)
        if covered:
            start = max(start, date.fromisoformat(covered[:10]) + timedelta(days=1))
        return start

    def plan(conn: sqlite3.Connection) -> int:
        return max(0, (_yesterday() - first_missing(conn)).days + 1)

    def run(ctx: UnitContext) -> str:
        conn = ctx.conn
        prov = provider_id(conn, "dukascopy")
        instrument = market_store.instrument_id(conn, "dukascopy", spec.display_symbol)
        day, end, inserted, days = first_missing(conn), _yesterday(), 0, 0
        while day <= end:
            ctx.check_cancelled()
            candles = clients.dukascopy.minute_candles(symbol, day)
            conn.execute("BEGIN IMMEDIATE")
            try:
                inserted += market_store.insert_candles(conn, instrument, "1m", candles)
                set_checkpoint(conn, prov, dataset, f"{day.isoformat()}T23:59:59Z")
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            days += 1
            ctx.step()
            day += timedelta(days=1)
        return f"{days} days, {inserted} new 1-minute bars"

    return SyncUnit(f"prices:{symbol}", label, plan, run)


def yields_unit(clients: Clients, since: str) -> SyncUnit:
    def run(ctx: UnitContext) -> str:
        conn = ctx.conn
        inserted = 0
        for series in market_store.YIELD_SERIES:
            obs = clients.fred.graph_csv(series)
            instrument = market_store.instrument_id(conn, "fred", series)
            values = [(o.date, o.value) for o in obs if o.date >= since and o.value is not None]
            conn.execute("BEGIN IMMEDIATE")
            try:
                inserted += market_store.insert_daily_values(conn, instrument, values)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        ctx.step()
        return f"{inserted} new daily yield values"

    return SyncUnit("yields", "Aggiornando i rendimenti dei Treasury (2Y, 10Y)...", _one, run)


def prepare_database(conn: sqlite3.Connection) -> None:
    """Register providers, event types and instruments (idempotent)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        ensure_reference_data(conn)
        market_store.ensure_instruments(conn)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def missing_key_unit(name: str, label: str, provider: str) -> SyncUnit:
    def run(ctx: UnitContext) -> str:
        raise ProviderUnavailable(
            f"{provider}: no free API key configured, see docs/CONFIGURATION.md")

    return SyncUnit(name, label, _one, run)


def build_startup_units(settings: Settings, clients: Clients,
                        since: str = EXTENDED_START,
                        include_database: bool = True) -> list[SyncUnit]:
    """Units of a synchronisation. ``include_database`` adds the integrity check and backup
    (done at startup; the periodic in-app refresh skips it)."""
    units = [database_unit(settings)] if include_database else []
    if clients.fred.api_key:
        units += economic_units(clients, since)
    else:
        units.append(missing_key_unit("calendar:economic",
                                      "Sincronizzando il calendario economico...", "fred"))
    if clients.fred.api_key:
        units.append(simple_unit("calendar:fomc", "Sincronizzando le decisioni FOMC...",
                                 lambda c: importers.import_fomc(c, clients.fred, since)))
    units.append(simple_unit("calendar:auctions", "Sincronizzando le aste dei Treasury...",
                             lambda c: importers.import_auctions(c, clients.treasury, since)))
    units.append(simple_unit("calendar:fed", "Sincronizzando discorsi e verbali della Fed...",
                             lambda c: importers.import_fed_feeds(c, clients.fed)))
    units.append(simple_unit("consensus", "Acquisizione delle previsioni della settimana...",
                             lambda c: importers.capture_weekly_consensus(c, clients.weekly)))
    units.append(yields_unit(clients, since))
    units.append(price_unit(clients, "XAUUSD", "Aggiornando i dati XAUUSD...", since))
    units.append(price_unit(clients, "DOLLARIDXUSD", "Aggiornando i dati del dollaro (DXY)...",
                            since))
    units.append(price_unit(clients, "IEFUSUSD", "Aggiornando i dati dei Treasury (IEF)...",
                            since))
    units.append(reactions_unit())
    units.append(evaluation_unit())
    units.append(retraining_unit())
    units.append(performance_unit())
    units.append(predictions_unit())
    return units


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def evaluation_unit() -> SyncUnit:
    from newsintel.learning.evaluation import evaluate_pending

    def run(ctx: UnitContext) -> str:
        done = evaluate_pending(ctx.conn)
        ctx.step()
        return f"{len(done)} predictions evaluated"

    return SyncUnit("evaluation", "Valutando le previsioni precedenti...", _one, run)


def retraining_unit() -> SyncUnit:
    from newsintel.learning import registry, retrain

    def plan(conn: sqlite3.Connection) -> int:
        active = registry.ensure_baseline(conn)
        return 1 + len(retrain.candidates_for(active))

    def run(ctx: UnitContext) -> str:
        result = retrain.assess(ctx.conn, _now(), on_step=ctx.step,
                               check_cancelled=ctx.check_cancelled)
        if not result.ran:
            return f"no retraining: {result.reason}"
        if result.promoted:
            return f"new active model {result.promoted} ({result.reason})"
        return f"active model kept; {len(result.comparisons)} candidates rejected"

    return SyncUnit("retraining", "Aggiornando le statistiche dei modelli...", plan, run)


def performance_unit() -> SyncUnit:
    from newsintel.learning.performance import refresh_live_snapshot

    def run(ctx: UnitContext) -> str:
        report = refresh_live_snapshot(ctx.conn)
        ctx.step()
        overall = report["overall"]
        if not overall["n"]:
            return "no evaluated predictions yet"
        acc = overall["accuracy"]
        return f"{overall['n']} evaluated forecasts, accuracy {acc:.1%}"

    return SyncUnit("performance", "Verificando le prestazioni predittive...", _one, run)


def predictions_unit() -> SyncUnit:
    from newsintel.learning import registry
    from newsintel.learning.performance import horizon_performance
    from newsintel.predict.engine import generate_predictions

    def run(ctx: UnitContext) -> str:
        active = registry.ensure_baseline(ctx.conn)
        result = generate_predictions(ctx.conn, _now(),
                                      horizon_performance(ctx.conn, active.id))
        ctx.step()
        return (f"{len(result.created)} new predictions, {len(result.material_changes)} "
                f"material changes, {result.unchanged} unchanged")

    return SyncUnit("predictions", "Generando le previsioni pre-notizia...", _one, run)


def reactions_unit() -> SyncUnit:
    from newsintel.stats.reactions import compute_pending_reactions, pending_reaction_count

    def run(ctx: UnitContext) -> str:
        done = compute_pending_reactions(ctx.conn, on_event=ctx.step)
        return f"{done} events measured"

    return SyncUnit("reactions", "Analizzando gli ultimi eventi economici...",
                    pending_reaction_count, run)
