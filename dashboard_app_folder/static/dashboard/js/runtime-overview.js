  function renderTotalsBarEl(containerEl, top) {
    const run = Number(top.run_seconds || 0);
    const idle = Number(top.idle_seconds || 0);
    const stop = Number(top.stop_seconds || 0);

    const ws = new Date(top.window_start).getTime();
    const we = new Date(top.window_end).getTime();
    const windowSeconds = Math.max(1, Number(top.adjusted_window_seconds) || (we - ws) / 1000);

    const known = run + idle + stop;
    const gap = Math.max(0, windowSeconds - known);

    const parts = [
      { type: "run", seconds: run },
      { type: "idle", seconds: idle },
      { type: "stop", seconds: stop },
      { type: "gap", seconds: gap },
    ];

    containerEl.innerHTML = "";
    const total = parts.reduce((a, p) => a + p.seconds, 0);
    if (total <= 0) {
      const d = document.createElement("div");
      d.className = "seg gap";
      d.style.flexGrow = "1";
      d.title = `GAP (no data) (${fmtHMS(windowSeconds)})`;
      containerEl.appendChild(d);
      return;
    }

    for (const p of parts) {
      if (p.seconds <= 0) continue;
      const d = document.createElement("div");
      d.className = `seg ${p.type}`;
      d.style.flexGrow = String(Math.max(0.0001, p.seconds));
      d.title = `${p.type.toUpperCase()}: ${fmtHMS(p.seconds)} (${((p.seconds / windowSeconds) * 100).toFixed(1)}%)`;
      containerEl.appendChild(d);
    }
  }

  function renderAvailPie(containerEl, pct){
    const p = Math.max(0, Math.min(100, Number(pct || 0)));
    const r = 46;
    const c = 2 * Math.PI * r;
    const dash = (p / 100) * c;
    const gap = c - dash;

    containerEl.innerHTML = `
      <svg class="pieSvg" viewBox="0 0 120 120" role="img" aria-label="Utilization donut">
        <circle class="pieRing" cx="60" cy="60" r="${r}"
          stroke="rgba(255,255,255,.14)" stroke-dasharray="${c} 0"></circle>
        <circle class="pieRing" cx="60" cy="60" r="${r}"
          stroke="rgba(34,197,94,.95)" stroke-dasharray="${dash} ${gap}"></circle>
        <text class="pieText" x="60" y="60">${Math.round(p)}%</text>
      </svg>
    `;
  }

  function buildMachineCard(machine) {
    const card = document.createElement("div");
    card.className = "card";
    card.dataset.machineId = machine.id;

    card.innerHTML = `
      <div class="machineHeader">
        <div class="machineName js-name">${machine.label}</div>
        <div class="headerRight">
          <div class="badge js-badge">—</div>
        </div>
      </div>

      <div class="mainBody">
        <div class="mainLeft">
          <div class="timeline js-timeline"></div>

          <div class="meta">
            <div><span style="color:var(--run);font-weight:800;">●</span> Run: <b class="js-run">—</b></div>
            <div><span style="color:var(--idle);font-weight:800;">●</span> Idle: <b class="js-idle">—</b></div>
            <div><span style="color:var(--stop);font-weight:800;">●</span> Stop: <b class="js-stop">—</b></div>
            <div>Utilization (Run): <b class="js-runrate">—</b></div>
            <div>Availability (Run+Idle): <b class="js-avail">—</b></div>
          </div>
        </div>

        <div class="mainRight">
          <div class="yieldTitle js-yieldtitle">Utilization (Run)</div>
          <div class="pieWrap js-yieldpie"></div>
          <div class="pieSub js-yieldtext">—</div>
          <div class="yieldPill js-yieldtotal">Yield: —</div>
          <div class="yieldPill js-uph">UPH: —</div>
        </div>
      </div>
    `;

    card.addEventListener("click", () => openModal(machine.id));
    return card;
  }

  async function refreshOneCard(cardEl, dateVal) {
    const machineId = cardEl.dataset.machineId;
    const data = await fetchMachine(machineId, dateVal);
    const y = computeYieldForCurrentView(data, dateVal);
    cardEl.querySelector(".js-yieldtotal").textContent = `Yield: ${Math.round(y.total)}`;
    applyLiveWindowIfNeeded(data, dateVal);

    cardEl.querySelector(".js-name").textContent = data.machine_name || machineId;

    const badgeEl = cardEl.querySelector(".js-badge");
    if (data.mode === "live") {
      badgeEl.style.display = "inline-block";
      const rawState = String(data.live_state || data.top.state || "Unknown").trim();
      const statusClass = ["run", "idle", "stop"].includes(rawState.toLowerCase())
        ? rawState.toLowerCase()
        : "unknown";

      badgeEl.textContent = statusClass === "unknown" ? "Unknown" : rawState;
      badgeEl.classList.remove("run", "idle", "stop", "unknown");
      badgeEl.classList.add(statusClass);
    } else {
      badgeEl.style.display = "none";
    }

    renderTotalsBarEl(cardEl.querySelector(".js-timeline"), data.top);

    cardEl.querySelector(".js-run").textContent = fmtHMS(data.top.run_seconds);
    cardEl.querySelector(".js-idle").textContent = fmtHMS(data.top.idle_seconds);
    cardEl.querySelector(".js-stop").textContent = fmtHMS(data.top.stop_seconds);
    cardEl.querySelector(".js-runrate").textContent = `${Number(data.top.run_rate_percent).toFixed(2)}%`;

    const ws = new Date(data.top.window_start).getTime();
    const we = new Date(data.top.window_end).getTime();
    const windowSeconds = Math.max(1, Number(data.top.adjusted_window_seconds) || (we - ws) / 1000);

    const uph = windowSeconds > 0
        ? y.total * 3600 / windowSeconds
        : null;

    cardEl.querySelector(".js-uph").textContent =
        `UPH: ${uph === null ? "—" : uph.toFixed(1)}`;

    const run = Number(data.top.run_seconds || 0);
    const idle = Number(data.top.idle_seconds || 0);
    const stop = Number(data.top.stop_seconds || 0);
    const known = run + idle + stop;
    const gap = Math.max(0, windowSeconds - known);

    const runPct = (run / windowSeconds) * 100;
    renderAvailPie(cardEl.querySelector(".js-yieldpie"), runPct);
    const utilSec = run + idle;

    const availabilityPct = (utilSec / windowSeconds) * 100;
    cardEl.querySelector(".js-avail").textContent = `${availabilityPct.toFixed(2)}%`;

    cardEl.querySelector(".js-yieldtext").textContent =
      `Run+Idle ${fmtHM(utilSec)} / ${fmtHM(windowSeconds)} • Gap ${fmtHM(gap)}`;
      
    return {
      stopSeconds: stop,
      windowSeconds,
      windowStart: data.top.window_start,
      windowEnd: data.top.window_end
    };

  }

  async function refreshAllCards() {
    const dateVal = document.getElementById("mainDatePick").value;
    const cards = Array.from(document.querySelectorAll("#machinesGrid .card[data-machine-id]"));

    const totals = await Promise.all(cards.map(async (c) => {
      try { return await refreshOneCard(c, dateVal); }
      catch (e) {
        console.error("refresh card error", c.dataset.machineId, e);
        return null;
      }
    }));

    
    const valid = totals.filter(Boolean);
    const totalStop = valid.reduce((sum, x) => sum + x.stopSeconds, 0);
    const totalWindow = valid.length > 0 ? valid[0].windowSeconds : 0;
    const stopPct = totalWindow > 0 ? (totalStop / totalWindow) * 100 : 0;

    document.getElementById("stopSummaryPct").textContent = `${stopPct.toFixed(1)}%`;
    document.getElementById("stopSummaryTime").textContent = fmtHMS(totalStop);
    document.getElementById("stopSummaryDenominator").textContent = fmtHMS(totalWindow);

    const modeLabel = dateVal
      ? ({ shift:"Inquired Shift", day:"Inquired Day", production:"Inquired Production Day", week:"Inquired Week", month:"Inquired Month" }[inquiryQMode])
      : (liveMode === "shift" ? "Live Current Shift" : "Live Today");
    document.getElementById("stopSummaryMode").textContent =
      `${modeLabel} • ${valid.length} of ${cards.length} machines`;

    document.getElementById("overviewWindow").textContent = valid.length
      ? `Window: ${isoToLocal(valid[0].windowStart)} → ${isoToLocal(valid[0].windowEnd)}`
      : "Window: —";

    document.getElementById("lastUpdated").textContent =
      `Last updated: ${new Date().toLocaleTimeString()}`;
  }

