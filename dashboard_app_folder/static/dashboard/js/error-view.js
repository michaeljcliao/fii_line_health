  // ---- Error view (kept from your original; unchanged)
  function setSortUI(){
    const countBtn = document.getElementById("sortCountBtn");
    const timeBtn  = document.getElementById("sortTimeBtn");
    const countArrow = document.getElementById("sortCountArrow");
    const timeArrow  = document.getElementById("sortTimeArrow");

    [countBtn, timeBtn].forEach(b => b && b.classList.remove("active"));
    if (countArrow) countArrow.textContent = "↕";
    if (timeArrow)  timeArrow.textContent  = "↕";

    const arrow = errSortDir === "asc" ? "▲" : "▼";
    if (errSortKey === "count" && countBtn){
      countBtn.classList.add("active");
      if (countArrow) countArrow.textContent = arrow;
    }
    if (errSortKey === "seconds" && timeBtn){
      timeBtn.classList.add("active");
      if (timeArrow) timeArrow.textContent = arrow;
    }
  }

  function getSortedErrorRows(){
    const rows = (currentErrorTableRows || []).slice();
    if (!errSortKey) return rows;

    const dir = errSortDir === "asc" ? 1 : -1;

    rows.sort((a,b) => {
      const av = Number(a?.[errSortKey] ?? 0);
      const bv = Number(b?.[errSortKey] ?? 0);
      if (bv !== av) return (bv - av) * dir;
      const a2 = Number(a?.seconds ?? 0), b2 = Number(b?.seconds ?? 0);
      if (b2 !== a2) return (b2 - a2) * dir;
      const a3 = Number(a?.count ?? 0), b3 = Number(b?.count ?? 0);
      if (b3 !== a3) return (b3 - a3) * dir;
      return String(a?.label ?? "").localeCompare(String(b?.label ?? ""));
    });

    return rows;
  }

  function onSortClick(key){
    if (errSortKey === key){
      errSortDir = (errSortDir === "desc") ? "asc" : "desc";
    } else {
      errSortKey = key;
      errSortDir = "desc";
    }
    setSortUI();
    renderErrorTable(getSortedErrorRows());
  }

  function topNBy(items, key, n=3){
    return (items || [])
      .filter(x => x && x.label && x.label !== "Other")
      .slice()
      .sort((a,b) => (Number(b[key]||0) - Number(a[key]||0)))
      .slice(0, n);
  }

  function renderTop3Bars(plotEl, legendEl, rows, mode){
    plotEl.innerHTML = "";
    if (legendEl) legendEl.innerHTML = "";

    if (!rows || rows.length === 0){
      plotEl.innerHTML = `<div class="subtitle">No data</div>`;
      return;
    }

    const COLORS = [
      "rgba(239,68,68,.95)",
      "rgba(245,158,11,.95)",
      "rgba(59,130,246,.95)"
    ];

    const values = rows.map(r => Number(mode === "time" ? r.seconds : r.count) || 0);
    const maxV = Math.max(1, ...values);

    rows.forEach((r, idx) => {
      const col = document.createElement("div");
      col.className = "errBarCol";

      const bar = document.createElement("div");
      bar.className = "errBar";

      const fill = document.createElement("div");
      fill.className = "errBarFill";

      const v = Number(mode === "time" ? r.seconds : r.count) || 0;
      const pct = Math.max(0, Math.min(100, (v / maxV) * 100));
      fill.style.height = `${pct}%`;
      fill.style.background = `linear-gradient(180deg, ${COLORS[idx % COLORS.length]}, rgba(0,0,0,0.20))`;

      const value = document.createElement("div");
      value.className = "errBarValue";
      value.textContent = (mode === "time") ? fmtHM(r.seconds) : String(r.count || 0);

      bar.title =
        `${r.label}\n` +
        `Time: ${fmtHM(r.seconds)}\n` +
        `Count: ${r.count || 0}\n` +
        `${Number(r.pct || 0).toFixed(1)}% of total error`;

      bar.appendChild(fill);
      bar.appendChild(value);
      col.appendChild(bar);
      plotEl.appendChild(col);

      requestAnimationFrame(() => {
        if (mode !== "time") return;
        const w = bar.clientWidth;
        const THRESH = 44;
        if (w > 0 && w < THRESH) {
          const { h, m } = fmtHMParts(r.seconds);
          value.classList.add("twoLine");
          value.innerHTML = `${h}h<br>${String(m).padStart(2,"0")}m`;
        } else {
          value.classList.remove("twoLine");
          value.textContent = fmtHM(r.seconds);
        }
      });

      if (legendEl){
        const li = document.createElement("div");
        li.className = "errLegendItem";
        li.innerHTML = `
          <span class="errSwatch" style="background:${COLORS[idx % COLORS.length]}"></span>
          <span class="errLegendLabel" title="${r.label}">${r.label}</span>
        `;
        legendEl.appendChild(li);
      }
    });
  }

  function buildErrorCard(machine){
    const card = document.createElement("div");
    card.className = "card";
    card.dataset.machineId = machine.id;

    card.innerHTML = `
      <div class="machineHeader">
        <div>
          <div class="machineName js-name">${machine.label}</div>
          <div class="subtitle js-window">—</div>
        </div>
        <div class="badge js-badge">Error</div>
      </div>

      <div class="subtitle">
        <b>Total Error</b>: <span class="js-total">—</span> • Events: <span class="js-events">—</span>
      </div>

      <div class="errBars">
        <div class="errBarPanel">
          <div class="errBarTitle">
            <span>Top 3 by Time</span>
            <span class="js-timeFoot">—</span>
          </div>
          <div class="errBarPlot js-timePlot"></div>
          <div class="errLegend js-timeLegend"></div>
        </div>

        <div class="errBarPanel">
          <div class="errBarTitle">
            <span>Top 3 by Count</span>
            <span class="js-countFoot">—</span>
          </div>
          <div class="errBarPlot js-countPlot"></div>
          <div class="errLegend js-countLegend"></div>
        </div>
      </div>
    `;

    card.addEventListener("click", () => openErrorDetail(machine.id));
    return card;
  }

  function renderErrorTimeline(data) {
    const wrap = document.getElementById("errorTimeline");
    wrap.innerHTML = "";

    const ws = new Date(data.window_start).getTime();
    const we = new Date(data.window_end).getTime();
    const total = we - ws;

    for (const it of data.intervals) {
      const s = new Date(it.start).getTime();
      const e = new Date(it.end).getTime();

      const left = ((s - ws) / total) * 100;
      const width = ((e - s) / total) * 100;

      const div = document.createElement("div");
      div.className = "errSeg";
      div.style.left = `${left}%`;
      div.style.width = `${width}%`;
      div.title = `${it.label}\n${fmtHM(it.seconds)}`;
      wrap.appendChild(div);
    }
  }

  function renderErrorTable(rows) {
    currentErrorTableRows = Array.isArray(rows) ? rows.slice() : [];
    const tbody = document.getElementById("errorTableBody");
    tbody.innerHTML = "";

    const useRows = getSortedErrorRows();
    if (!useRows || useRows.length === 0) {
      tbody.innerHTML = `<tr><td colspan="3">No errors</td></tr>`;
      return;
    }

    for (const r of useRows) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td title="${r.label}">${r.label}</td>
        <td>${r.count}</td>
        <td>${fmtHM(r.seconds)}</td>
      `;
      tbody.appendChild(tr);
    }
  }

  async function refreshOneErrorCard(cardEl, dateVal){
    const machineId = cardEl.dataset.machineId;
    const data = await fetchErrors(machineId, dateVal);

    cardEl.querySelector(".js-name").textContent = data.machine_name || machineId;
    cardEl.querySelector(".js-window").textContent =
      `Window: ${isoToLocal(data.window_start)} → ${isoToLocal(data.window_end)}`;

    const totalSec = Number(data.total_error_seconds || 0);
    const totalEvents = Number(data.total_events || 0);

    cardEl.querySelector(".js-total").textContent = fmtHM(totalSec);
    cardEl.querySelector(".js-events").textContent = String(totalEvents);

    const items = Array.isArray(data.items) ? data.items : [];

    const topTime = topNBy(items, "seconds", 3);
    renderTop3Bars(
      cardEl.querySelector(".js-timePlot"),
      cardEl.querySelector(".js-timeLegend"),
      topTime,
      "time"
    );
    cardEl.querySelector(".js-timeFoot").textContent =
      topTime.length ? `Max ${fmtHM(Math.max(...topTime.map(x => Number(x.seconds||0))))}` : "—";

    const topCount = topNBy(items, "count", 3);
    renderTop3Bars(
      cardEl.querySelector(".js-countPlot"),
      cardEl.querySelector(".js-countLegend"),
      topCount,
      "count"
    );
    cardEl.querySelector(".js-countFoot").textContent =
      topCount.length ? `Max ${Math.max(...topCount.map(x => Number(x.count||0)))}` : "—";
  }

  async function refreshAllErrorCards(){
    const dateVal = document.getElementById("mainDatePick").value;
    const cards = document.querySelectorAll("#errorGrid .card[data-machine-id]");
    for (const c of cards) {
      try { await refreshOneErrorCard(c, dateVal); }
      catch (e) { console.error("refresh error card error", c.dataset.machineId, e); }
    }
    document.getElementById("lastUpdated").textContent =
      `Last updated: ${new Date().toLocaleTimeString()}`;
  }

  async function openErrorDetail(machineId) {
    document.getElementById("modalOverlay").style.display = "none";
    document.getElementById("errorOverlay").style.display = "flex";

    const dateVal = document.getElementById("mainDatePick").value;

    document.getElementById("errTitle").textContent = `Error Detail — ${machineId}`;

    const timelineWrap = document.querySelector(".timelineWrap");
    const axis = document.querySelector(".timelineAxis");
    axis?.querySelectorAll("span").forEach((tick, i) => { tick.textContent = `${i * 6}h`; });

    // Live mode: unchanged
    if (!dateVal){
      const res = await fetch(`/api/errors/${encodeURIComponent(machineId)}/detail`, { cache: "no-store" });
      const data = await res.json();

      document.getElementById("errWindow").textContent =
        `Window: ${isoToLocal(data.window_start)} → ${isoToLocal(data.window_end)}`;

      if (timelineWrap) timelineWrap.style.display = "block";
      if (axis) axis.style.display = "flex";
      renderErrorTimeline(data);

      errSortKey = "seconds";
      errSortDir = "desc";
      setSortUI();

      const cBtn = document.getElementById("sortCountBtn");
      const tBtn = document.getElementById("sortTimeBtn");
      if (cBtn) cBtn.onclick = () => onSortClick("count");
      if (tBtn) tBtn.onclick = () => onSortClick("seconds");

      renderErrorTable(data.table);
      return;
    }

    // Inquiry: day/shift use detail; week/month use aggregated table only
    if (inquiryQMode === "day" || inquiryQMode === "shift"){
      const detail = await fetchErrorDetailDay(machineId, dateVal);

      let window_start = detail.window_start;
      let window_end = detail.window_end;
      let intervals = detail.intervals || [];
      let table = detail.table || [];

      if (inquiryQMode === "shift"){
        const { wsMs, weMs } = shiftWindowMsForDate(dateVal, inquiryShift);
        window_start = new Date(wsMs).toISOString();
        window_end   = new Date(weMs).toISOString();

        // clip intervals to shift window
        intervals = intervals
          .map(it => clipIntervalToWindow(it, wsMs, weMs))
          .filter(Boolean);

        // rebuild table seconds from clipped intervals
        const secMap = aggLabelSecondsFromIntervals(intervals);

        // estimate counts from full-day table proportional to time
        const fullTable = Array.isArray(detail.table) ? detail.table : [];
        const fullSecByLabel = new Map(fullTable.map(r => [r.label, Number(r.seconds||0)]));
        const fullCntByLabel = new Map(fullTable.map(r => [r.label, Number(r.count||0)]));

        table = [];
        for (const [label, sec] of secMap.entries()){
          const fullSec = Math.max(0, Number(fullSecByLabel.get(label) || 0));
          const fullCnt = Math.max(0, Number(fullCntByLabel.get(label) || 0));
          const ratio = (fullSec > 0) ? (sec / fullSec) : 0;
          table.push({ label, seconds: sec, count: Math.round(fullCnt * ratio) });
        }
        table.sort((a,b)=> (Number(b.seconds||0)-Number(a.seconds||0)) || (Number(b.count||0)-Number(a.count||0)));
      }

      document.getElementById("errWindow").textContent =
        `Window: ${isoToLocal(window_start)} → ${isoToLocal(window_end)}`;

      if (timelineWrap) timelineWrap.style.display = "block";
      if (axis) axis.style.display = "flex";
      renderErrorTimeline({ window_start, window_end, intervals });

      errSortKey = "seconds";
      errSortDir = "desc";
      setSortUI();

      const cBtn = document.getElementById("sortCountBtn");
      const tBtn = document.getElementById("sortTimeBtn");
      if (cBtn) cBtn.onclick = () => onSortClick("count");
      if (tBtn) tBtn.onclick = () => onSortClick("seconds");

      renderErrorTable(table);
      return;
    }

    // Production day uses clipped intervals. Week and month use aggregate rows.
    const agg = await fetchErrors(machineId, dateVal);

    document.getElementById("errWindow").textContent =
      `Window: ${isoToLocal(agg.window_start)} → ${isoToLocal(agg.window_end)}`;

    const showTimeline = Array.isArray(agg.intervals);
    if (showTimeline && axis) {
      const hours = (new Date(agg.window_end) - new Date(agg.window_start)) / 3600000;
      axis.querySelectorAll("span").forEach((tick, i) => { tick.textContent = `${hours * i / 4}h`; });
    }
    if (timelineWrap) timelineWrap.style.display = showTimeline ? "block" : "none";
    if (axis) axis.style.display = showTimeline ? "flex" : "none";
    if (showTimeline) renderErrorTimeline(agg);

    errSortKey = "seconds";
    errSortDir = "desc";
    setSortUI();

    const cBtn = document.getElementById("sortCountBtn");
    const tBtn = document.getElementById("sortTimeBtn");
    if (cBtn) cBtn.onclick = () => onSortClick("count");
    if (tBtn) tBtn.onclick = () => onSortClick("seconds");

    renderErrorTable(Array.isArray(agg.items) ? agg.items : []);
  }

  function closeErrorDetail() {
    document.getElementById("errorOverlay").style.display = "none";
  }

