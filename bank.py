"""Simulated bank: an independent HTTP service with its own SQLite ledger.

With an idempotency key, the key, a fingerprint of the request and the receipt
are stored in one transaction. Without a key, every request is a new payment.
"""
import hashlib
import json
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()
FAULTS_USED: dict[str, int] = {}


def connect(path):
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.execute("CREATE TABLE IF NOT EXISTS payments("
                 "id INTEGER PRIMARY KEY, claim TEXT, payee TEXT, amount REAL)")
    conn.execute("CREATE TABLE IF NOT EXISTS idem("
                 "key TEXT PRIMARY KEY, fingerprint TEXT, receipt INTEGER)")
    return conn


def record_fault(path, kind):
    """Keep proof that an injected fault really happened."""
    conn = connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS faults(kind TEXT)")
    conn.execute("INSERT INTO faults VALUES (?)", (kind,))
    conn.close()


def pay(path, body):
    """Return (status, response)."""
    fingerprint = hashlib.sha256(
        json.dumps([body["claim"], body["payee"], body["amount"]]).encode()).hexdigest()
    key = body.get("key")
    with LOCK:
        conn = connect(path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            if key:
                row = conn.execute("SELECT fingerprint, receipt FROM idem WHERE key=?",
                                   (key,)).fetchone()
                if row:
                    conn.execute("COMMIT")
                    if row[0] != fingerprint:
                        return 409, {"error": "key reused with a different request"}
                    return 200, {"receipt": row[1], "replayed": True}
            receipt = conn.execute(
                "INSERT INTO payments(claim,payee,amount) VALUES (?,?,?)",
                (body["claim"], body["payee"], body["amount"])).lastrowid
            if key:
                conn.execute("INSERT INTO idem VALUES (?,?,?)", (key, fingerprint, receipt))
            conn.execute("COMMIT")
            return 200, {"receipt": receipt, "replayed": False}
        finally:
            conn.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        fault = body.get("fault")
        with LOCK:
            used = FAULTS_USED.get(body["db"], 0)
            FAULTS_USED[body["db"]] = used + 1
        if fault == "bank_down" and used < 2:
            record_fault(body["db"], fault)
            return self.reply(503, {"error": "unavailable"})
        if fault == "bank_dead":
            record_fault(body["db"], fault)
            return self.reply(503, {"error": "unavailable"})
        status, data = pay(body["db"], body)
        if fault == "lost_response" and used == 0:
            record_fault(body["db"], fault)
            self.close_connection = True
            return None  # money moved, caller never hears back
        return self.reply(status, data)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
