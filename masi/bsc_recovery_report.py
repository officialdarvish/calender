"""Read-only comparison of two detached Masi schedule.sqlite3 snapshots.

This reports reconciliation work; a matching result never authorizes restore
or address reuse. It does not import app settings, connect to RPC, or write SQL.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

LIVE_PARENT = Path("/var/lib/masi-english")


def _stamp(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("snapshot must be a regular, non-symlink file")
    if any((side := path.with_name(path.name + suffix)).exists() or side.is_symlink()
           for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("SQLite sidecar found; use a detached, consistent SQLite backup")
    data = path.stat()
    if data.st_nlink != 1:
        raise ValueError("snapshot must not be a hard link")
    return data.st_dev, data.st_ino, data.st_size, data.st_mtime_ns


def _rows(db, table, selector, where=""):
    kind = db.execute("SELECT type FROM sqlite_master WHERE name=? COLLATE NOCASE", (table,)).fetchone()
    if kind is None:
        return []
    if kind != ("table",):
        raise ValueError("unexpected snapshot schema")
    return db.execute(f"SELECT {selector} FROM {table}{where}").fetchall()


def _keyed(rows, key_size=1):
    output = {}
    for row in rows:
        key = row[:key_size]
        if key in output:
            raise ValueError("duplicate identity in snapshot")
        output[key] = row[key_size:]
    return output


def _snapshot(path):
    before = _stamp(path)
    try:
        # Only safe on detached, static copies, after rejecting WAL/journal.
        # immutable avoids SQLite opening/creating any sidecar on these copies.
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("snapshot integrity check failed")
            if db.execute("SELECT type FROM sqlite_master WHERE name='class_orders'").fetchone() != ("table",):
                raise ValueError("snapshot does not have the Masi order schema")
            pool = _keyed(_rows(db, "bsc_pool", "lower(address), order_id, retired"))
            dedicated = _keyed(_rows(db, "bsc_dedicated", "order_id, lower(address)"))
            invoices = _keyed(_rows(db, "crypto_invoices", "order_id, lower(destination), lower(contract), units",
                                    " WHERE network='bsc'"))
            transfers = _keyed(_rows(db, "crypto_transfers", "lower(txid), event_index, order_id, units",
                                     " WHERE network='bsc'"), 2)
            events = _keyed(_rows(db, "bsc_final_events", "lower(txid), log_index, order_id, lower(contract), units, reason"), 2)
            orders = _keyed(_rows(db, "class_orders", "id, state, payment_state"))
    except sqlite3.Error:
        raise ValueError("cannot read snapshot as a valid Masi SQLite database") from None
    if before != _stamp(path):
        raise ValueError("snapshot changed during inspection")
    relevant = set(invoices) | set(dedicated) | {(order,) for order, _ in pool.values() if order is not None}
    relevant |= {(v[0],) for v in transfers.values()} | {(v[0],) for v in events.values()}
    order_states = {key: orders[key] for key in relevant if key in orders}
    missing_pool = sum((address,) not in pool for (address,) in dedicated.values())
    mismatched_allocations = sum(pool.get((address,), (None,))[0] != order
                                 for (order,), (address,) in dedicated.items())
    missing_invoice = sum(key not in invoices for key in dedicated)
    return {
        "data": {"pool": pool, "dedicated": dedicated, "bsc_invoices": invoices,
                 "settled_transfers": transfers, "final_events": events, "order_states": order_states},
        "counts": {"addresses": len(pool), "allocated": sum(v[0] is not None for v in pool.values()),
                   "retired": sum(v[1] == 1 for v in pool.values()), "paid_orders": sum(v[1] == "paid" for v in order_states.values()),
                   "orphan_order_references": len(relevant - set(order_states)), "missing_pool_for_invoice": missing_pool,
                   "mismatched_allocations": mismatched_allocations, "missing_invoice_for_dedicated": missing_invoice},
    }


def compare(archive, reference):
    archive, reference = Path(archive).absolute(), Path(reference).absolute()
    if any(p.resolve().is_relative_to(LIVE_PARENT.resolve()) for p in (archive, reference)):
        raise ValueError("provide copies outside the live data directory")
    if _stamp(archive)[:2] == _stamp(reference)[:2]:
        raise ValueError("provide two distinct snapshots")
    a, r = _snapshot(archive), _snapshot(reference)
    changes = {}
    for name in a["data"]:
        left, right = a["data"][name], r["data"][name]
        changes[name] = {
            "only_archive": len(set(left) - set(right)),
            "only_reference": len(set(right) - set(left)),
            "different": sum(left[k] != right[k] for k in set(left) & set(right)),
        }
    # Never output identifiers, student data, credentials or amounts.
    return {"mode": "offline_read_only", "restore_authorized": False, "address_reuse_authorized": False,
            "chain_checked": False, "archive": a["counts"], "reference": r["counts"], "differences": changes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-db", type=Path, required=True, help="detached SQLite snapshot from authenticated archive")
    parser.add_argument("--reference-db", type=Path, required=True, help="latest independent detached SQLite snapshot")
    args = parser.parse_args()
    try:
        report = compare(args.archive_db, args.reference_db)
    except (OSError, ValueError) as error:
        # OSError messages can contain private paths. Keep the report shareable.
        parser.exit(2, (str(error) if isinstance(error, ValueError) else "cannot read snapshot") + "\n")
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
