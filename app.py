from flask import Flask, request, jsonify, render_template, redirect, url_for, Response
import sqlite3
from datetime import datetime
import csv
import io

app = Flask(__name__)
DB_NAME = "presensi.db"

MAHASISWA_AWAL = [
    ("A1 B2 C3 D4", "Aditya Pratama", "2411001"),
    ("11 22 33 44", "Bunga Lestari", "2411002"),
    ("22 33 44 55", "Citra Maharani", "2411003"),
    ("33 44 55 66", "Dimas Saputra", "2411004"),
    ("44 55 66 77", "Eka Wulandari", "2411005"),
    ("55 66 77 88", "Fajar Nugroho", "2411006"),
    ("66 77 88 99", "Gita Anjani", "2411007"),
    ("77 88 99 AA", "Hendra Wijaya", "2411008"),
]


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                uid TEXT PRIMARY KEY,
                nama TEXT NOT NULL,
                nim TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uid TEXT NOT NULL,
                nama TEXT NOT NULL,
                nim TEXT NOT NULL,
                waktu TEXT NOT NULL,
                status TEXT NOT NULL,
                sumber TEXT NOT NULL DEFAULT 'ESP8266'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS device_status (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                connected INTEGER NOT NULL DEFAULT 1,
                rssi INTEGER NOT NULL DEFAULT -54,
                last_seen TEXT NOT NULL
            )
        """)
        cols = [row["name"] for row in conn.execute("PRAGMA table_info(logs)").fetchall()]
        if "nim" not in cols:
            conn.execute("ALTER TABLE logs ADD COLUMN nim TEXT NOT NULL DEFAULT '-'")
        if "sumber" not in cols:
            conn.execute("ALTER TABLE logs ADD COLUMN sumber TEXT NOT NULL DEFAULT 'ESP8266'")

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("""
            INSERT OR IGNORE INTO device_status (id, connected, rssi, last_seen)
            VALUES (1, 1, -54, ?)
        """, (now_str,))

        for uid, nama, nim in MAHASISWA_AWAL:
            conn.execute(
                "INSERT OR IGNORE INTO users (uid, nama, nim) VALUES (?, ?, ?)",
                (uid, nama, nim)
            )


def proses_presensi(uid_raw: str, sumber: str = "ESP8266"):
    uid = uid_raw.strip().upper()
    waktu_sekarang = datetime.now().strftime("%H:%M:%S")
    tanggal_waktu = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if not uid:
        return {
            "status": "gagal",
            "pesan": "UID kosong",
            "uid": uid,
            "waktu": waktu_sekarang
        }, 400

    with get_db() as conn:
        user = conn.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
        if user:
            conn.execute(
                "INSERT INTO logs (uid, nama, nim, waktu, status, sumber) VALUES (?, ?, ?, ?, ?, ?)",
                (uid, user["nama"], user["nim"], waktu_sekarang, "HADIR", sumber)
            )
            return {
                "status": "sukses",
                "hasil": "Terdaftar",
                "nama": user["nama"],
                "nim": user["nim"],
                "uid": uid,
                "waktu": waktu_sekarang,
                "tanggal_waktu": tanggal_waktu
            }, 200
        else:
            conn.execute(
                "INSERT INTO logs (uid, nama, nim, waktu, status, sumber) VALUES (?, ?, ?, ?, ?, ?)",
                (uid, "Kartu Asing", "-", waktu_sekarang, "DITOLAK", sumber)
            )
            return {
                "status": "gagal",
                "hasil": "Tidak terdaftar",
                "pesan": "Kartu tidak terdaftar",
                "nama": "Kartu Asing",
                "nim": "-",
                "uid": uid,
                "waktu": waktu_sekarang,
                "tanggal_waktu": tanggal_waktu
            }, 404


def build_dashboard_state():
    with get_db() as conn:
        users = conn.execute("SELECT * FROM users ORDER BY nim ASC, nama ASC").fetchall()
        logs = conn.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 50").fetchall()
        dev = conn.execute("SELECT * FROM device_status WHERE id = 1").fetchone()

        hadir_rows = conn.execute("""
            SELECT DISTINCT uid, waktu
            FROM logs
            WHERE status = 'HADIR'
            ORDER BY id DESC
        """).fetchall()

        waktu_hadir_map = {}
        for r in hadir_rows:
            if r["uid"] not in waktu_hadir_map:
                waktu_hadir_map[r["uid"]] = r["waktu"]

        daftar_kehadiran = []
        for u in users:
            sudah_hadir = u["uid"] in waktu_hadir_map
            daftar_kehadiran.append({
                "uid": u["uid"],
                "nama": u["nama"],
                "nim": u["nim"],
                "hadir": sudah_hadir,
                "waktu": waktu_hadir_map.get(u["uid"], "-")
            })

        total_mhs = len(daftar_kehadiran)
        jumlah_hadir = sum(1 for item in daftar_kehadiran if item["hadir"])
        belum_hadir = max(total_mhs - jumlah_hadir, 0)
        persen_hadir = int((jumlah_hadir / total_mhs) * 100) if total_mhs > 0 else 0

        return {
            "users": [dict(u) for u in users],
            "daftar_kehadiran": daftar_kehadiran,
            "logs": [dict(l) for l in logs],
            "ringkasan": {
                "hadir": jumlah_hadir,
                "belum_hadir": belum_hadir,
                "total": total_mhs,
                "persen": persen_hadir
            },
            "device": {
                "connected": bool(dev["connected"]) if dev else True,
                "rssi": dev["rssi"] if dev else -54
            }
        }


@app.route("/")
def index():
    state = build_dashboard_state()
    return render_template("index.html", **state)


@app.route("/api/state")
def api_state():
    return jsonify(build_dashboard_state())


@app.route("/api/tap", methods=["POST"])
def api_tap():
    data = request.get_json(silent=True) or {}
    uid = str(data.get("uid", ""))
    sumber = str(data.get("sumber", "Simulasi UI"))
    hasil, code = proses_presensi(uid, sumber=sumber)
    hasil["state"] = build_dashboard_state()
    return jsonify(hasil), code


@app.route("/api/presensi", methods=["POST"])
def api_presensi():
    data = request.get_json(silent=True) or {}
    uid = str(data.get("uid", ""))
    rssi = data.get("rssi")
    if rssi is not None:
        try:
            rssi_val = int(rssi)
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with get_db() as conn:
                conn.execute(
                    "UPDATE device_status SET connected = 1, rssi = ?, last_seen = ? WHERE id = 1",
                    (rssi_val, now_str)
                )
        except (ValueError, TypeError):
            pass

    hasil, code = proses_presensi(uid, sumber="ESP8266")
    return jsonify(hasil), code


@app.route("/api/sesi-baru", methods=["POST"])
def api_sesi_baru():
    with get_db() as conn:
        conn.execute("DELETE FROM logs")
    return jsonify({"status": "ok", "state": build_dashboard_state()})


@app.route("/tambah-user", methods=["POST"])
def tambah_user():
    uid = request.form.get("uid", "").strip().upper()
    nama = request.form.get("nama", "").strip()
    nim = request.form.get("nim", "").strip()
    if uid and nama and nim:
        with get_db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO users (uid, nama, nim) VALUES (?, ?, ?)",
                (uid, nama, nim)
            )
    return redirect(url_for("index"))


@app.route("/export-csv")
def export_csv():
    with get_db() as conn:
        rows = conn.execute(
            "SELECT id, waktu, uid, nama, nim, status, sumber FROM logs ORDER BY id DESC"
        ).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Waktu", "UID Kartu", "Nama", "NIM", "Status", "Sumber"])
    for r in rows:
        writer.writerow([r["id"], r["waktu"], r["uid"], r["nama"], r["nim"], r["status"], r["sumber"]])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=rekap_presensi.csv"}
    )


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=True)