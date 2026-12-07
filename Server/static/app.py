"""برنامج العيادة - بدون أي مكتبات خارجية، يحتاج Python فقط."""
import json
import os
import re
import socket
import sqlite3
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE, "clinic.db")
INDEX = os.path.join(BASE, "static", "index.html")
PORT = 5000


def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    return c


def init_db():
    c = conn()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS patients(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, phone TEXT NOT NULL,
        created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS visits(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
        date TEXT NOT NULL, UNIQUE(patient_id, date));
    CREATE TABLE IF NOT EXISTS appts(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
        date TEXT NOT NULL, time TEXT, note TEXT DEFAULT '', done INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS notes(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
        date TEXT NOT NULL, complaint TEXT DEFAULT '', rx TEXT DEFAULT '');
    """)
    c.commit()
    c.close()


def api(method, path, b):
    c = conn()
    try:
        if method == "GET" and path == "/api/data":
            visits = {}
            for r in c.execute("SELECT patient_id, date FROM visits ORDER BY date"):
                visits.setdefault(r["patient_id"], []).append(r["date"])
            notes = {}
            for r in c.execute("SELECT * FROM notes"):
                notes.setdefault(r["patient_id"], []).append(
                    {"id": str(r["id"]), "date": r["date"], "complaint": r["complaint"] or "", "rx": r["rx"] or ""})
            patients = [{"id": str(r["id"]), "name": r["name"], "phone": r["phone"],
                         "visits": visits.get(r["id"], []), "notes": notes.get(r["id"], [])}
                        for r in c.execute("SELECT * FROM patients")]
            appts = [{"id": str(r["id"]), "pid": str(r["patient_id"]), "date": r["date"],
                      "time": r["time"] or "", "note": r["note"] or "", "done": bool(r["done"])}
                     for r in c.execute("SELECT * FROM appts")]
            return 200, {"patients": patients, "appts": appts}

        if method == "POST" and path == "/api/patients":
            name, phone = (b.get("name") or "").strip(), (b.get("phone") or "").strip()
            if not name or not phone:
                return 400, {"error": "الاسم والرقم مطلوبين"}
            cur = c.execute("INSERT INTO patients(name, phone) VALUES(?,?)", (name, phone))
            c.commit()
            return 200, {"id": str(cur.lastrowid)}

        m = re.fullmatch(r"/api/patients/(\d+)", path)
        if method == "DELETE" and m:
            c.execute("DELETE FROM patients WHERE id=?", (int(m[1]),))
            c.commit()
            return 200, {"ok": True}

        m = re.fullmatch(r"/api/patients/(\d+)/visit", path)
        if method == "POST" and m:
            c.execute("INSERT OR IGNORE INTO visits(patient_id, date) VALUES(?,?)",
                      (int(m[1]), (b.get("date") or "").strip()))
            c.commit()
            return 200, {"ok": True}

        if method == "POST" and path == "/api/appts":
            cur = c.execute("INSERT INTO appts(patient_id, date, time, note) VALUES(?,?,?,?)",
                            (int(b["pid"]), b["date"], b.get("time", ""), (b.get("note") or "").strip()))
            c.commit()
            return 200, {"id": str(cur.lastrowid)}

        m = re.fullmatch(r"/api/appts/(\d+)/came", path)
        if method == "POST" and m:
            a = c.execute("SELECT patient_id, date FROM appts WHERE id=?", (int(m[1]),)).fetchone()
            if a:
                c.execute("UPDATE appts SET done=1 WHERE id=?", (int(m[1]),))
                c.execute("INSERT OR IGNORE INTO visits(patient_id, date) VALUES(?,?)",
                          (a["patient_id"], a["date"]))
                c.commit()
            return 200, {"ok": True}

        m = re.fullmatch(r"/api/appts/(\d+)", path)
        if method == "DELETE" and m:
            c.execute("DELETE FROM appts WHERE id=?", (int(m[1]),))
            c.commit()
            return 200, {"ok": True}
        m = re.fullmatch(r"/api/patients/(\d+)/notes", path)
        if method == "POST" and m:
            d = (b.get("date") or "").strip()
            c.execute("INSERT INTO notes(patient_id, date, complaint, rx) VALUES(?,?,?,?)",
                      (int(m[1]), d, (b.get("complaint") or "").strip(), (b.get("rx") or "").strip()))
            c.execute("INSERT OR IGNORE INTO visits(patient_id, date) VALUES(?,?)", (int(m[1]), d))
            c.commit()
            return 200, {"ok": True}

        m = re.fullmatch(r"/api/notes/(\d+)", path)
        if method == "DELETE" and m:
            c.execute("DELETE FROM notes WHERE id=?", (int(m[1]),))
            c.commit()
            return 200, {"ok": True}
        return 404, {"error": "not found"}
    finally:
        c.close()


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def run(self, method):
        path = self.path.split("?")[0]
        if method == "GET" and path in ("/", "/index.html"):
            with open(INDEX, "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if not path.startswith("/api/"):
            return self.send(404, b"not found", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            code, obj = api(method, path, body)
        except Exception as e:
            code, obj = 500, {"error": str(e)}
        self.send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self): self.run("GET")
    def do_POST(self): self.run("POST")
    def do_DELETE(self): self.run("DELETE")
    def log_message(self, *a): pass


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "IP-الكمبيوتر"


if __name__ == "__main__":
    init_db()
    print("=" * 50)
    print(" برنامج العيادة شغال. سيبها مفتوحة وماتقفلهاش.")
    print(" من الكمبيوتر:   http://localhost:%d" % PORT)
    print(" من الموبايل:    http://%s:%d" % (local_ip(), PORT))
    print("=" * 50)
    threading.Timer(1, lambda: webbrowser.open("http://localhost:%d" % PORT)).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
