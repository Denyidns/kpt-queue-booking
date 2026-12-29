"""
database.py — Lapisan database SQLite untuk Web Antrean Booking Ruang / Pengambilan Kuota Kelas.

Catatan desain:
- Setiap operasi membuka koneksi SQLite pendek dengan timeout agar aman dipakai multi-thread.
- Mode WAL (Write-Ahead Logging) diaktifkan supaya pembacaan (UI polling) tidak memblokir penulisan.
- Tabel `bookings` sengaja TIDAK memasang UNIQUE(room_id, seat_number) agar pada mode demo
  "Tanpa Lock (Race Condition)" efek 2+ orang mendapat kursi yang sama dapat terlihat nyata.
  Pada mode normal ("Queue + Lock"), keunikan nomor kursi dijaga sepenuhnya oleh
  `queue.Queue` + `threading.Lock` di modul `queue_demo.py`.
"""

from __future__ import annotations

import os
import sqlite3
from collections import defaultdict
from datetime import datetime
from typing import Any

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "booking.db")

SEED_ROOMS = [
    {
        "code": "Lab Komputer 01",
        "name": "Lab Komputer 01 — Praktikum Jarkom",
        "category": "Lab Komputer",
        "schedule": "Senin, 08:00 - 10:00",
        "quota": 5,
        "description": "Laboratorium Jaringan Komputer • Kapasitas 5 kursi.",
    },
    {
        "code": "Ruang Teori 304",
        "name": "Ruang Teori 304 — Kelas Algoritma",
        "category": "Kelas Teori",
        "schedule": "Selasa, 10:00 - 12:00",
        "quota": 5,
        "description": "Gedung Kuliah Umum Lt. 3 • Kapasitas 5 kursi.",
    },
    {
        "code": "Lab Multimedia",
        "name": "Lab Multimedia — Kelas Desain Grafis",
        "category": "Lab Multimedia",
        "schedule": "Rabu, 13:00 - 15:00",
        "quota": 5,
        "description": "Studio Desain & Multimedia • Kapasitas 5 kursi.",
    },
    {
        "code": "Ruang Seminar 102",
        "name": "Ruang Seminar 102 — Kelas Umum",
        "category": "Seminar",
        "schedule": "Kamis, 15:00 - 17:00",
        "quota": 5,
        "description": "Ruang Seminar Lt. 1 • Kapasitas 5 kursi.",
    },
]

# Data awal opsional agar tampilan langsung hidup saat pertama kali dibuka
SEED_BOOKINGS = [
    ("Lab Komputer 01", 1, "Andi Saputra", "12210101", "10:14:22", "Q-0001"),
    ("Lab Komputer 01", 2, "Rian Wijaya", "12210102", "10:14:24", "Q-0002"),
    ("Lab Komputer 01", 3, "Budi Santoso", "12210103", "10:14:35", "Q-0004"),
    ("Ruang Teori 304", 1, "Siti Aminah", "12210201", "10:14:29", "Q-0003"),
    ("Ruang Teori 304", 2, "Farah Nabila", "12210202", "10:15:01", "Q-0005"),
    ("Ruang Teori 304", 3, "Dina Mariana", "12210203", "10:15:09", "Q-0006"),
    ("Ruang Teori 304", 4, "Eko Prasetyo", "12210204", "10:15:18", "Q-0007"),
    ("Ruang Seminar 102", 1, "Galih Ramadhan", "12210401", "09:40:10", "Q-0008"),
    ("Ruang Seminar 102", 2, "Nadia Putri", "12210402", "09:41:05", "Q-0009"),
    ("Ruang Seminar 102", 3, "Dimas Pratama", "12210403", "09:42:12", "Q-0010"),
    ("Ruang Seminar 102", 4, "Citra Dewi", "12210404", "09:43:00", "Q-0011"),
    ("Ruang Seminar 102", 5, "Fajar Nugroho", "12210405", "09:44:27", "Q-0012"),
]


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def get_connection(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 15000;")
    return conn


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'Kelas',
                schedule TEXT NOT NULL DEFAULT '-',
                quota INTEGER NOT NULL CHECK(quota > 0),
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER NOT NULL,
                seat_number INTEGER,
                student_name TEXT NOT NULL,
                student_nim TEXT NOT NULL DEFAULT '-',
                status TEXT NOT NULL,
                queue_ticket TEXT NOT NULL DEFAULT '-',
                worker_name TEXT NOT NULL DEFAULT '-',
                mode TEXT NOT NULL DEFAULT 'SAFE_LOCK',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (room_id) REFERENCES rooms(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id INTEGER,
                event_type TEXT NOT NULL,
                message TEXT NOT NULL,
                ticket_id TEXT NOT NULL DEFAULT '-',
                thread_name TEXT NOT NULL DEFAULT '-',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_bookings_room_status
                ON bookings(room_id, status);
            CREATE INDEX IF NOT EXISTS idx_logs_created
                ON logs(id DESC);
            """
        )

        count = conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        if count == 0:
            ts = now_iso()
            today = datetime.now().strftime("%Y-%m-%d")
            conn.executemany(
                """
                INSERT INTO rooms (code, name, category, schedule, quota, description, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["code"],
                        r["name"],
                        r["category"],
                        r["schedule"],
                        r["quota"],
                        r["description"],
                        ts,
                    )
                    for r in SEED_ROOMS
                ],
            )
            room_id_by_code = {
                row["code"]: int(row["id"])
                for row in conn.execute("SELECT id, code FROM rooms").fetchall()
            }
            for room_code, seat_num, student_name, student_nim, clock_time, ticket in SEED_BOOKINGS:
                rid = room_id_by_code.get(room_code)
                if rid is None:
                    continue
                created = f"{today} {clock_time}.000"
                conn.execute(
                    """
                    INSERT INTO bookings
                    (room_id, seat_number, student_name, student_nim, status,
                     queue_ticket, worker_name, mode, note, created_at)
                    VALUES (?, ?, ?, ?, 'CONFIRMED', ?, 'BookingWorker-1', 'SAFE_LOCK', ?, ?)
                    """,
                    (
                        rid,
                        seat_num,
                        student_name,
                        student_nim,
                        ticket,
                        f"Mendapat Kursi #{seat_num} secara aman via Queue + Lock.",
                        created,
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO logs (room_id, event_type, message, ticket_id, thread_name, created_at)
                    VALUES (?, 'BOOKED', ?, ?, 'BookingWorker-1', ?)
                    """,
                    (
                        rid,
                        f"{student_name} BERHASIL mendapat Kursi #{seat_num} di {room_code} (Lock -> Sukses).",
                        ticket,
                        created,
                    ),
                )
            conn.execute(
                """
                INSERT INTO logs (room_id, event_type, message, ticket_id, thread_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    None,
                    "SYSTEM",
                    "Server ONLINE • queue_demo.py siap dengan 4 ruang/kelas (kapasitas masing-masing 5 kursi).",
                    "-",
                    "MainThread",
                    ts,
                ),
            )
        conn.commit()
    finally:
        conn.close()


def add_log(
    event_type: str,
    message: str,
    room_id: int | None = None,
    ticket_id: str = "-",
    thread_name: str = "-",
    db_path: str = DEFAULT_DB_PATH,
) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute(
            """
            INSERT INTO logs (room_id, event_type, message, ticket_id, thread_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (room_id, event_type, message, ticket_id, thread_name, now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def get_logs(
    limit: int = 80,
    room_id: int | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        if room_id is not None:
            rows = conn.execute(
                """
                SELECT l.id, l.room_id, r.code AS room_code, l.event_type, l.message,
                       l.ticket_id, l.thread_name, l.created_at
                FROM logs l
                LEFT JOIN rooms r ON r.id = l.room_id
                WHERE l.room_id = ? OR l.room_id IS NULL
                ORDER BY l.id DESC
                LIMIT ?
                """,
                (room_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT l.id, l.room_id, r.code AS room_code, l.event_type, l.message,
                       l.ticket_id, l.thread_name, l.created_at
                FROM logs l
                LEFT JOIN rooms r ON r.id = l.room_id
                ORDER BY l.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def _build_room_summary(
    room_row: sqlite3.Row,
    bookings_rows: list[sqlite3.Row],
) -> dict[str, Any]:
    room = dict(room_row)
    quota = int(room["quota"])
    confirmed = []
    rejected = []
    seat_occupants: dict[int, list[dict[str, Any]]] = defaultdict(list)

    for row in bookings_rows:
        item = dict(row)
        if item["status"] == "CONFIRMED":
            confirmed.append(item)
            if item["seat_number"] is not None:
                seat_occupants[int(item["seat_number"])].append(
                    {
                        "id": item["id"],
                        "student_name": item["student_name"],
                        "student_nim": item["student_nim"],
                        "queue_ticket": item["queue_ticket"],
                        "mode": item["mode"],
                        "created_at": item["created_at"],
                    }
                )
        else:
            rejected.append(item)

    max_seat = max([quota, *seat_occupants.keys()]) if seat_occupants else quota
    seats = []
    duplicate_seats = []
    for num in range(1, max_seat + 1):
        occupants = seat_occupants.get(num, [])
        is_conflict = len(occupants) > 1
        if is_conflict:
            duplicate_seats.append(num)
        seats.append(
            {
                "number": num,
                "is_over_quota": num > quota,
                "occupied": len(occupants) > 0,
                "count": len(occupants),
                "is_conflict": is_conflict,
                "occupants": occupants,
            }
        )

    confirmed_count = len(confirmed)
    unique_occupied = sum(1 for s in range(1, quota + 1) if len(seat_occupants.get(s, [])) > 0)
    overbooked = confirmed_count > quota or any(num > quota for num in seat_occupants)

    room.update(
        {
            "confirmed_count": confirmed_count,
            "rejected_count": len(rejected),
            "unique_seats_filled": unique_occupied,
            "remaining": max(0, quota - confirmed_count),
            "is_full": confirmed_count >= quota,
            "duplicate_seats": duplicate_seats,
            "overbooked": overbooked,
            "has_collision": len(duplicate_seats) > 0 or overbooked,
            "seats": seats,
            "confirmed_bookings": confirmed,
            "rejected_bookings": rejected,
        }
    )
    return room


def list_rooms(db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        rooms = conn.execute("SELECT * FROM rooms ORDER BY id ASC").fetchall()
        bookings = conn.execute(
            "SELECT * FROM bookings ORDER BY CASE WHEN seat_number IS NULL THEN 1 ELSE 0 END, seat_number ASC, id ASC"
        ).fetchall()
        by_room: dict[int, list[sqlite3.Row]] = defaultdict(list)
        for b in bookings:
            by_room[int(b["room_id"])].append(b)
        return [_build_room_summary(r, by_room[int(r["id"])]) for r in rooms]
    finally:
        conn.close()


def get_room_detail(room_id: int, db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    conn = get_connection(db_path)
    try:
        room = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
        if room is None:
            return None
        bookings = conn.execute(
            """
            SELECT * FROM bookings
            WHERE room_id = ?
            ORDER BY CASE WHEN seat_number IS NULL THEN 1 ELSE 0 END, seat_number ASC, id ASC
            """,
            (room_id,),
        ).fetchall()
        return _build_room_summary(room, bookings)
    finally:
        conn.close()


def create_room(
    code: str,
    name: str,
    quota: int,
    category: str = "Kelas",
    schedule: str = "-",
    description: str = "",
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    conn = get_connection(db_path)
    try:
        ts = now_iso()
        cur = conn.execute(
            """
            INSERT INTO rooms (code, name, category, schedule, quota, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (code.strip().upper(), name.strip(), category.strip(), schedule.strip(), quota, description.strip(), ts),
        )
        room_id = int(cur.lastrowid)
        conn.execute(
            """
            INSERT INTO logs (room_id, event_type, message, ticket_id, thread_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (room_id, "SYSTEM", f"Ruang baru ditambahkan: {code.upper()} — {name} ({quota} kursi).", "-", "MainThread", ts),
        )
        conn.commit()
    finally:
        conn.close()
    detail = get_room_detail(room_id, db_path=db_path)
    assert detail is not None
    return detail


def reset_room(room_id: int, db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    conn = get_connection(db_path)
    try:
        room = conn.execute("SELECT id, code, name FROM rooms WHERE id = ?", (room_id,)).fetchone()
        if room is None:
            return None
        conn.execute("DELETE FROM bookings WHERE room_id = ?", (room_id,))
        conn.execute("DELETE FROM logs WHERE room_id = ?", (room_id,))
        conn.execute(
            """
            INSERT INTO logs (room_id, event_type, message, ticket_id, thread_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                room_id,
                "RESET",
                f"Seluruh booking ruang {room['code']} dikosongkan. Kuota siap digunakan kembali.",
                "-",
                "MainThread",
                now_iso(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_room_detail(room_id, db_path=db_path)


def reset_all_rooms(db_path: str = DEFAULT_DB_PATH) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("DELETE FROM bookings")
        conn.execute("DELETE FROM logs")
        conn.execute(
            """
            INSERT INTO logs (room_id, event_type, message, ticket_id, thread_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (None, "RESET", "Semua data booking & log aktivitas telah di-reset.", "-", "MainThread", now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def list_all_confirmed_bookings(limit: int = 50, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """Daftar gabungan seluruh mahasiswa yang berhasil masuk lintas ruang/kelas."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT b.id, b.room_id, r.code AS room_code, r.name AS room_name,
                   b.seat_number, b.student_name, b.student_nim, b.status,
                   b.queue_ticket, b.mode, b.created_at
            FROM bookings b
            JOIN rooms r ON r.id = b.room_id
            WHERE b.status = 'CONFIRMED'
            ORDER BY b.created_at DESC, b.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()
