import sqlite3

DB_PATH = "wallet.db"


def get_connection(db_path):
    # isolation_level=None: sqlite3 won't open transactions on its own,
    # so our explicit BEGIN / COMMIT / ROLLBACK are the only ones.
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    # SQLite ignores REFERENCES unless this is switched on per connection.
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path):
    conn = get_connection(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id      INTEGER PRIMARY KEY,
            name    TEXT NOT NULL,
            type    TEXT NOT NULL CHECK (type IN ('user', 'merchant')),
            balance INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0)
        )
    """)
    # amount is signed paise: + credit, - debit.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ledger (
            id              INTEGER PRIMARY KEY,
            txn_id          TEXT NOT NULL,
            user_id         INTEGER NOT NULL REFERENCES users(id),
            amount          INTEGER NOT NULL,
            kind            TEXT NOT NULL CHECK (kind IN ('topup', 'transfer', 'payment')),
            counterparty_id INTEGER,
            created_at      TEXT NOT NULL
        )
    """)
    # History reads by user_id; without this it scans the whole ledger.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_user ON ledger(user_id)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS idempotency (
            key        TEXT PRIMARY KEY,
            response   TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.close()
