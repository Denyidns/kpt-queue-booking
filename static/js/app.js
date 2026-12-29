(() => {
  const CHAIR_SVG = `
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M7 4a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v7h1a1 1 0 0 1 1 1v2a2 2 0 0 1-2 2h-4v2h3a1 1 0 1 1 0 2H8a1 1 0 1 1 0-2h3v-2H7a2 2 0 0 1-2-2v-2a1 1 0 0 1 1-1h1V4zm2 0v7h6V4H9z"/>
    </svg>
  `;

  const PERSON_SVG = `
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="12" cy="8.5" r="4"/>
      <path d="M4.5 19.5c0-3.6 3.4-5.5 7.5-5.5s7.5 1.9 7.5 5.5"/>
    </svg>
  `;

  const RANDOM_STUDENTS = [
    ["Muhammad Rizky", "12210456"],
    ["Andi Saputra", "12210101"],
    ["Rian Wijaya", "12210102"],
    ["Budi Santoso", "12210103"],
    ["Siti Aminah", "12210201"],
    ["Citra Dewi", "12210404"],
    ["Dimas Pratama", "12210403"],
    ["Farah Nabila", "12210202"],
    ["Nadia Putri", "12210402"],
    ["Fajar Nugroho", "12210405"],
  ];

  const state = {
    rooms: [],
    confirmedAll: [],
    statusData: null,
    studentName: "Muhammad Rizky",
    studentNim: "12210456",
    activeTab: "confirmed",
    modalBookingMode: false,
    isBusy: false,
  };

  const $ = (id) => document.getElementById(id);

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function shortName(name) {
    const parts = String(name || "").trim().split(/\s+/);
    if (parts.length <= 1) return parts[0] || "-";
    return `${parts[0]} ${parts[1][0].toUpperCase()}.`;
  }

  function shortClock(ts) {
    if (!ts) return "-";
    const t = ts.split(" ")[1] || ts;
    return t.split(".")[0];
  }

  function nextAvailableSeat(room) {
    const taken = new Set(
      room.seats.filter((s) => s.occupied && !s.is_over_quota).map((s) => s.number)
    );
    for (let i = 1; i <= room.quota; i++) {
      if (!taken.has(i)) return i;
    }
    return null;
  }

  async function api(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  function showToast(msg, isOk) {
    const box = $("toastBox");
    box.textContent = msg;
    box.className = `toast ${isOk ? "ok" : "err"}`;
    box.classList.remove("hidden");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => box.classList.add("hidden"), 5000);
  }

  // Render Visual Seat Map Cards (2 columns)
  function renderSeatMapGrid() {
    const grid = $("seatmapGrid");
    if (!state.rooms.length) {
      grid.innerHTML = `<div class="card"><div class="empty-cell">Belum ada ruang/kelas terdaftar.</div></div>`;
      return;
    }

    grid.innerHTML = state.rooms.map((room, roomIdx) => {
      const nextSeat = nextAvailableSeat(room);
      let badgeHtml = `<span class="room-badge rb-avail">Sisa ${room.remaining} Kursi</span>`;
      if (room.has_collision) {
        badgeHtml = `<span class="room-badge rb-conflict">Bentrok (${room.duplicate_seats.length})</span>`;
      } else if (room.remaining === 0) {
        badgeHtml = `<span class="room-badge rb-full">Penuh</span>`;
      }

      const tilesHtml = room.seats.map((seat) => {
        if (seat.is_conflict) {
          const names = seat.occupants.map((o) => shortName(o.student_name)).join(", ");
          return `
            <div class="seat-tile conflict" title="BENTROK! ${seat.count} orang di Kursi #${seat.number}: ${esc(names)}">
              <div class="chair-circle">
                ${CHAIR_SVG}
                <span class="conflict-count">&times;${seat.count}</span>
              </div>
              <span class="seat-name">${esc(names)}</span>
              <span class="seat-sub">Kursi ${seat.number}</span>
            </div>
          `;
        }
        if (seat.occupied) {
          const occ = seat.occupants[0];
          return `
            <div class="seat-tile taken" title="${esc(occ?.student_name || "")} (${esc(occ?.queue_ticket || "")})">
              <div class="chair-circle">${CHAIR_SVG}</div>
              <span class="seat-name">${esc(shortName(occ?.student_name))}</span>
            </div>
          `;
        }
        const isNext = seat.number === nextSeat;
        return `
          <button type="button" class="seat-tile free ${isNext ? "next-seat" : ""}" data-book-room="${room.id}" title="Klik untuk booking Kursi ${seat.number} di ${esc(room.code)}">
            <div class="chair-circle">${CHAIR_SVG}</div>
            <span class="seat-name">Kursi ${seat.number}</span>
            <span class="seat-sub">(Kosong)</span>
          </button>
        `;
      }).join("");

      let bottomBtn = "";
      if (nextSeat === null) {
        bottomBtn = `<button type="button" class="btn-room-secondary" disabled>Kuota Penuh (0 Kursi)</button>`;
      } else if (roomIdx === 0) {
        bottomBtn = `
          <button type="button" class="btn-room-book" data-book-room="${room.id}">
            <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.9" width="15" height="15" aria-hidden="true">
              <path d="M10 3v9m0 0l-3.5-3.5M10 12l3.5-3.5M4 15.5h12" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
            Booking Kursi Ini
          </button>
        `;
      } else {
        bottomBtn = `
          <button type="button" class="btn-room-secondary" data-book-room="${room.id}">
            Sisa ${room.remaining} Kursi &mdash; Booking #${nextSeat}
          </button>
        `;
      }

      return `
        <article class="room-card ${room.has_collision ? "has-conflict" : ""}">
          <div class="room-card-head">
            <h3 class="room-title">${esc(room.code)}</h3>
            ${badgeHtml}
          </div>
          <div class="seat-tiles">${tilesHtml}</div>
          ${bottomBtn}
        </article>
      `;
    }).join("");

    grid.querySelectorAll("[data-book-room]").forEach((el) => {
      el.addEventListener("click", () => handleBook(Number(el.dataset.bookRoom), el));
    });
  }

  function syncRoomSelects() {
    const stressSel = $("stressRoomSelect");
    const modalSel = $("modalRoomSelect");
    const prevStress = stressSel.value;
    const opts = state.rooms.map((r) => `<option value="${r.id}">${esc(r.code)} (${r.quota} kursi)</option>`).join("");
    stressSel.innerHTML = opts;
    modalSel.innerHTML = opts;
    if (prevStress && state.rooms.some((r) => String(r.id) === prevStress)) {
      stressSel.value = prevStress;
    }
  }

  // Render Horizontal & Vertical FIFO Queue Pipelines + Integrity Box
  function renderPipelines() {
    const s = state.statusData;
    if (!s) return;
    const q = s.queue;
    const sum = s.summary;

    const busy = q.is_processing || q.queue_size > 0;
    $("liveDot").classList.toggle("busy", busy);
    $("liveLabel").textContent = busy ? "MEMPROSES" : "ONLINE";

    const mutexBanner = $("mutexBanner");
    mutexBanner.classList.toggle("locked", q.lock_held);
    $("mutexText").textContent = q.lock_held ? "LOCKED" : "ACTIVE";

    // Build 3 visible steps for both pipelines (live first, recent fallback)
    const steps = [];
    if (q.is_processing && q.active_name) {
      steps.push({
        label: "Lock Acquired:",
        name: q.active_name,
        meta: `${q.active_ticket} • Memegang Lock`,
        avClass: "av-red",
      });
    }
    if (Array.isArray(q.pending_items) && q.pending_items.length) {
      q.pending_items.slice(0, 4).forEach((p, idx) => {
        steps.push({
          label: `Antrean #${idx + 1}:`,
          name: p.student_name,
          meta: `${p.ticket_id} • Menunggu FIFO`,
          avClass: idx % 2 === 0 ? "av-amber" : "av-pink",
        });
      });
    }

    if (!steps.length) {
      if (Array.isArray(q.recent_pipeline) && q.recent_pipeline.length) {
        q.recent_pipeline.slice(0, 3).forEach((item, idx) => {
          steps.push({
            label: idx === 0 ? "Lock Acquired:" : `Antrean #${idx}:`,
            name: item.student_name,
            meta: `${item.ticket_id} • ${item.status === "CONFIRMED" ? `Kursi #${item.seat_number}` : "Ditolak"}`,
            avClass: idx === 0 ? "av-red" : idx === 1 ? "av-amber" : "av-pink",
          });
        });
      } else if (state.confirmedAll.length) {
        state.confirmedAll.slice(0, 3).forEach((row, idx) => {
          steps.push({
            label: idx === 0 ? "Lock Acquired:" : `Antrean #${idx}:`,
            name: row.student_name,
            meta: `${row.queue_ticket} • ${row.room_code} (#${row.seat_number})`,
            avClass: idx === 0 ? "av-red" : idx === 1 ? "av-amber" : "av-pink",
          });
        });
      }
    }

    // Horizontal pipeline
    const s0 = steps[0] || { label: "Lock Acquired:", name: "Menunggu..." };
    const s1 = steps[1] || { name: "Kosong" };
    const s2 = steps[2] || { name: "Kosong" };
    $("hpLockLabel").textContent = s0.label;
    $("hpLockName").textContent = s0.name;
    $("hpQ1Name").textContent = s1.name;
    $("hpQ2Name").textContent = s2.name;

    const hpIcon = $("hpResultIcon");
    if (sum.has_collision) {
      hpIcon.className = "check-circle conflict";
      hpIcon.innerHTML = "!";
    } else {
      hpIcon.className = "check-circle";
      hpIcon.innerHTML = "&#10003;";
    }

    // Vertical timeline
    const vt = $("verticalTimeline");
    if (!steps.length) {
      vt.innerHTML = `<div class="empty-cell">Antrean kosong — klik kursi hijau atau jalankan tes tabrakan.</div>`;
    } else {
      vt.innerHTML = steps.slice(0, 4).map((st) => `
        <div class="vt-item">
          <div class="avatar ${st.avClass}">${PERSON_SVG}</div>
          <div class="vt-text">
            <strong>${esc(st.label)}</strong>
            <span>${esc(st.name)}</span>
            <small>${esc(st.meta)}</small>
          </div>
        </div>
      `).join("");
    }

    // Integrity box
    const iBox = $("integrityBox");
    const iIcon = $("integrityIcon");
    const iMsg = $("integrityMessage");
    if (sum.has_collision) {
      iBox.className = "integrity-box conflict";
      iIcon.innerHTML = "!";
      iMsg.textContent = `Conflict: ${sum.total_conflicts} nomor kursi terpakai ganda!`;
    } else {
      iBox.className = "integrity-box safe";
      iIcon.innerHTML = "&#10003;";
      iMsg.textContent = "Success: Lock safely released, 0 race conditions!";
    }
  }

  // Render Confirmed Table
  function renderConfirmedTable() {
    $("confirmedCount").textContent = state.confirmedAll.length;
    const body = $("confirmedBody");
    if (!state.confirmedAll.length) {
      body.innerHTML = `<tr><td colspan="5" class="empty-cell">Belum ada mahasiswa yang terkonfirmasi.</td></tr>`;
      return;
    }

    const conflictKeys = new Set();
    state.rooms.forEach((r) => {
      r.duplicate_seats.forEach((sn) => conflictKeys.add(`${r.id}:${sn}`));
    });

    body.innerHTML = state.confirmedAll.map((row, idx) => {
      const isConflict = conflictKeys.has(`${row.room_id}:${row.seat_number}`);
      return `
        <tr class="${isConflict ? "row-conflict" : ""}">
          <td>${idx + 1}</td>
          <td><strong>${esc(row.student_name)}</strong></td>
          <td>${esc(row.room_code)}</td>
          <td>
            <span class="status-chip ${isConflict ? "status-bad" : "status-ok"}">${isConflict ? "Bentrok" : "Sukses"}</span>
            - Kursi #${row.seat_number}
          </td>
          <td class="mono">${esc(shortClock(row.created_at))}</td>
        </tr>
      `;
    }).join("");
  }

  function renderLogs(logs) {
    const list = $("logsList");
    if (!logs.length) {
      list.innerHTML = `<div class="empty-cell">Belum ada log aktivitas.</div>`;
      return;
    }
    list.innerHTML = logs.map((l) => `
      <div class="log-item log-${esc(l.event_type)}">
        <span class="log-tag">${esc(l.event_type)}</span>
        <div>
          <div>${esc(l.message)}</div>
          <div class="log-meta">${esc(shortClock(l.created_at))} • ${esc(l.thread_name)} • tiket: ${esc(l.ticket_id)}</div>
        </div>
      </div>
    `).join("");
  }

  // API Fetchers
  async function fetchRooms() {
    const { ok, data } = await api("/api/rooms");
    if (ok) {
      state.rooms = data.rooms || [];
      state.confirmedAll = data.confirmed_all || [];
      renderSeatMapGrid();
      renderConfirmedTable();
      syncRoomSelects();
      renderPipelines();
    }
  }

  async function fetchStatus() {
    const { ok, data } = await api("/api/status");
    if (ok) {
      state.statusData = data;
      renderPipelines();
    }
  }

  async function fetchLogs() {
    const { ok, data } = await api("/api/logs?limit=80");
    if (ok) renderLogs(data.logs || []);
  }

  async function refreshAll() {
    await Promise.all([fetchRooms(), fetchStatus()]);
    if (state.activeTab === "logs") await fetchLogs();
  }

  // Handlers
  async function handleBook(roomId, triggerEl, customName, customNim) {
    if (triggerEl) triggerEl.disabled = true;
    try {
      const { ok, data } = await api("/api/bookings", {
        method: "POST",
        body: JSON.stringify({
          room_id: roomId,
          student_name: customName || state.studentName,
          student_nim: customNim || state.studentNim,
        }),
      });
      if (ok && data.booking) {
        showToast(
          `Sukses! ${data.booking.student_name} masuk ke Kursi #${data.booking.seat_number} di ${data.booking.room_code} (Tiket ${data.booking.ticket_id}).`,
          true
        );
      } else {
        const msg = (data.booking && data.booking.message) || data.error || "Kuota habis.";
        showToast(`Ditolak: ${msg}`, false);
      }
      await refreshAll();
    } finally {
      if (triggerEl) triggerEl.disabled = false;
    }
  }

  function updateStressButton() {
    const count = $("stressCountSelect").value;
    const mode = $("stressModeSelect").value;
    const btn = $("btnRunCollision");
    if (mode === "unsafe") {
      btn.classList.add("unsafe");
      btn.innerHTML = `<span>&#9888;</span> Uji Race Condition (${count} Request Tanpa Lock)`;
    } else {
      btn.classList.remove("unsafe");
      btn.innerHTML = `<span>&#9889;</span> Uji Simulasi Rebutan ${count} Request`;
    }
  }

  async function runCollision() {
    if (state.isBusy) return;
    const roomId = Number($("stressRoomSelect").value || (state.rooms[0] && state.rooms[0].id));
    const count = Number($("stressCountSelect").value);
    const mode = $("stressModeSelect").value;
    if (!roomId) return;

    state.isBusy = true;
    const btn = $("btnRunCollision");
    const sumEl = $("stressSummaryInline");
    btn.disabled = true;
    btn.textContent = `Menembak ${count} Request...`;
    sumEl.className = "stress-summary";
    sumEl.classList.remove("hidden");
    sumEl.textContent = `Mengirim ${count} thread serentak...`;

    const fastPoll = setInterval(fetchStatus, 130);
    try {
      const { ok, data } = await api("/api/test-collision", {
        method: "POST",
        body: JSON.stringify({
          room_id: roomId,
          count,
          mode,
          reset_first: true,
          delay_ms: 85,
        }),
      });
      if (ok) {
        if (data.has_collision) {
          sumEl.className = "stress-summary conflict";
          sumEl.textContent = `BENTROK! Kursi [${data.duplicate_seats.join(", ")}] ganda (${data.confirmed_count}/${data.quota} masuk) • ${data.elapsed_ms} ms`;
        } else {
          sumEl.className = "stress-summary safe";
          sumEl.textContent = `AMAN! ${data.confirmed_count}/${data.quota} kursi unik, ${data.rejected_count} ditolak, 0 tabrakan • ${data.elapsed_ms} ms`;
        }
      } else {
        sumEl.className = "stress-summary conflict";
        sumEl.textContent = data.error || "Tes gagal.";
      }
      await refreshAll();
    } finally {
      clearInterval(fastPoll);
      state.isBusy = false;
      btn.disabled = false;
      updateStressButton();
    }
  }

  function openStudentModal(forBooking) {
    state.modalBookingMode = forBooking;
    $("inputActiveName").value = state.studentName;
    $("inputActiveNim").value = state.studentNim;
    $("studentModalTitle").textContent = forBooking ? "Booking Kursi via Antrean FIFO" : "Identitas Mahasiswa Aktif";
    $("modalRoomField").classList.toggle("hidden", !forBooking);
    $("btnStudentSubmit").textContent = forBooking ? "Booking Sekarang" : "Simpan";
    $("studentModal").classList.remove("hidden");
  }

  function bindEvents() {
    $("stressCountSelect").addEventListener("change", updateStressButton);
    $("stressModeSelect").addEventListener("change", updateStressButton);
    $("btnRunCollision").addEventListener("click", runCollision);

    $("btnResetAll").addEventListener("click", async () => {
      await api("/api/reset-all", { method: "POST" });
      $("stressSummaryInline").classList.add("hidden");
      showToast("Seluruh data booking telah di-reset.", true);
      await refreshAll();
    });

    // Tabs
    $("tabConfirmed").addEventListener("click", () => {
      state.activeTab = "confirmed";
      $("tabConfirmed").classList.add("active");
      $("tabLogs").classList.remove("active");
      $("confirmedWrap").classList.remove("hidden");
      $("logsWrap").classList.add("hidden");
      $("lowerTableTitle").textContent = "Daftar Antrean Terkonfirmasi";
    });

    $("tabLogs").addEventListener("click", () => {
      state.activeTab = "logs";
      $("tabLogs").classList.add("active");
      $("tabConfirmed").classList.remove("active");
      $("logsWrap").classList.remove("hidden");
      $("confirmedWrap").classList.add("hidden");
      $("lowerTableTitle").textContent = "Log Aktivitas Queue & Lock";
      fetchLogs();
    });

    // Student / quick booking modal
    $("btnEditStudent").addEventListener("click", () => openStudentModal(false));
    $("btnQuickBookModal").addEventListener("click", () => openStudentModal(true));
    $("btnCloseStudentModal").addEventListener("click", () => $("studentModal").classList.add("hidden"));
    $("studentModal").addEventListener("click", (e) => {
      if (e.target === $("studentModal")) $("studentModal").classList.add("hidden");
    });

    $("btnRandomStudent").addEventListener("click", () => {
      const [n, nim] = RANDOM_STUDENTS[Math.floor(Math.random() * RANDOM_STUDENTS.length)];
      $("inputActiveName").value = n;
      $("inputActiveNim").value = nim;
    });

    $("studentForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const name = $("inputActiveName").value.trim() || "Mahasiswa";
      const nim = $("inputActiveNim").value.trim() || "-";
      state.studentName = name;
      state.studentNim = nim;
      $("navStudentName").textContent = name;
      $("navStudentNim").textContent = nim;
      $("studentModal").classList.add("hidden");
      if (state.modalBookingMode) {
        const roomId = Number($("modalRoomSelect").value);
        await handleBook(roomId, null, name, nim);
      } else {
        showToast(`Identitas aktif diganti ke ${name} (${nim}).`, true);
      }
    });

    // Add Room Modal
    const rModal = $("addRoomModal");
    $("btnOpenAddRoom").addEventListener("click", () => rModal.classList.remove("hidden"));
    $("btnCloseAddRoom").addEventListener("click", () => rModal.classList.add("hidden"));
    $("btnCancelAddRoom").addEventListener("click", () => rModal.classList.add("hidden"));
    rModal.addEventListener("click", (e) => { if (e.target === rModal) rModal.classList.add("hidden"); });

    $("addRoomForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const { ok, data } = await api("/api/rooms", {
        method: "POST",
        body: JSON.stringify({
          code: $("newRoomCode").value.trim(),
          name: $("newRoomName").value.trim(),
          quota: Number($("newRoomQuota").value),
        }),
      });
      if (!ok) {
        alert(data.error || "Gagal menambah ruang.");
        return;
      }
      $("addRoomForm").reset();
      $("newRoomQuota").value = "5";
      rModal.classList.add("hidden");
      showToast(`Ruang "${data.room.code}" berhasil ditambahkan.`, true);
      await refreshAll();
    });
  }

  bindEvents();
  updateStressButton();
  refreshAll();
  setInterval(() => {
    fetchStatus();
    if (state.activeTab === "logs") fetchLogs();
  }, 1800);
})();
