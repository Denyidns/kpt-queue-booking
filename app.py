"""
app.py — Server Web Flask untuk Antrean Booking Ruang / Pengambilan Kuota Kelas.
Kelompok 12 — Project KPT (Pertemuan 4: Queue & Mutual Exclusion).

Stack:
- Flask (Web Server & REST API)
- queue.Queue (Antrean FIFO permintaan booking)
- threading.Lock (Mutual Exclusion pada critical section)
- SQLite (Penyimpanan permanen ruang, booking, dan log)

Cara menjalankan:
    python app.py
Lalu buka: http://127.0.0.1:5000
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any

from flask import Flask, jsonify, render_template, request

import database
from queue_demo import BookingQueueManager


def create_app(db_path: str | None = None) -> Flask:
    app = Flask(__name__)
    resolved_db = db_path or os.environ.get("BOOKING_DB_PATH", database.DEFAULT_DB_PATH)
    app.config["DB_PATH"] = resolved_db

    database.init_db(resolved_db)
    queue_manager = BookingQueueManager(db_path=resolved_db)
    app.config["QUEUE_MANAGER"] = queue_manager

    @app.route("/")
    def index() -> str:
        return render_template("index.html")

    @app.route("/api/status", methods=["GET"])
    def api_status() -> Any:
        qm: BookingQueueManager = app.config["QUEUE_MANAGER"]
        rooms = database.list_rooms(db_path=resolved_db)
        total_quota = sum(r["quota"] for r in rooms)
        total_confirmed = sum(r["confirmed_count"] for r in rooms)
        total_unique_filled = sum(r["unique_seats_filled"] for r in rooms)
        total_conflicts = sum(len(r["duplicate_seats"]) for r in rooms)
        any_collision = any(r["has_collision"] for r in rooms)

        return jsonify(
            {
                "queue": qm.get_status(),
                "summary": {
                    "total_rooms": len(rooms),
                    "total_quota": total_quota,
                    "total_confirmed": total_confirmed,
                    "total_unique_filled": total_unique_filled,
                    "total_remaining": max(0, total_quota - total_confirmed),
                    "total_conflicts": total_conflicts,
                    "has_collision": any_collision,
                    "integrity_status": "AMAN" if not any_collision else "BENTROK",
                },
            }
        )

    @app.route("/api/rooms", methods=["GET"])
    def api_list_rooms() -> Any:
        rooms = database.list_rooms(db_path=resolved_db)
        confirmed_all = database.list_all_confirmed_bookings(limit=60, db_path=resolved_db)
        return jsonify({"rooms": rooms, "confirmed_all": confirmed_all})

    @app.route("/api/rooms/<int:room_id>", methods=["GET"])
    def api_room_detail(room_id: int) -> Any:
        room = database.get_room_detail(room_id, db_path=resolved_db)
        if room is None:
            return jsonify({"error": "Ruang/kelas tidak ditemukan."}), 404
        return jsonify({"room": room})

    @app.route("/api/rooms", methods=["POST"])
    def api_create_room() -> Any:
        payload = request.get_json(silent=True) or {}
        code = str(payload.get("code", "")).strip()
        name = str(payload.get("name", "")).strip()
        category = str(payload.get("category", "Kelas")).strip() or "Kelas"
        schedule = str(payload.get("schedule", "-")).strip() or "-"
        description = str(payload.get("description", "")).strip()

        try:
            quota = int(payload.get("quota", 5))
        except (TypeError, ValueError):
            return jsonify({"error": "Kuota harus berupa angka."}), 400

        if not code or not name:
            return jsonify({"error": "Kode dan nama ruang/kelas wajib diisi."}), 400
        if quota < 1 or quota > 50:
            return jsonify({"error": "Kuota kursi harus antara 1 sampai 50."}), 400

        try:
            room = database.create_room(
                code=code,
                name=name,
                quota=quota,
                category=category,
                schedule=schedule,
                description=description,
                db_path=resolved_db,
            )
            return jsonify({"room": room, "message": f"Ruang {room['code']} berhasil ditambahkan."}), 201
        except sqlite3.IntegrityError:
            return jsonify({"error": f"Kode ruang '{code.upper()}' sudah terdaftar."}), 409

    @app.route("/api/bookings", methods=["POST"])
    def api_create_booking() -> Any:
        payload = request.get_json(silent=True) or {}
        student_name = str(payload.get("student_name", "")).strip()
        student_nim = str(payload.get("student_nim", "")).strip()

        try:
            room_id = int(payload.get("room_id", 0))
        except (TypeError, ValueError):
            return jsonify({"error": "room_id tidak valid."}), 400

        if not room_id:
            return jsonify({"error": "Pilih ruang/kelas terlebih dahulu."}), 400
        if not student_name:
            return jsonify({"error": "Nama pendaftar wajib diisi."}), 400
        if len(student_name) > 80:
            return jsonify({"error": "Nama maksimal 80 karakter."}), 400

        room = database.get_room_detail(room_id, db_path=resolved_db)
        if room is None:
            return jsonify({"error": "Ruang/kelas tidak ditemukan."}), 404

        qm: BookingQueueManager = app.config["QUEUE_MANAGER"]
        result = qm.enqueue_booking(
            room_id=room_id,
            student_name=student_name,
            student_nim=student_nim,
            simulate_delay=0.05,
            wait=True,
        )
        updated_room = database.get_room_detail(room_id, db_path=resolved_db)
        status_code = 201 if result["status"] == "CONFIRMED" else 409
        return jsonify({"booking": result, "room": updated_room}), status_code

    @app.route("/api/test-collision", methods=["POST"])
    def api_test_collision() -> Any:
        payload = request.get_json(silent=True) or {}
        try:
            room_id = int(payload.get("room_id", 0))
            count = int(payload.get("count", 12))
            delay_ms = int(payload.get("delay_ms", 60))
        except (TypeError, ValueError):
            return jsonify({"error": "Parameter numerik tidak valid."}), 400

        mode = str(payload.get("mode", "safe")).strip().lower()
        reset_first = bool(payload.get("reset_first", True))

        if mode not in {"safe", "unsafe"}:
            return jsonify({"error": "Mode harus 'safe' atau 'unsafe'."}), 400
        if count < 2 or count > 30:
            return jsonify({"error": "Jumlah request tabrakan harus antara 2 sampai 30."}), 400

        qm: BookingQueueManager = app.config["QUEUE_MANAGER"]
        try:
            report = qm.run_collision_test(
                room_id=room_id,
                num_requests=count,
                mode=mode,
                reset_first=reset_first,
                delay_ms=delay_ms,
            )
            return jsonify(report)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.route("/api/rooms/<int:room_id>/reset", methods=["POST"])
    def api_reset_room(room_id: int) -> Any:
        room = database.reset_room(room_id, db_path=resolved_db)
        if room is None:
            return jsonify({"error": "Ruang/kelas tidak ditemukan."}), 404
        return jsonify({"room": room, "message": f"Booking ruang {room['code']} berhasil di-reset."})

    @app.route("/api/reset-all", methods=["POST"])
    def api_reset_all() -> Any:
        database.reset_all_rooms(db_path=resolved_db)
        rooms = database.list_rooms(db_path=resolved_db)
        return jsonify({"rooms": rooms, "message": "Seluruh data booking berhasil di-reset."})

    @app.route("/api/logs", methods=["GET"])
    def api_logs() -> Any:
        limit = request.args.get("limit", default=80, type=int)
        limit = max(10, min(limit, 200))
        room_id = request.args.get("room_id", default=None, type=int)
        logs = database.get_logs(limit=limit, room_id=room_id, db_path=resolved_db)
        return jsonify({"logs": logs})

    return app


app = create_app()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    print("=" * 64)
    print("  Web Antrean Booking Ruang / Pengambilan Kuota Kelas")
    print("  Kelompok 12 — KPT Pertemuan 4 (Queue & Mutual Exclusion)")
    print(f"  Server aktif di: http://{host}:{port}")
    print("=" * 64)
    # threaded=True agar Flask mampu menerima banyak HTTP request bersamaan
    app.run(host=host, port=port, debug=False, threaded=True)
