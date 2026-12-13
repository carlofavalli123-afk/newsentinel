"""Command-line entry point for database maintenance.

The desktop interface arrives in a later phase; these commands operate on the real local
database and are kept for support and troubleshooting.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from newsintel import __version__
from newsintel.config.settings import ensure_dirs, load_settings
from newsintel.db import apply_migrations, connect, current_version
from newsintel.db.backup import create_backup
from newsintel.db.export import EXPORTABLE_TABLES, export_csv, export_json
from newsintel.db.integrity import check_integrity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="newsintel", description="NEWSINTEL database tools")
    parser.add_argument("--version", action="version", version=f"NEWSINTEL {__version__}")
    parser.add_argument("--data-dir", type=Path, help="override the data folder")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="create or upgrade the local database")
    sub.add_parser("check", help="run integrity checks")
    sub.add_parser("backup", help="create a verified backup")
    sub.add_parser("sync", help="download missing data from all free sources")
    exp = sub.add_parser("export", help="export a table to CSV or JSON")
    exp.add_argument("table", choices=EXPORTABLE_TABLES)
    exp.add_argument("--format", choices=("csv", "json"), default="csv")
    exp.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    settings = load_settings(args.data_dir)
    ensure_dirs(settings)
    conn = connect(settings.database_path)
    try:
        applied = apply_migrations(conn)
        if args.command == "init-db":
            print(f"Database: {settings.database_path}")
            print(f"Schema version {current_version(conn)} (applied now: {applied or 'none'})")
        elif args.command == "check":
            report = check_integrity(conn)
            if report.ok:
                print("Integrity check passed.")
            else:
                print("Integrity check FAILED:")
                for problem in report.problems:
                    print(f"  - {problem}")
                return 1
        elif args.command == "backup":
            path = create_backup(conn, settings.backup_dir, settings.backup_keep)
            print(f"Backup written: {path}")
        elif args.command == "sync":
            return _sync(conn, settings)
        elif args.command == "export":
            out = args.out or settings.export_dir / f"{args.table}.{args.format}"
            writer = export_csv if args.format == "csv" else export_json
            count = writer(conn, args.table, out)
            print(f"Exported {count} rows to {out}")
    finally:
        conn.close()
    return 0


def _sync(conn, settings) -> int:
    from newsintel.sync.engine import SyncEngine, last_successful_sync
    from newsintel.sync.pipeline import Clients, build_startup_units, prepare_database

    prepare_database(conn)
    print(f"Last successful sync: {last_successful_sync(conn) or 'never'}")
    clients = Clients.create(settings)
    state = {"label": None}

    def show(p):
        if p.current_label and p.current_label != state["label"]:
            state["label"] = p.current_label
            print(f"[{p.fraction:6.1%}] {p.current_label}", flush=True)

    try:
        progress = SyncEngine(conn, build_startup_units(settings, clients), show).run()
    except KeyboardInterrupt:
        print("Interrupted; completed work is saved and will resume next time.")
        return 130
    finally:
        clients.close()
    print(f"Done: {len(progress.completed)} completed, {len(progress.failed)} failed "
          f"({progress.fraction:.0%} of planned work).")
    for label, reason in progress.failed:
        print(f"  FAILED {label} {reason}")
    return 0 if not progress.failed else 2


if __name__ == "__main__":
    sys.exit(main())
