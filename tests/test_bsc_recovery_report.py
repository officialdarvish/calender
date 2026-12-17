import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from masi import bsc_recovery_report as report, crypto_store, orders, maintenance


class BscRecoveryReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive, self.reference = self.root / "archive.sqlite3", self.root / "reference.sqlite3"
        self.order = "private-order"
        self.address = "0x" + "ab" * 20
        self.tx = "0x" + "de" * 32
        for path in (self.archive, self.reference):
            with sqlite3.connect(path) as db:
                db.executescript(orders.DDL + crypto_store.DDL)
                db.execute("INSERT INTO bsc_pool VALUES(?,1,1,NULL,0)", (self.address,))
                db.execute("INSERT INTO class_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (self.order, "private-student", "token", "fp", 1, 2, "USD", "50",
                            "UTC", "en", "held", "pending"))

    def fingerprints(self):
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.iterdir()}

    def test_reads_differences_without_writes_or_identifiers(self):
        with sqlite3.connect(self.reference) as db:
            db.execute("UPDATE class_orders SET state='confirmed', payment_state='paid'")
            db.execute("UPDATE bsc_pool SET order_id=?", (self.order,))
            db.execute("INSERT INTO crypto_invoices(order_id,network,revision,destination,contract,decimals,units,created,nonce)"
                       " VALUES(?,'bsc',1,?,'contract',18,'50',1,'nonce')", (self.order, self.address))
            db.execute("INSERT INTO bsc_dedicated(order_id,address,deadline,cursor) VALUES(?,?,2,20)",
                       (self.order, self.address))
            db.execute("INSERT INTO crypto_transfers VALUES('bsc',?,0,?,'50','sender',2)", (self.tx, self.order))
            db.execute("INSERT INTO bsc_final_events VALUES(?,0,?,'contract','50',2,'confirmed')", (self.tx, self.order))
        before = self.fingerprints()
        comparison = report.compare(self.archive, self.reference)
        self.assertEqual(self.fingerprints(), before)
        self.assertEqual(comparison["reference"]["paid_orders"], 1)
        self.assertEqual(comparison["differences"]["pool"]["different"], 1)
        self.assertEqual(comparison["differences"]["dedicated"]["only_reference"], 1)
        self.assertEqual(comparison["differences"]["settled_transfers"]["only_reference"], 1)
        self.assertEqual(comparison["differences"]["final_events"]["only_reference"], 1)
        for secret in (self.address, self.order, self.tx, "private-student"):
            self.assertNotIn(secret, json.dumps(comparison))
        self.assertFalse(comparison["restore_authorized"])
        self.assertFalse(comparison["address_reuse_authorized"])

    def test_even_matching_comparison_does_not_authorize_restore(self):
        before = self.fingerprints()
        result = subprocess.run([sys.executable, "-m", "masi.bsc_recovery_report", "--archive-db", str(self.archive),
                                 "--reference-db", str(self.reference)], capture_output=True, check=True, text=True)
        comparison = json.loads(result.stdout)
        self.assertEqual(self.fingerprints(), before)
        self.assertTrue(all(not any(x.values()) for x in comparison["differences"].values()))
        self.assertFalse(comparison["restore_authorized"])

    def test_rejects_missing_corrupt_wal_or_same_inputs(self):
        with self.assertRaisesRegex(ValueError, "distinct snapshots"):
            report.compare(self.archive, self.archive)
        before = self.fingerprints()
        with self.assertRaisesRegex(ValueError, "regular"):
            report.compare(self.archive, self.root / "absent")
        self.assertEqual(self.fingerprints(), before)
        wal = self.reference.with_name(self.reference.name + "-wal")
        wal.touch()
        with self.assertRaisesRegex(ValueError, "sidecar"):
            report.compare(self.archive, self.reference)
        self.assertTrue(wal.exists())
        wal.unlink()
        self.reference.write_text("invalid SQLite file")
        with self.assertRaisesRegex(ValueError, "valid Masi SQLite"):
            report.compare(self.archive, self.reference)

    def test_restore_guard_remembers_related_evidence_when_pool_missing(self):
        test_path = self.root / "schedule.sqlite3"
        with sqlite3.connect(test_path) as db:
            db.executescript("CREATE TABLE bsc_final_events(txid TEXT); INSERT INTO bsc_final_events VALUES ('fixture');")
        with self.assertRaisesRegex(RuntimeError, "ledger present"):
            maintenance.check_bsc_restore_safety(self.root, "fixture")
