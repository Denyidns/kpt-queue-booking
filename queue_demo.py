"""
queue_demo.py — Modul Inti KPT Pertemuan 4: Queue & Mutual Exclusion.

Konsep yang didemonstrasikan:
1. `queue.Queue` (FIFO):
   Semua permintaan booking yang datang bersamaan dimasukkan ke dalam antrean FIFO
   sehingga urutan layanan adil (First-In, First-Out).
2. `threading.Lock` (Mutual Exclusion):
   Worker thread WAJIB memegang Lock sebelum memasuki *critical section*:
   (baca jumlah kursi terisi -> tentukan nomor kursi berikutnya -> simpan ke SQLite).
   Dengan begitu TIDAK PERNAH ada 2 orang yang mendapat nomor kursi sama atau melebihi kuota.
3. Perbandingan Mode Race Condition (`mode="unsafe"`):
   Untuk keperluan demo kelas KPT, tersedia fungsi simulasi tanpa Queue & tanpa Lock
   menggunakan `threading.Barrier` agar bentrokan request (duplicate seat / overbooking)
   terlihat jelas ketika dibandingkan dengan mode `safe`.

File ini bisa diimpor oleh `app.py` (Flask) MAUPUN dijalankan langsung di terminal:
    python queue_demo.py
"""

from __future__ import annotations

import itertools
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import database

SAMPLE_NAMES = [
    "Aditya Pratama",
    "Siti Rahmawati",
    "Budi Santoso",
    "Nadia Putri",
    "Rizky Kurniawan",
    "Dewi Lestari",
    "Fajar Nugroho",
    "Aulia Zahra",
    "Dimas Saputra",
    "Intan Permata",
    "Galih Ramadhan",
    "Tiara Melani",
    "Hendra Wijaya",
    "Larasati Kusuma",
    "Bagas Mahendra",
    "Citra Ayu",
    "Ilham Akbar",
    "Rani Oktaviani",
    "Yoga Setiawan",
    "Putri Maharani",
    "Arif Hidayat",
    "Nabila Sari",
    "Taufik Ismail",
    "Maya Puspita",
    "Reza Fahlevi",
    "Dina Kartika",
    "Farhan Maulana",
    "Salsa Bila",
    "Eko Prasetyo",
    "Wulan Dari",
]


@dataclass
class BookingRequest:
    ticket_id: str
    room_id: int
    student_name: str
    student_nim: str
    simulate_delay: float = 0.0
    enqueued_at: float = field(default_factory=time.perf_counter)
    done_event: threading.Event = field(default_factory=threading.Event)
    result: dict[str, Any] | None = None


class BookingQueueManager:
    """
    Pengelola antrean booking berbasis `queue.Queue` dan `threading.Lock`.

    Alur kerja:
        [Thread HTTP / Client] --enqueue()--> [queue.Queue (FIFO)]
                                                       |
                                                       v
                                          [BookingWorker Thread]
                                                       |
                                               acquire(self.lock)
                                           ┌───────────────────────┐
                                           │   CRITICAL SECTION    │
                                           │ 1. Cek kuota di DB    │
                                           │ 2. Hitung nomor kursi │
                                           │ 3. INSERT ke SQLite   │
                                           └───────────────────────┘
                                               release(self.lock)
    """

    def __init__(self, db_path: str = database.DEFAULT_DB_PATH, worker_name: str = "BookingWorker-1") -> None:
        self.db_path = db_path
        self.worker_name = worker_name
        self.booking_queue: queue.Queue[BookingRequest | None] = queue.Queue()
        self.lock = threading.Lock()  # Mutual Exclusion Lock untuk critical section
        self._ticket_counter = itertools.count(1)
        self._state_lock = threading.Lock()

        # Statistik & status live untuk ditampilkan pada dashboard
        self._stop_event = threading.Event()
        self._is_processing = False
        self._lock_held = False
        self._active_ticket: str | None = None
        self._active_name: str | None = None
        self._pending_snapshot: list[dict[str, Any]] = []
        self._recent_pipeline: list[dict[str, Any]] = []
        self._total_enqueued = 0
        self._total_processed = 0
        self._total_confirmed = 0
        self._total_rejected = 0

        self._worker = threading.Thread(target=self._worker_loop, name=self.worker_name, daemon=True)
        self._worker.start()

    def _next_ticket(self) -> str:
        with self._state_lock:
            num = next(self._ticket_counter)
            self._total_enqueued += 1
        return f"Q-{num:04d}"

    def get_status(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "worker_name": self.worker_name,
                "worker_alive": self._worker.is_alive(),
                "queue_size": self.booking_queue.qsize(),
                "is_processing": self._is_processing,
                "lock_held": self._lock_held,
                "lock_state": "ACTIVE" if not self._lock_held else "LOCKED",
                "active_ticket": self._active_ticket,
                "active_name": self._active_name,
                "pending_items": list(self._pending_snapshot[:8]),
                "recent_pipeline": list(self._recent_pipeline[:6]),
                "total_enqueued": self._total_enqueued,
                "total_processed": self._total_processed,
                "total_confirmed": self._total_confirmed,
                "total_rejected": self._total_rejected,
            }

    def enqueue_booking(
        self,
        room_id: int,
        student_name: str,
        student_nim: str = "-",
        simulate_delay: float = 0.0,
        wait: bool = True,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        clean_name = student_name.strip()
        clean_nim = student_nim.strip() or "-"
        ticket_id = self._next_ticket()
        caller_thread = threading.current_thread().name

        req = BookingRequest(
            ticket_id=ticket_id,
            room_id=room_id,
            student_name=clean_name,
            student_nim=clean_nim,
            simulate_delay=simulate_delay,
        )

        # Catat snapshot antrean agar UI Pipa Antrean Real-time menampilkan urutan FIFO
        with self._state_lock:
            self._pending_snapshot.append(
                {
                    "ticket_id": ticket_id,
                    "student_name": clean_name,
                    "room_id": room_id,
                }
            )

        # Masukkan ke antrean FIFO
        self.booking_queue.put(req)
        queue_pos = self.booking_queue.qsize()
        database.add_log(
            event_type="ENQUEUE",
            message=f"{clean_name} masuk antrean (posisi ~{queue_pos}).",
            room_id=room_id,
            ticket_id=ticket_id,
            thread_name=caller_thread,
            db_path=self.db_path,
        )

        if not wait:
            return {
                "status": "QUEUED",
                "ticket_id": ticket_id,
                "queue_position": queue_pos,
                "message": f"Permintaan {clean_name} masuk ke antrean dengan tiket {ticket_id}.",
            }

        completed = req.done_event.wait(timeout=timeout)
        if not completed or req.result is None:
            return {
                "status": "TIMEOUT",
                "ticket_id": ticket_id,
                "message": "Waktu tunggu antrean habis.",
            }
        return req.result

    def _worker_loop(self) -> None:
        """Worker thread tunggal yang memproses antrean secara berurutan (FIFO)."""
        while not self._stop_event.is_set():
            item = self.booking_queue.get()
            if item is None:
                self.booking_queue.task_done()
                break

            try:
                with self._state_lock:
                    self._pending_snapshot = [
                        p for p in self._pending_snapshot if p["ticket_id"] != item.ticket_id
                    ]
                    self._is_processing = True
                    self._active_ticket = item.ticket_id
                    self._active_name = item.student_name

                result = self._process_with_lock(item)
                item.result = result

                with self._state_lock:
                    self._total_processed += 1
                    if result["status"] == "CONFIRMED":
                        self._total_confirmed += 1
                    elif result["status"] == "REJECTED":
                        self._total_rejected += 1
                    self._recent_pipeline.insert(
                        0,
                        {
                            "ticket_id": item.ticket_id,
                            "student_name": item.student_name,
                            "room_code": result.get("room_code", ""),
                            "status": result["status"],
                            "seat_number": result.get("seat_number"),
                            "note": (
                                f"Mendapatkan Lock -> Kursi #{result['seat_number']} Sukses!"
                                if result["status"] == "CONFIRMED"
                                else "Mendapatkan Lock -> Kuota Penuh (Ditolak)"
                            ),
                        },
                    )
                    self._recent_pipeline = self._recent_pipeline[:8]
            except Exception as exc:  # pragma: no cover - defensive guard
                item.result = {
                    "status": "ERROR",
                    "ticket_id": item.ticket_id,
                    "student_name": item.student_name,
                    "message": f"Terjadi kesalahan worker: {exc}",
                }
            finally:
                with self._state_lock:
                    self._is_processing = False
                    self._active_ticket = None
                    self._active_name = None
                item.done_event.set()
                self.booking_queue.task_done()

    def _process_with_lock(self, req: BookingRequest) -> dict[str, Any]:
        """Critical Section yang dilindungi oleh `threading.Lock`."""
        with self.lock:
            with self._state_lock:
                self._lock_held = True
            database.add_log(
                event_type="LOCK_ACQUIRE",
                message=f"Lock dikunci untuk memproses {req.student_name}.",
                room_id=req.room_id,
                ticket_id=req.ticket_id,
                thread_name=self.worker_name,
                db_path=self.db_path,
            )

            try:
                if req.simulate_delay > 0:
                    time.sleep(req.simulate_delay)

                conn = database.get_connection(self.db_path)
                try:
                    room = conn.execute(
                        "SELECT id, code, name, quota FROM rooms WHERE id = ?",
                        (req.room_id,),
                    ).fetchone()
                    if room is None:
                        return {
                            "status": "ERROR",
                            "ticket_id": req.ticket_id,
                            "student_name": req.student_name,
                            "message": "Ruang/kelas tidak ditemukan.",
                        }

                    quota = int(room["quota"])
                    occupied_rows = conn.execute(
                        """
                        SELECT seat_number FROM bookings
                        WHERE room_id = ? AND status = 'CONFIRMED' AND seat_number IS NOT NULL
                        """,
                        (req.room_id,),
                    ).fetchall()
                    occupied_seats = {int(r["seat_number"]) for r in occupied_rows}

                    elapsed_ms = round((time.perf_counter() - req.enqueued_at) * 1000, 1)
                    ts = database.now_iso()

                    if len(occupied_seats) >= quota:
                        note = f"Kuota penuh ({quota}/{quota} kursi terisi)."
                        conn.execute(
                            """
                            INSERT INTO bookings
                            (room_id, seat_number, student_name, student_nim, status,
                             queue_ticket, worker_name, mode, note, created_at)
                            VALUES (?, NULL, ?, ?, 'REJECTED', ?, ?, 'SAFE_LOCK', ?, ?)
                            """,
                            (
                                req.room_id,
                                req.student_name,
                                req.student_nim,
                                req.ticket_id,
                                self.worker_name,
                                note,
                                ts,
                            ),
                        )
                        conn.execute(
                            """
                            INSERT INTO logs
                            (room_id, event_type, message, ticket_id, thread_name, created_at)
                            VALUES (?, 'REJECTED', ?, ?, ?, ?)
                            """,
                            (
                                req.room_id,
                                f"{req.student_name} ditolak — kuota {room['code']} penuh ({quota}/{quota}).",
                                req.ticket_id,
                                self.worker_name,
                                ts,
                            ),
                        )
                        conn.commit()
                        return {
                            "status": "REJECTED",
                            "mode": "SAFE_LOCK",
                            "ticket_id": req.ticket_id,
                            "room_id": req.room_id,
                            "room_code": room["code"],
                            "student_name": req.student_name,
                            "student_nim": req.student_nim,
                            "seat_number": None,
                            "elapsed_ms": elapsed_ms,
                            "message": note,
                            "created_at": ts,
                        }

                    # Pilih nomor kursi terkecil yang tersedia (1..quota)
                    seat_number = next(s for s in range(1, quota + 1) if s not in occupied_seats)
                    note = f"Mendapat Kursi #{seat_number} secara aman via Queue + Lock."

                    conn.execute(
                        """
                        INSERT INTO bookings
                        (room_id, seat_number, student_name, student_nim, status,
                         queue_ticket, worker_name, mode, note, created_at)
                        VALUES (?, ?, ?, ?, 'CONFIRMED', ?, ?, 'SAFE_LOCK', ?, ?)
                        """,
                        (
                            req.room_id,
                            seat_number,
                            req.student_name,
                            req.student_nim,
                            req.ticket_id,
                            self.worker_name,
                            note,
                            ts,
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO logs
                        (room_id, event_type, message, ticket_id, thread_name, created_at)
                        VALUES (?, 'BOOKED', ?, ?, ?, ?)
                        """,
                        (
                            req.room_id,
                            f"{req.student_name} BERHASIL mendapat Kursi #{seat_number} di {room['code']} ({len(occupied_seats)+1}/{quota}).",
                            req.ticket_id,
                            self.worker_name,
                            ts,
                        ),
                    )
                    conn.commit()
                    return {
                        "status": "CONFIRMED",
                        "mode": "SAFE_LOCK",
                        "ticket_id": req.ticket_id,
                        "room_id": req.room_id,
                        "room_code": room["code"],
                        "student_name": req.student_name,
                        "student_nim": req.student_nim,
                        "seat_number": seat_number,
                        "elapsed_ms": elapsed_ms,
                        "message": note,
                        "created_at": ts,
                    }
                finally:
                    conn.close()
            finally:
                with self._state_lock:
                    self._lock_held = False
                database.add_log(
                    event_type="LOCK_RELEASE",
                    message=f"Lock dilepas setelah selesai memproses {req.student_name}.",
                    room_id=req.room_id,
                    ticket_id=req.ticket_id,
                    thread_name=self.worker_name,
                    db_path=self.db_path,
                )

    def _unsafe_direct_booking(
        self,
        room_id: int,
        student_name: str,
        student_nim: str,
        ticket_id: str,
        barrier: threading.Barrier,
        delay_seconds: float,
    ) -> dict[str, Any]:
        """
        SIMULASI BUG RACE CONDITION (tanpa Queue & tanpa Lock).
        Semua thread sengaja disinkronkan dengan Barrier agar membaca database
        pada saat bersamaan sebelum menulis -> menimbulkan kursi ganda / overbooking.
        """
        thread_name = threading.current_thread().name
        started = time.perf_counter()

        # Tunggu semua thread tiba agar bentrokan terjadi secara bersamaan
        barrier.wait(timeout=10.0)

        conn = database.get_connection(self.db_path)
        try:
            room = conn.execute(
                "SELECT id, code, name, quota FROM rooms WHERE id = ?",
                (room_id,),
            ).fetchone()
            if room is None:
                return {"status": "ERROR", "ticket_id": ticket_id, "message": "Ruang tidak ditemukan."}

            quota = int(room["quota"])
            # CRITICAL SECTION TANPA LOCK: semua thread membaca count yang sama!
            current_count = conn.execute(
                "SELECT COUNT(*) FROM bookings WHERE room_id = ? AND status = 'CONFIRMED'",
                (room_id,),
            ).fetchone()[0]
        finally:
            conn.close()

        # Simulasi jeda I/O atau validasi di tengah critical section (memicu context switch)
        if delay_seconds > 0:
            time.sleep(delay_seconds)

        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        ts = database.now_iso()

        if current_count >= quota:
            note = "Kuota terbaca penuh (tanpa Lock)."
            conn = database.get_connection(self.db_path)
            try:
                conn.execute(
                    """
                    INSERT INTO bookings
                    (room_id, seat_number, student_name, student_nim, status,
                     queue_ticket, worker_name, mode, note, created_at)
                    VALUES (?, NULL, ?, ?, 'REJECTED', ?, ?, 'UNSAFE_RACE', ?, ?)
                    """,
                    (room_id, student_name, student_nim, ticket_id, thread_name, note, ts),
                )
                conn.commit()
            finally:
                conn.close()
            return {
                "status": "REJECTED",
                "mode": "UNSAFE_RACE",
                "ticket_id": ticket_id,
                "room_id": room_id,
                "room_code": room["code"],
                "student_name": student_name,
                "student_nim": student_nim,
                "seat_number": None,
                "elapsed_ms": elapsed_ms,
                "message": note,
                "created_at": ts,
            }

        # Semua thread menghitung nomor kursi berdasarkan data basi (stale read)!
        seat_number = current_count + 1
        note = f"Dibooking TANPA Lock (baca count={current_count}) -> rawan bentrok kursi #{seat_number}."

        conn = database.get_connection(self.db_path)
        try:
            conn.execute(
                """
                INSERT INTO bookings
                (room_id, seat_number, student_name, student_nim, status,
                 queue_ticket, worker_name, mode, note, created_at)
                VALUES (?, ?, ?, ?, 'CONFIRMED', ?, ?, 'UNSAFE_RACE', ?, ?)
                """,
                (room_id, seat_number, student_name, student_nim, ticket_id, thread_name, note, ts),
            )
            conn.execute(
                """
                INSERT INTO logs
                (room_id, event_type, message, ticket_id, thread_name, created_at)
                VALUES (?, 'RACE_CONFLICT', ?, ?, ?, ?)
                """,
                (
                    room_id,
                    f"[TANPA LOCK] {student_name} membaca terisi={current_count}, menulis Kursi #{seat_number}!",
                    ticket_id,
                    thread_name,
                    ts,
                ),
            )
            conn.commit()
        finally:
            conn.close()

        return {
            "status": "CONFIRMED",
            "mode": "UNSAFE_RACE",
            "ticket_id": ticket_id,
            "room_id": room_id,
            "room_code": room["code"],
            "student_name": student_name,
            "student_nim": student_nim,
            "seat_number": seat_number,
            "elapsed_ms": elapsed_ms,
            "message": note,
            "created_at": ts,
        }

    def run_collision_test(
        self,
        room_id: int,
        num_requests: int = 12,
        mode: str = "safe",
        reset_first: bool = True,
        delay_ms: int = 60,
    ) -> dict[str, Any]:
        """Menjalankan simulasi tabrakan N request bersamaan pada 1 ruang/kelas."""
        mode = mode.lower().strip()
        if mode not in {"safe", "unsafe"}:
            raise ValueError("mode harus 'safe' atau 'unsafe'")

        num_requests = max(2, min(int(num_requests), 30))
        delay_seconds = max(0.0, min(delay_ms / 1000.0, 0.5))

        if reset_first:
            database.reset_room(room_id, db_path=self.db_path)

        room_before = database.get_room_detail(room_id, db_path=self.db_path)
        if room_before is None:
            raise ValueError("Ruang/kelas tidak ditemukan")

        label = "Queue + Lock (AMAN)" if mode == "safe" else "Tanpa Lock (RACE CONDITION)"
        database.add_log(
            event_type="STRESS_TEST",
            message=f"Mulai tes tabrakan {num_requests} request bersamaan di {room_before['code']} — Mode: {label}.",
            room_id=room_id,
            ticket_id="-",
            thread_name="StressRunner",
            db_path=self.db_path,
        )

        # Pilih nama mahasiswa unik untuk simulasi
        participants = [
            (
                SAMPLE_NAMES[i] if i < len(SAMPLE_NAMES) else f"Mahasiswa #{i + 1}",
                f"2410{room_id:02d}{i + 1:03d}",
            )
            for i in range(num_requests)
        ]

        results: list[dict[str, Any] | None] = [None] * num_requests
        barrier = threading.Barrier(num_requests)
        started_all = time.perf_counter()

        def worker_client(idx: int, name: str, nim: str) -> None:
            if mode == "safe":
                # Semua thread menembak enqueue pada milidetik yang sama
                barrier.wait(timeout=10.0)
                results[idx] = self.enqueue_booking(
                    room_id=room_id,
                    student_name=name,
                    student_nim=nim,
                    simulate_delay=delay_seconds,
                    wait=True,
                )
            else:
                ticket_id = f"RACE-{idx + 1:02d}"
                results[idx] = self._unsafe_direct_booking(
                    room_id=room_id,
                    student_name=name,
                    student_nim=nim,
                    ticket_id=ticket_id,
                    barrier=barrier,
                    delay_seconds=max(delay_seconds, 0.05),
                )

        threads = [
            threading.Thread(
                target=worker_client,
                args=(i, name, nim),
                name=f"Client-{i + 1:02d}",
                daemon=True,
            )
            for i, (name, nim) in enumerate(participants)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30.0)

        elapsed_total_ms = round((time.perf_counter() - started_all) * 1000, 1)
        room_after = database.get_room_detail(room_id, db_path=self.db_path)
        assert room_after is not None

        clean_results = [r for r in results if r is not None]
        # Urutkan sesuai waktu konfirmasi / tiket
        clean_results.sort(key=lambda r: (r.get("seat_number") is None, r.get("seat_number") or 999, r.get("ticket_id", "")))

        confirmed_count = sum(1 for r in clean_results if r["status"] == "CONFIRMED")
        rejected_count = sum(1 for r in clean_results if r["status"] == "REJECTED")
        duplicate_seats = room_after["duplicate_seats"]
        overbooked = room_after["overbooked"]
        has_collision = len(duplicate_seats) > 0 or overbooked

        verdict = (
            f"AMAN — 0 kursi bentrok, {room_after['confirmed_count']}/{room_after['quota']} kursi terisi unik."
            if not has_collision
            else f"BENTROK TERDETEKSI — {len(duplicate_seats)} nomor kursi dipakai ganda ({duplicate_seats}), "
            f"total masuk {room_after['confirmed_count']}/{room_after['quota']}!"
        )
        database.add_log(
            event_type="STRESS_TEST" if not has_collision else "RACE_CONFLICT",
            message=f"Hasil tes tabrakan {room_after['code']} ({label}): {verdict} ({elapsed_total_ms} ms)",
            room_id=room_id,
            ticket_id="-",
            thread_name="StressRunner",
            db_path=self.db_path,
        )

        return {
            "mode": mode,
            "mode_label": label,
            "room_id": room_id,
            "room_code": room_after["code"],
            "room_name": room_after["name"],
            "quota": room_after["quota"],
            "total_requests": num_requests,
            "confirmed_count": confirmed_count,
            "rejected_count": rejected_count,
            "duplicate_seats": duplicate_seats,
            "overbooked": overbooked,
            "has_collision": has_collision,
            "integrity_status": "AMAN" if not has_collision else "BENTROK",
            "verdict": verdict,
            "elapsed_ms": elapsed_total_ms,
            "results": clean_results,
            "room": room_after,
        }

    def shutdown(self) -> None:
        self._stop_event.set()
        self.booking_queue.put(None)
        self._worker.join(timeout=3.0)


def _run_cli_demo() -> None:
    """Demo standalone di terminal: `python queue_demo.py`."""
    import tempfile
    import os

    print("=" * 68)
    print("  DEMO KPT PERTEMUAN 4 — Queue & Mutual Exclusion (queue_demo.py)")
    print("=" * 68)

    fd, temp_db = tempfile.mkstemp(prefix="kpt_queue_demo_", suffix=".db")
    os.close(fd)
    try:
        database.init_db(temp_db)
        manager = BookingQueueManager(db_path=temp_db)
        room = database.list_rooms(db_path=temp_db)[0]
        print(f"\nRuang uji : {room['code']} — {room['name']} (Kuota: {room['quota']} kursi)")

        print("\n[1] TES TABRAKAN — TANPA LOCK (Race Condition):")
        unsafe_res = manager.run_collision_test(room["id"], num_requests=10, mode="unsafe", reset_first=True, delay_ms=80)
        print(f"    Total request : {unsafe_res['total_requests']}")
        print(f"    Berhasil masuk: {unsafe_res['confirmed_count']} (kuota {unsafe_res['quota']})")
        print(f"    Kursi bentrok : {unsafe_res['duplicate_seats']}")
        print(f"    Vonis         : {unsafe_res['verdict']}")

        print("\n[2] TES TABRAKAN — DENGAN QUEUE + THREADING.LOCK (Aman):")
        safe_res = manager.run_collision_test(room["id"], num_requests=10, mode="safe", reset_first=True, delay_ms=30)
        print(f"    Total request : {safe_res['total_requests']}")
        print(f"    Berhasil masuk: {safe_res['confirmed_count']} | Ditolak: {safe_res['rejected_count']}")
        print(f"    Kursi bentrok : {safe_res['duplicate_seats']}")
        print(f"    Vonis         : {safe_res['verdict']}")
        print("\n    Daftar penerima kursi (Mode Aman):")
        for item in safe_res["results"]:
            if item["status"] == "CONFIRMED":
                print(f"      - Kursi #{item['seat_number']} | {item['ticket_id']} | {item['student_name']}")
        manager.shutdown()
    finally:
        for suffix in ("", "-wal", "-shm"):
            p = temp_db + suffix
            if os.path.exists(p):
                os.remove(p)

    print("\n" + "=" * 68)
    print("  Demo selesai. Jalankan `python app.py` untuk versi Web Flask.")
    print("=" * 68)


if __name__ == "__main__":
    _run_cli_demo()
