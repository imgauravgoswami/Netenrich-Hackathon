import json
from datetime import datetime, timezone

import db


class InvalidRequest(Exception):
    pass


class NotFound(Exception):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat()


def _find_saved_result(conn, key):
    row = conn.execute("SELECT response FROM idempotency WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    return json.loads(row["response"])


def _save_result(conn, key, result):
    conn.execute(
        "INSERT INTO idempotency (key, response, created_at) VALUES (?, ?, ?)",
        (key, json.dumps(result), _now()),
    )


def _get_user(conn, user_id):
    row = conn.execute("SELECT id, type, balance FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise NotFound(f"user {user_id} not found")
    return row


def _rollback_if_open(conn):
    # If BEGIN itself failed there is nothing to roll back.
    if conn.in_transaction:
        conn.execute("ROLLBACK")


def create_user(name, user_type):
    if not name:
        raise InvalidRequest("name is required")
    if user_type not in ("user", "merchant"):
        raise InvalidRequest("type must be 'user' or 'merchant'")
    conn = db.get_connection(db.DB_PATH)
    try:
        cur = conn.execute(
            "INSERT INTO users (name, type, balance) VALUES (?, ?, 0)", (name, user_type)
        )
        return {"id": cur.lastrowid, "name": name, "type": user_type, "balance": 0}
    finally:
        conn.close()


def get_balance(user_id):
    conn = db.get_connection(db.DB_PATH)
    try:
        user = _get_user(conn, user_id)
        return {"user_id": user_id, "balance": user["balance"]}
    finally:
        conn.close()


def add_money(user_id, amount, key):
    conn = db.get_connection(db.DB_PATH)
    try:
        # IMMEDIATE takes the write lock now, so a double tap waits here
        # and then sees the first request's saved key.
        conn.execute("BEGIN IMMEDIATE")

        saved = _find_saved_result(conn, key)
        if saved is not None:
            conn.execute("ROLLBACK")
            # .get(): the key may belong to a transfer, which has other fields.
            if saved.get("user_id") != user_id or saved.get("amount") != amount:
                raise InvalidRequest("idempotency key already used for a different request")
            return saved

        if amount <= 0:
            raise InvalidRequest("amount must be greater than 0")
        user = _get_user(conn, user_id)

        # Fake bank: we assume the bank debit always succeeds.
        conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, user_id))
        conn.execute(
            "INSERT INTO ledger (txn_id, user_id, amount, kind, counterparty_id, created_at) "
            "VALUES (?, ?, ?, 'topup', NULL, ?)",
            (key, user_id, amount, _now()),
        )

        result = {"txn_id": key, "user_id": user_id, "amount": amount,
                  "balance": user["balance"] + amount}
        _save_result(conn, key, result)
        conn.execute("COMMIT")
        return result
    except Exception:
        _rollback_if_open(conn)
        raise
    finally:
        conn.close()


def transfer(from_id, to_id, amount, key, crash_after_debit=False, receiver_type="user"):
    conn = db.get_connection(db.DB_PATH)
    try:
        conn.execute("BEGIN IMMEDIATE")

        saved = _find_saved_result(conn, key)
        if saved is not None:
            conn.execute("ROLLBACK")
            # .get(): the key may belong to an add_money, which has other fields.
            if (saved.get("from_id") != from_id or saved.get("to_id") != to_id
                    or saved.get("amount") != amount):
                raise InvalidRequest("idempotency key already used for a different request")
            return saved

        if amount <= 0:
            raise InvalidRequest("amount must be greater than 0")
        if from_id == to_id:
            raise InvalidRequest("cannot send money to yourself")
        sender = _get_user(conn, from_id)
        receiver = _get_user(conn, to_id)
        if receiver["type"] != receiver_type:
            raise InvalidRequest(f"receiver {to_id} is not a {receiver_type}")
        # Safe to check then update: we hold the write lock, nobody else can
        # change this balance in between. The CHECK (balance >= 0) is a backstop.
        if sender["balance"] < amount:
            raise InvalidRequest("insufficient balance")

        conn.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, from_id))
        if crash_after_debit:
            raise Exception("simulated crash after debit")
        conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, to_id))

        kind = "payment" if receiver_type == "merchant" else "transfer"
        now = _now()
        # Two rows with the same txn_id that sum to zero.
        conn.execute(
            "INSERT INTO ledger (txn_id, user_id, amount, kind, counterparty_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (key, from_id, -amount, kind, to_id, now),
        )
        conn.execute(
            "INSERT INTO ledger (txn_id, user_id, amount, kind, counterparty_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (key, to_id, amount, kind, from_id, now),
        )

        result = {"txn_id": key, "from_id": from_id, "to_id": to_id, "amount": amount,
                  "from_balance": sender["balance"] - amount}
        _save_result(conn, key, result)
        conn.execute("COMMIT")
        return result
    except Exception:
        _rollback_if_open(conn)
        raise
    finally:
        conn.close()


def get_history(user_id):
    conn = db.get_connection(db.DB_PATH)
    try:
        _get_user(conn, user_id)
        rows = conn.execute(
            "SELECT txn_id, amount, kind, counterparty_id, created_at FROM ledger "
            "WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
        history = []
        for row in rows:
            history.append(dict(row))
        return history
    finally:
        conn.close()


def total_money():
    conn = db.get_connection(db.DB_PATH)
    try:
        row = conn.execute("SELECT COALESCE(SUM(balance), 0) AS total FROM users").fetchone()
        return row["total"]
    finally:
        conn.close()
