"""
tests/test_concurrency.py — Pengujian otomatis Queue & Mutual Exclusion (KPT Pertemuan 4).

Memastikan:
1. Mode Queue + Lock (SAFE): 20 request serentak pada kuota 5 kursi menghasilkan
   tepat 5 booking unik (kursi 1, 2, 3, 4, 5), 15 ditolak, dan 0 kursi ganda.
2. Mode Tanpa Lock (UNSAFE): mensimulasikan race condition sehingga terjadi
   duplikasi nomor kursi / overbooking.
3. Endpoint Flask API bekerja end-to-end dengan SQLite sementara.
"""

from __future__ import annotations

import os
import sys
import tempfile

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import database
from app import create_app
from queue_demo import BookingQueueManager


@pytest.fixture()
def temp_db() -> str:
    fd, path = tempfile.mkstemp(prefix="kpt_test_", suffix=".db")
    os.close(fd)
    yield path
    for suffix in ("", "-wal", "-shm"):
        p = path + suffix
        if os.path.exists(p):
            os.remove(p)


def test_safe_queue_lock_prevents_duplicate_seats(temp_db: str) -> None:
    database.init_db(temp_db)
    manager = BookingQueueManager(db_path=temp_db)
    try:
        room = database.list_rooms(db_path=temp_db)[0]
        quota = room["quota"]
        report = manager.run_collision_test(
            room_id=room["id"],
            num_requests=20,
            mode="safe",
            reset_first=True,
            delay_ms=10,
        )

        assert report["has_collision"] is False
        assert report["integrity_status"] == "AMAN"
        assert report["duplicate_seats"] == []
        assert report["overbooked"] is False
        assert report["confirmed_count"] == quota
        assert report["rejected_count"] == 20 - quota

        assigned_seats = sorted(
            r["seat_number"] for r in report["results"] if r["status"] == "CONFIRMED"
        )
        assert assigned_seats == list(range(1, quota + 1))
    finally:
        manager.shutdown()


def test_unsafe_mode_reproduces_race_condition(temp_db: str) -> None:
    database.init_db(temp_db)
    manager = BookingQueueManager(db_path=temp_db)
    try:
        room = database.list_rooms(db_path=temp_db)[0]
        report = manager.run_collision_test(
            room_id=room["id"],
            num_requests=10,
            mode="unsafe",
            reset_first=True,
            delay_ms=80,
        )

        assert report["has_collision"] is True
        assert report["integrity_status"] == "BENTROK"
        assert len(report["duplicate_seats"]) >= 1
    finally:
        manager.shutdown()


def test_flask_api_end_to_end(temp_db: str) -> None:
    flask_app = create_app(db_path=temp_db)
    client = flask_app.test_client()
    qm = flask_app.config["QUEUE_MANAGER"]
    try:
        res_rooms = client.get("/api/rooms")
        assert res_rooms.status_code == 200
        rooms = res_rooms.get_json()["rooms"]
        assert len(rooms) >= 4

        target = rooms[0]
        # Reset ruang dulu lalu booking 1 kursi
        client.post(f"/api/rooms/{target['id']}/reset")
        res_book = client.post(
            "/api/bookings",
            json={"room_id": target["id"], "student_name": "Tes Mahasiswa", "student_nim": "2410001"},
        )
        assert res_book.status_code == 201
        assert res_book.get_json()["booking"]["seat_number"] == 1

        # Tes tabrakan aman lewat endpoint API
        res_col = client.post(
            "/api/test-collision",
            json={"room_id": target["id"], "count": 12, "mode": "safe", "reset_first": True, "delay_ms": 5},
        )
        assert res_col.status_code == 200
        payload = res_col.get_json()
        assert payload["has_collision"] is False
        assert payload["confirmed_count"] == target["quota"]
        assert payload["rejected_count"] == 12 - target["quota"]

        # Reset ruang
        res_reset = client.post(f"/api/rooms/{target['id']}/reset")
        assert res_reset.status_code == 200
        assert res_reset.get_json()["room"]["confirmed_count"] == 0
    finally:
        qm.shutdown()
