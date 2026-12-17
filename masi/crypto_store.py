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

DDL+="""
CREATE TABLE IF NOT EXISTS bsc_address_draft(
 id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
 addresses TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bsc_pool_settings(
 id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS bsc_pool(
 address TEXT PRIMARY KEY, actor INTEGER NOT NULL, added INTEGER NOT NULL,
 order_id TEXT UNIQUE REFERENCES class_orders(id), retired INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bsc_dedicated(
 order_id TEXT PRIMARY KEY REFERENCES crypto_invoices(order_id), address TEXT NOT NULL UNIQUE REFERENCES bsc_pool(address),
 deadline INTEGER NOT NULL, cursor INTEGER NOT NULL, last_scan INTEGER NOT NULL DEFAULT 0,
 seen_tx TEXT NOT NULL DEFAULT '', seen_index INTEGER, seen_block TEXT NOT NULL DEFAULT '',
 grace_until INTEGER NOT NULL DEFAULT 0, observed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bsc_monitor_health(
 id INTEGER PRIMARY KEY CHECK(id=1), stamp INTEGER NOT NULL, head INTEGER NOT NULL,
 finalized INTEGER NOT NULL, state TEXT NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bsc_final_events(
 txid TEXT NOT NULL, log_index INTEGER NOT NULL, order_id TEXT NOT NULL,
 contract TEXT NOT NULL, units TEXT NOT NULL, stamp INTEGER NOT NULL, reason TEXT NOT NULL,
 PRIMARY KEY(txid,log_index));
CREATE INDEX IF NOT EXISTS bsc_scan_order ON bsc_dedicated(last_scan);
CREATE TABLE IF NOT EXISTS bsc_pool_history(
 id INTEGER PRIMARY KEY, actor INTEGER NOT NULL, stamp INTEGER NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
"""

# Distinct from crypto_receipts, the existing paid-receipt email queue.
DDL += """
CREATE TABLE IF NOT EXISTS crypto_payment_evidence(
  order_id TEXT PRIMARY KEY REFERENCES crypto_invoices(order_id),
  mime TEXT NOT NULL, content BLOB NOT NULL, created INTEGER NOT NULL
);
"""


def evidence_metadata(db, order_id):
    row=db.execute('SELECT mime,length(content) AS size,created FROM crypto_payment_evidence WHERE order_id=?',
                   (order_id,)).fetchone()
    if not row:
        return None
    return {'url':'/api/orders/'+order_id+'/crypto/receipt/download',
            'type':row['mime'],'size':row['size'],'created':row['created']}
