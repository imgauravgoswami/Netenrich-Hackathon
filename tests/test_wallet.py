import threading

import pytest

import db
import wallet_service as ws
from wallet_service import InvalidRequest


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    # Every test gets its own empty database file.
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db(db.DB_PATH)


def make_users():
    alice = ws.create_user("Alice", "user")["id"]
    bob = ws.create_user("Bob", "user")["id"]
    ws.add_money(alice, 1000, "topup-alice")
    return alice, bob


def test_transfer_works_and_total_unchanged():
    alice, bob = make_users()

    ws.transfer(alice, bob, 300, "t1")

    assert ws.get_balance(alice)["balance"] == 700
    assert ws.get_balance(bob)["balance"] == 300
    assert ws.total_money() == 1000


def test_insufficient_balance_rejected():
    alice, bob = make_users()

    with pytest.raises(InvalidRequest):
        ws.transfer(alice, bob, 5000, "t1")

    assert ws.get_balance(alice)["balance"] == 1000
    assert ws.get_balance(bob)["balance"] == 0


def test_same_key_twice_charges_once():
    alice, bob = make_users()

    first = ws.transfer(alice, bob, 300, "same-key")
    second = ws.transfer(alice, bob, 300, "same-key")

    assert first == second
    assert ws.get_balance(alice)["balance"] == 700
    assert ws.get_balance(bob)["balance"] == 300


def test_same_key_different_amount_rejected():
    alice, bob = make_users()
    ws.transfer(alice, bob, 300, "t1")

    with pytest.raises(InvalidRequest):
        ws.transfer(alice, bob, 50, "t1")

    assert ws.get_balance(alice)["balance"] == 700
    assert ws.get_balance(bob)["balance"] == 300


def test_transfer_key_reused_for_add_money_rejected():
    alice, bob = make_users()
    ws.transfer(alice, bob, 300, "t1")

    with pytest.raises(InvalidRequest):
        ws.add_money(bob, 300, "t1")

    assert ws.get_balance(bob)["balance"] == 300


def test_crash_after_debit_rolls_back():
    alice, bob = make_users()

    with pytest.raises(Exception):
        ws.transfer(alice, bob, 300, "t1", crash_after_debit=True)

    assert ws.get_balance(alice)["balance"] == 1000
    assert ws.get_balance(bob)["balance"] == 0
    assert ws.total_money() == 1000


def test_concurrent_transfers_never_go_negative():
    alice, bob = make_users()
    successes = []

    def send(i):
        # Each thread is a different tap, so each gets its own key.
        try:
            ws.transfer(alice, bob, 300, f"thread-{i}")
            successes.append(i)
        except InvalidRequest:
            pass

    threads = []
    for i in range(10):
        threads.append(threading.Thread(target=send, args=(i,)))
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # 1000 paise covers exactly 3 transfers of 300.
    assert len(successes) == 3
    assert ws.get_balance(alice)["balance"] == 100
    assert ws.get_balance(bob)["balance"] == 900
    assert ws.total_money() == 1000
