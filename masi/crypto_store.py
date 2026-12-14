"""Schema only. All invoice and transfer writes use the existing Schedule.write lock."""
DDL="""
CREATE TABLE IF NOT EXISTS crypto_config(
 network TEXT NOT NULL, revision INTEGER NOT NULL, enabled INTEGER NOT NULL,
 destination TEXT NOT NULL, contract TEXT NOT NULL, decimals INTEGER NOT NULL,
 actor INTEGER NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(network,revision));
CREATE TABLE IF NOT EXISTS crypto_invoices(
 order_id TEXT PRIMARY KEY REFERENCES class_orders(id), network TEXT NOT NULL,
 revision INTEGER NOT NULL, destination TEXT NOT NULL, contract TEXT NOT NULL,
 decimals INTEGER NOT NULL, units TEXT NOT NULL, created INTEGER NOT NULL,
 nonce TEXT NOT NULL, sender TEXT NOT NULL DEFAULT '', proved INTEGER,
 FOREIGN KEY(network,revision) REFERENCES crypto_config(network,revision));
CREATE TABLE IF NOT EXISTS crypto_checks(
 id INTEGER PRIMARY KEY, order_id TEXT NOT NULL REFERENCES crypto_invoices(order_id),
 txid TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'checking', reason TEXT NOT NULL DEFAULT '',
 evidence TEXT NOT NULL DEFAULT '{}', due INTEGER NOT NULL DEFAULT 0,
 checked INTEGER NOT NULL DEFAULT 0, decision TEXT NOT NULL DEFAULT '',
 actor INTEGER, decided INTEGER, UNIQUE(order_id,txid));
CREATE INDEX IF NOT EXISTS crypto_checks_due ON crypto_checks(state,due);
CREATE TABLE IF NOT EXISTS crypto_transfers(
 network TEXT NOT NULL, txid TEXT NOT NULL, event_index INTEGER NOT NULL,
 order_id TEXT NOT NULL REFERENCES crypto_invoices(order_id), units TEXT NOT NULL,
 sender TEXT NOT NULL, stamp INTEGER NOT NULL, PRIMARY KEY(network,txid,event_index));
CREATE TABLE IF NOT EXISTS crypto_receipts(
 order_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, fingerprint TEXT NOT NULL,
 lang TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
 attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL, stamp INTEGER NOT NULL,
 error TEXT NOT NULL DEFAULT '');
"""
