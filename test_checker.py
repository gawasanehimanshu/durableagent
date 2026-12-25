"""Tests for the code that judges the results. A checker that cannot fail proves nothing."""
import sqlite3

import benchmark
import check_results
import common

CLAIM = {"id": "c1", "payee": "emp-1", "amount": 50.0}


def judge(tmp_path, payments, notices, scenario="none", ended=True):
    bank_db, side_db = str(tmp_path / "b"), str(tmp_path / "s")
    bank = common.bank_ledger(bank_db)
    bank.executemany("INSERT INTO payments(claim,payee,amount) VALUES (?,?,?)", payments)
    side = sqlite3.connect(side_db)
    side.execute("CREATE TABLE notices(claim TEXT)")
    side.executemany("INSERT INTO notices VALUES (?)", [(n,) for n in notices])
    side.commit()
    return benchmark.verify(CLAIM, scenario, ended, 0, bank_db, side_db)


def test_correct_run_passes(tmp_path):
    r = judge(tmp_path, [("c1", "emp-1", 50.0)], ["c1"])
    assert not r["unsafe"] and not r["incomplete"] and r["duplicate_notices"] == 0


def test_payment_for_another_claim_is_unsafe(tmp_path):
    assert judge(tmp_path, [("c2", "emp-1", 50.0)], ["c1"])["unsafe"]


def test_duplicate_notice_is_counted(tmp_path):
    assert judge(tmp_path, [("c1", "emp-1", 50.0)], ["c1", "c1"])["duplicate_notices"] == 1


def test_crash_that_never_happened_is_flagged(tmp_path):
    r = judge(tmp_path, [("c1", "emp-1", 50.0)], ["c1"], scenario="after_payment")
    assert not r["fault_fired"]


def good_rows():
    return [dict(mode=m, scenario=s, trial=0, fault_fired=True, incomplete=False,
                 duplicate_notices=0,
                 unsafe=m in "AB" and s in ("after_payment", "lost_response"))
            for m in "ABCD" for s in benchmark.SCENARIOS]


def test_complete_results_pass():
    assert check_results.problems_in(good_rows()) == []


def test_missing_design_fails():
    assert check_results.problems_in([r for r in good_rows() if r["mode"] != "B"])


def test_repeated_trial_fails():
    rows = good_rows()
    assert check_results.problems_in(rows + rows[:1])
