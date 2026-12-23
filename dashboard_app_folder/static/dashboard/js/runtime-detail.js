  function computeHourlyFromTop(top){
    const ws = new Date(top.window_start).getTime();
    const we = new Date(top.window_end).getTime();
    const H = 3600 * 1000;

    const hours = Math.max(1, Math.ceil((we - ws) / H));
    const buckets = Array.from({length: hours}, (_, i) => {
      const b0 = ws + i * H;
      const b1 = Math.min(we, b0 + H);
      return {
        i,
        startMs: b0,
        endMs: b1,
        lenSec: Math.max(1, (b1 - b0) / 1000),
        run: 0, idle: 0, stop: 0, gap: 0
      };
    });

    for (const seg of (top.segments || [])) {
      const t = seg.type;
      const s0 = new Date(seg.start).getTime();
      const s1 = new Date(seg.end).getTime();
      if (!(t === "run" || t === "idle" || t === "stop" || t === "gap")) continue;

      for (const b of buckets) {
        if (s1 <= b.startMs || s0 >= b.endMs) continue;
        const ov = overlapSeconds(s0, s1, b.startMs, b.endMs);
        if (ov > 0) b[t] += ov;
      }
    }

    for (const b of buckets) {
      const known = b.run + b.idle + b.stop;
      const remainder = Math.max(0, b.lenSec - known);
      b.gap = Math.max(b.gap, remainder);
    }

    return buckets;
  }

  function renderHourlyStacked(top){
    const plot = document.getElementById("detailHourlyPlot");
    const xAxis = document.getElementById("detailHourlyX");
    plot.innerHTML = "";
    xAxis.innerHTML = "";

    const buckets = computeHourlyFromTop(top);
    const start = new Date(top.window_start);
    const end = new Date(top.window_end);

    xAxis.innerHTML = `
      <span>${start.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}</span>
      <span>${end.toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}</span>
    `;

    const mkSeg = (cls, seconds, lenSec) => {
      const pct = (seconds / lenSec) * 100;
      if (pct <= 0) return null;
      const segEl = document.createElement("div");
      segEl.className = cls;
      segEl.style.height = `${pct}%`;
      return segEl;
    };

    for (const b of buckets) {
      const col = document.createElement("div");
      col.className = "hourCol";

      const bar = document.createElement("div");
      bar.className = "hourBar";

      const segRun  = mkSeg("segRun",  b.run,  b.lenSec);
      const segIdle = mkSeg("segIdle", b.idle, b.lenSec);
      const segStop = mkSeg("segStop", b.stop, b.lenSec);

      if (segRun) bar.appendChild(segRun);
      if (segIdle) bar.appendChild(segIdle);
      if (segStop) bar.appendChild(segStop);

      const tick = document.createElement("div");
      tick.className = "hourTick";
      const hh = new Date(b.startMs).getHours();
      tick.textContent = String(hh).padStart(2, "0");

      bar.title =
        `Hour ${tick.textContent}\n` +
        `Run: ${fmtHMS(b.run)}\n` +
        `Idle: ${fmtHMS(b.idle)}\n` +
        `Stop: ${fmtHMS(b.stop)}\n`;

      col.appendChild(bar);
      col.appendChild(tick);
      plot.appendChild(col);
    }
  }

  function renderWeekBars(week) {
    const row = document.getElementById("weekRow");
    row.innerHTML = "";
    row.parentElement?.classList?.toggle("scrollX", (week.days || []).length > 10);

    document.getElementById("weekRangeText").textContent =
      `Range: ${week.start_date} → ${week.end_date}`;

    for (const d of week.days) {
      const run = Number(d.run_seconds || 0);
      const idle = Number(d.idle_seconds || 0);
      const stop = Number(d.stop_seconds || 0);
      const daySeconds = Math.max(1, Number(d.window_seconds || 86400));

      const runPct = (run / daySeconds) * 100;
      const idlePct = (idle / daySeconds) * 100;
      const stopPct = (stop / daySeconds) * 100;

      const wrap = document.createElement("div");
      wrap.className = "dayBarWrap";

      const bar = document.createElement("div");
      bar.className = "dayBar";
      bar.title =
        `${d.date}\nRun: ${fmtHMS(run)}\nIdle: ${fmtHMS(idle)}\nStop: ${fmtHMS(stop)}\nUtilization: ${Number(d.run_rate_percent).toFixed(2)}%`;

      const mkSeg = (cls, pct, seconds) => {
        if (pct <= 0) return null;
        const seg = document.createElement("div");
        seg.className = cls;
        seg.style.height = `${pct}%`;
        if (seconds >= 5400) {
          const lab = document.createElement("div");
          lab.className = "segLabel";
          lab.textContent = `${(seconds / 3600).toFixed(1)}h`;
          seg.appendChild(lab);
        }
        return seg;
      };

      const segRun  = mkSeg("segRun",  runPct,  run);
      const segIdle = mkSeg("segIdle", idlePct, idle);
      const segStop = mkSeg("segStop", stopPct, stop);

      if (segRun) bar.appendChild(segRun);
      if (segIdle) bar.appendChild(segIdle);
      if (segStop) bar.appendChild(segStop);

      const pctTop = document.createElement("div");
      pctTop.className = "pctTop";
      pctTop.textContent = `${Number(d.run_rate_percent).toFixed(0)}%`;

      const x = document.createElement("div");
      x.className = "xLabel";
      x.textContent = d.date.slice(5);

      wrap.appendChild(pctTop);
      wrap.appendChild(bar);
      wrap.appendChild(x);
      row.appendChild(wrap);
    }
  }

  async function refreshDetail() {
    const dateVal = document.getElementById("datePick").value;
    const data = await fetchMachine(currentMachineId, dateVal);
    const y = computeYieldForCurrentView(data, dateVal);

    document.getElementById("kpiYield").textContent = `${Math.round(y.pass)} / ${Math.round(y.total)}`;
    document.getElementById("kpiYieldSmall").textContent =
      `Pass rate: ${y.passPct.toFixed(1)}%`;
    applyLiveWindowIfNeeded(data, dateVal);

    document.getElementById("detailTitle").textContent = `${data.machine_name} (${data.machine_id})`;
    document.getElementById("detailWindowText").textContent =
      `Top window: ${isoToLocal(data.top.window_start)} → ${isoToLocal(data.top.window_end)}`;

    renderHourlyStacked(data.top);

    const stateBox = document.getElementById("kpiStateBox");
    if (data.mode === "live") {
      stateBox.style.display = "block";
      document.getElementById("kpiState").textContent = (data.live_state || data.top.state);
    } else {
      stateBox.style.display = "none";
    }

    const run  = Number(data.top.run_seconds || 0);
    const idle = Number(data.top.idle_seconds || 0);
    const stop = Number(data.top.stop_seconds || 0);

    const ws = new Date(data.top.window_start).getTime();
    const we = new Date(data.top.window_end).getTime();
    const windowSeconds = Math.max(1, Number(data.top.adjusted_window_seconds) || (we - ws) / 1000);

    const up = run + idle; // Run + Idle
    const availabilityPct = (up / windowSeconds) * 100;

    document.getElementById("kpiRunRate").textContent = `${availabilityPct.toFixed(1)}%`;
    document.getElementById("kpiRunRateSmall").textContent =
      `(Run+Idle) ${fmtHMS(up)} / Total ${fmtHMS(windowSeconds)} • Stop ${fmtHMS(stop)}`;

    document.getElementById("kpiRun").textContent = fmtHMS(data.top.run_seconds);
    document.getElementById("kpiIdle").textContent = fmtHMS(data.top.idle_seconds);
    document.getElementById("kpiStop").textContent = fmtHMS(data.top.stop_seconds);

    // utilization donut in detail
    const gap = Math.max(0, windowSeconds - (run + idle + stop));
    const runPct = (run / windowSeconds) * 100;

    renderAvailPie(document.getElementById("detailUtilPie"), runPct);
    document.getElementById("detailUtilText").textContent =
      `Run ${fmtHM(run)} / ${fmtHM(windowSeconds)} • Gap ${fmtHM(gap)}`;

    renderWeekBars(data.week);
  }

  function openModal(machineId) {
    currentMachineId = machineId;
    document.getElementById("modalOverlay").style.display = "flex";
    document.getElementById("datePick").value = document.getElementById("mainDatePick").value;
    refreshDetail();
  }

  function closeModal() {
    document.getElementById("modalOverlay").style.display = "none";
  }

  document.getElementById("closeBtn").addEventListener("click", closeModal);
  document.getElementById("modalOverlay").addEventListener("click", (e) => {
    if (e.target.id === "modalOverlay") closeModal();
  });

