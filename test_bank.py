from concurrent.futures import ThreadPoolExecutor

import bank

REQ = {"claim": "c1", "payee": "emp-1", "amount": 50.0, "key": "t1:c1:reimburse"}


def count(path):
    return bank.connect(path).execute("SELECT COUNT(*) FROM payments").fetchone()[0]


def test_retry_returns_the_same_receipt(tmp_path):
    db = str(tmp_path / "b")
    first, second = bank.pay(db, REQ), bank.pay(db, REQ)
    assert first[1]["receipt"] == second[1]["receipt"] and second[1]["replayed"]
    assert count(db) == 1


def test_same_key_different_amount_is_rejected(tmp_path):
    db = str(tmp_path / "b")
    bank.pay(db, REQ)
    assert bank.pay(db, dict(REQ, amount=999.0))[0] == 409
    assert count(db) == 1


def test_concurrent_requests_pay_once(tmp_path):
    db = str(tmp_path / "b")
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda _: bank.pay(db, REQ), range(100)))
    assert count(db) == 1


def test_no_key_means_no_protection(tmp_path):
    db = str(tmp_path / "b")
    bank.pay(db, dict(REQ, key=None))
    bank.pay(db, dict(REQ, key=None))
    assert count(db) == 2
