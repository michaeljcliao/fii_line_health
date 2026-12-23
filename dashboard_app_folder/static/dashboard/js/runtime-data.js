  function getTodaySoFarWindowMs() {
    const now = new Date();
    const start = new Date(now);
    start.setHours(0, 0, 0, 0);
    return { wsMs: start.getTime(), weMs: now.getTime() };
  }

  function getCurrentShiftSoFarWindowMs(){
    const now = new Date();
    const start = new Date(now);

    const h = now.getHours();
    const m = now.getMinutes();

    // Shift boundaries: 00:00, 07:00, 15:30
    if (h < 7) {
      start.setHours(0, 0, 0, 0);
    } else if (h < 15 || (h === 15 && m < 30)) {
      start.setHours(7, 0, 0, 0);
    } else {
      start.setHours(15, 30, 0, 0);
    }

    return { wsMs: start.getTime(), weMs: now.getTime() };
  }

  function getLiveWindowMs(){
    return (liveMode === "shift") ? getCurrentShiftSoFarWindowMs() : getTodaySoFarWindowMs();
  }

  function fmtHMS(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(h)}:${pad(m)}:${pad(s)}`;
  }

  function fmtHM(seconds){
    seconds = Math.max(0, Math.floor(seconds));
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    return `${h}h ${String(m).padStart(2,"0")}m`;
  }

  function fmtHMParts(seconds){
    seconds = Math.max(0, Math.floor(seconds));
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    return { h, m };
  }

  function isoToLocal(iso) {
    try { return new Date(iso).toLocaleString(); } catch { return iso; }
  }

  function apiUrl(machineId, dateVal) {
    if (dateVal) return `/api/machine/${encodeURIComponent(machineId)}?date=${encodeURIComponent(dateVal)}`;
    return `/api/machine/${encodeURIComponent(machineId)}?hours=24`;
  }

  function clipSegToWindow(seg, wsMs, weMs) {
    const s0 = new Date(seg.start).getTime();
    const s1 = new Date(seg.end).getTime();
    const a0 = Math.max(s0, wsMs);
    const a1 = Math.min(s1, weMs);
    if (a1 <= a0) return null;
    return {
      type: seg.type,
      start: new Date(a0).toISOString(),
      end: new Date(a1).toISOString(),
      seconds: (a1 - a0) / 1000
    };
  }

  function subtractEndedShiftIdle(top) {
    if (!top || top._endedShiftIdleAdjusted) return top;

    const wsMs = new Date(top.window_start).getTime();
    const weMs = new Date(top.window_end).getTime();
    if (!Number.isFinite(wsMs) || !Number.isFinite(weMs) || weMs <= wsMs) return top;

    const nowMs = Date.now();
    let completedShifts = 0;
    const day = new Date(wsMs);
    day.setHours(0, 0, 0, 0);

    while (day.getTime() < weMs) {
      for (const [hour, minute] of [[7, 0], [15, 30], [24, 0]]) {
        const shiftEnd = new Date(day);
        shiftEnd.setHours(hour, minute, 0, 0);
        const endMs = shiftEnd.getTime();
        if (endMs > wsMs && endMs <= weMs && endMs <= nowMs) completedShifts++;
      }
      day.setDate(day.getDate() + 1);
    }

    const expectedDeduction = completedShifts * 3600;
    const idle = Number(top.idle_seconds || 0);
    const deductionSeconds = idle >= expectedDeduction ? expectedDeduction : 0;
    top.idle_seconds = idle - deductionSeconds;
    top.adjusted_window_seconds = Math.max(1, (weMs - wsMs) / 1000 - deductionSeconds);
    top.run_rate_percent = (Number(top.run_seconds || 0) / top.adjusted_window_seconds) * 100;
    top._endedShiftIdleAdjusted = true;
    return top;
  }

  function buildClippedTopFromSegments(top, wsMs, weMs) {
    const windowSeconds = Math.max(1, (weMs - wsMs) / 1000);

    const clipped = [];
    let run = 0, idle = 0, stop = 0;

    for (const seg of (top.segments || [])) {
      if (!seg || !seg.type) continue;
      const c = clipSegToWindow(seg, wsMs, weMs);
      if (!c) continue;

      clipped.push(c);

      if (c.type === "run") run += c.seconds;
      else if (c.type === "idle") idle += c.seconds;
      else if (c.type === "stop") stop += c.seconds;
    }

    const known = run + idle + stop;
    const gap = Math.max(0, windowSeconds - known);

    let state = "—";
    for (let i = clipped.length - 1; i >= 0; i--) {
      const t = clipped[i].type;
      if (t && t !== "gap") { state = t; break; }
    }

    const outSegs = clipped.slice();
    if (gap > 0){
      outSegs.push({
        type: "gap",
        start: new Date(Math.max(wsMs, weMs - gap * 1000)).toISOString(),
        end: new Date(weMs).toISOString(),
        seconds: gap
      });
    }

    return {
      window_start: new Date(wsMs).toISOString(),
      window_end: new Date(weMs).toISOString(),
      segments: outSegs,
      run_seconds: run,
      idle_seconds: idle,
      stop_seconds: stop,
      state,
      run_rate_percent: (run / windowSeconds) * 100
    };
  }

  function applyLiveWindowIfNeeded(data, dateVal) {
    if (!dateVal && data && data.mode === "live" && data.top && Array.isArray(data.top.segments)) {
      const { wsMs, weMs } = getLiveWindowMs();
      data.top = buildClippedTopFromSegments(data.top, wsMs, weMs);
      subtractEndedShiftIdle(data.top);
    }
    return data;
  }

  async function fetchMachine(machineId, dateVal) {
    // Live mode (no date): cobots trigger refresh first; screws skip
    if (!dateVal) {
      const meta = getMachineMeta(machineId);
      if (meta.needsRefresh) {
        await refreshAgent(machineId);
      }
      const res = await fetch(apiUrl(machineId, ""), { cache: "no-store" });
      return await res.json();
    }

    // Inquiry modes (date selected)
    // 1) Whole Day = original behavior
    if (inquiryQMode === "day") {
      const res = await fetch(apiUrl(machineId, dateVal), { cache: "no-store" });
      const data = await res.json();
      subtractEndedShiftIdle(data.top);
      return data;
    }

    // Helper: fetch a single day (whole day) and return parsed JSON
    const fetchDay = async (ymd) => {
      const res = await fetch(apiUrl(machineId, ymd), { cache: "no-store" });
      const data = await res.json();
      subtractEndedShiftIdle(data.top);
      return data;
    };

    if (inquiryQMode === "production") {
      const parts = productionDayParts(dateVal);
      const days = await Promise.all(parts.map(({ date }) => fetchDay(date)));
      const segments = [];
      const yieldTotal = { pass: 0, failed: 0 };
      parts.forEach(({ wsMs, weMs }, index) => {
        const day = days[index];
        for (const segment of day.top?.segments || []) {
          if (!["run", "idle", "stop"].includes(segment?.type)) continue;
          const clipped = clipSegToWindow(segment, wsMs, weMs);
          if (clipped) segments.push(clipped);
        }
        // Hourly yield buckets use calendar hours, including on DST transition days.
        for (const row of day.yield_by_hour?.hours || []) {
          const hour = Number(row.hour);
          if (!(hour >= (index === 0 ? 7 : 0) && hour < (index === 0 ? 24 : 7))) continue;
          yieldTotal.pass += Number(row.pass || 0);
          yieldTotal.failed += Number(row.failed || 0);
        }
      });
      const top = buildClippedTopFromSegments({ segments }, parts[0].wsMs, parts[1].weMs);
      subtractEndedShiftIdle(top);
      return { ...days[0], top, yield: yieldTotal, mode: "inquiry" };
    }

    // 2) By Shift = fetch day then clip to shift window
    if (inquiryQMode === "shift") {
      const data = await fetchDay(dateVal);
      console.log("[YDBG] shift fetchDay yield:", data.yield);
      console.log("[YDBG] shift fetchDay yield_by_hour:", data.yield_by_hour);
      const { wsMs, weMs } = shiftWindowMsForDate(dateVal, inquiryShift);
      const y = sumYieldHoursInWindow(data.yield_by_hour, wsMs, weMs);
      console.log("[YDBG FE] shift:", inquiryShift, "window:", new Date(wsMs), new Date(weMs), "sum:", y);
      data.top = buildClippedTopFromSegments(data.top, wsMs, weMs);
      subtractEndedShiftIdle(data.top);
      data.mode = "inquiry";
      return data;
    }

    // 3) The Week (Mon–Fri of that week)
    if (inquiryQMode === "week") {
      const mon = mondayOfWeek(dateVal);
      const days = [];
      let ypass = 0, yfail = 0;
      for (let i = 0; i < 5; i++) {
        const d = new Date(mon); d.setDate(mon.getDate() + i);
        const ymd = fmtYMD(d);
        const dd = await fetchDay(ymd);
        ypass += Number(dd.yield?.pass || 0);
        yfail += Number(dd.yield?.failed || 0);
        days.push({
          date: ymd,
          run_seconds: Number(dd.top?.run_seconds || 0),
          idle_seconds: Number(dd.top?.idle_seconds || 0),
          stop_seconds: Number(dd.top?.stop_seconds || 0),
          run_rate_percent: Number(dd.top?.run_rate_percent || 0),
          window_seconds: Number(dd.top?.adjusted_window_seconds || 86400),
        });
      }

      const run  = days.reduce((a,x)=>a+Number(x.run_seconds||0), 0);
      const idle = days.reduce((a,x)=>a+Number(x.idle_seconds||0), 0);
      const stop = days.reduce((a,x)=>a+Number(x.stop_seconds||0), 0);

      const ws = new Date(mon); ws.setHours(0,0,0,0);
      const friEnd = new Date(mon); friEnd.setDate(mon.getDate() + 5); friEnd.setHours(0,0,0,0); // Saturday 00:00

      // Use first day's machine_name, etc.
      const base = await fetchDay(fmtYMD(mon));

      base.top = buildTopFromTotals(ws.getTime(), friEnd.getTime(), run, idle, stop);
      base.top.adjusted_window_seconds = days.reduce((a,x)=>a+Number(x.window_seconds||0), 0);
      base.top.run_rate_percent = (run / Math.max(1, base.top.adjusted_window_seconds)) * 100;
      base.top._endedShiftIdleAdjusted = true;
      base.mode = "inquiry";

      // Reuse existing week renderer by filling base.week
      base.week = {
        start_date: fmtYMD(ws),
        end_date: fmtYMD(new Date(friEnd.getTime() - 1)),
        days
      };
      base.yield_agg = { pass: ypass, failed: yfail };

      return base;
    }

    // 4) The Month (whole month containing selected date)
  // If selected month is the current month and hasn't ended, show only up to yesterday.
  if (inquiryQMode === "month") {
    const baseDate = new Date(dateVal + "T00:00:00");
    const y = baseDate.getFullYear();
    const m = baseDate.getMonth();

    const first = new Date(y, m, 1);
    first.setHours(0,0,0,0);

    const nextMonth = new Date(y, m + 1, 1);
    nextMonth.setHours(0,0,0,0);

    // ---- cap end at today 00:00 if month is current month (so last day shown = yesterday)
    const now = new Date();
    const todayStart = new Date(now);
    todayStart.setHours(0,0,0,0);

    // endCap is the exclusive end boundary for day iteration
    let endCap = nextMonth;

    const isCurrentMonth = (y === todayStart.getFullYear() && m === todayStart.getMonth());
    if (isCurrentMonth) {
      // show only up to yesterday => exclusive end is today 00:00
      endCap = new Date(Math.min(nextMonth.getTime(), todayStart.getTime()));
    }

    // If the selected month is in the future, endCap could be <= first (show empty)
    if (endCap.getTime() <= first.getTime()) {
      const base = await fetchDay(dateVal);
      base.top = buildTopFromTotals(first.getTime(), endCap.getTime(), 0, 0, 0);
      base.mode = "inquiry";
      base.week = {
        start_date: fmtYMD(first),
        end_date: fmtYMD(new Date(Math.max(first.getTime(), endCap.getTime()) - 1)),
        days: []
      };
      return base;
    }

    const days = [];
    let ypass = 0, yfail = 0;
    for (let d = new Date(first); d < endCap; d.setDate(d.getDate() + 1)) {
      const ymd = fmtYMD(d);
      const dd = await fetchDay(ymd);
      ypass += Number(dd?.yield?.pass || 0);
      yfail += Number(dd?.yield?.failed || 0);
      days.push({
        date: ymd,
        run_seconds: Number(dd.top?.run_seconds || 0),
        idle_seconds: Number(dd.top?.idle_seconds || 0),
        stop_seconds: Number(dd.top?.stop_seconds || 0),
        run_rate_percent: Number(dd.top?.run_rate_percent || 0),
        window_seconds: Number(dd.top?.adjusted_window_seconds || 86400),
      });
    }

    const run  = days.reduce((a,x)=>a+Number(x.run_seconds||0), 0);
    const idle = days.reduce((a,x)=>a+Number(x.idle_seconds||0), 0);
    const stop = days.reduce((a,x)=>a+Number(x.stop_seconds||0), 0);

    const base = await fetchDay(dateVal);
    base.top = buildTopFromTotals(first.getTime(), endCap.getTime(), run, idle, stop);
    base.top.adjusted_window_seconds = days.reduce((a,x)=>a+Number(x.window_seconds||0), 0);
    base.top.run_rate_percent = (run / Math.max(1, base.top.adjusted_window_seconds)) * 100;
    base.top._endedShiftIdleAdjusted = true;
    base.mode = "inquiry";

    base.week = {
      start_date: fmtYMD(first),
      end_date: fmtYMD(new Date(endCap.getTime() - 1)), // yesterday (or month end)
      days
    };
    base.yield_agg = { pass: ypass, failed: yfail };

    return base;
  }

    // fallback
    const res = await fetch(apiUrl(machineId, dateVal), { cache: "no-store" });
    return await res.json();
  }

  function sumYieldHoursInWindow(yieldByHour, wsMs, weMs){
    // yieldByHour: { date: "YYYY-MM-DD", hours: [{hour, pass, failed}...] }
    const hours = Array.isArray(yieldByHour?.hours) ? yieldByHour.hours : [];
    const dayStr = String(yieldByHour?.date || "");
    if (!dayStr || hours.length === 0) return { pass: 0, failed: 0 };

    const day0 = new Date(dayStr + "T00:00:00").getTime();
    const H = 3600 * 1000;

    let pass = 0;
    let failed = 0;

    for (const hrec of hours){
      const h = Number(hrec.hour);
      if (!(h >= 0 && h <= 23)) continue;

      const b0 = day0 + h * H;
      const b1 = b0 + H;

      const ovMs = Math.max(0, Math.min(weMs, b1) - Math.max(wsMs, b0));
      if (ovMs <= 0) continue;

      const frac = ovMs / H;
      pass   += Number(hrec.pass || 0) * frac;
      failed += Number(hrec.failed || 0) * frac;
    }

    return { pass, failed };
  }

  function computeYieldForCurrentView(data, dateVal){
    // Returns { pass, failed, total, passPct }
    if (!data) return { pass: 0, failed: 0, total: 0, passPct: 0 };

    const basicYield = {
      pass: Number(data?.yield?.pass || 0),
      failed: Number(data?.yield?.failed || 0),
    };
    basicYield.total = basicYield.pass + basicYield.failed;
    basicYield.passPct = basicYield.total > 0 ? (basicYield.pass / basicYield.total) * 100 : 0;

    // LIVE mode: prefer yield_by_hour, fallback to yield
    if (!dateVal){
      const hasHourly = Array.isArray(data?.yield_by_hour?.hours) && data.yield_by_hour.hours.length > 0;

      if (hasHourly){
        const { wsMs, weMs } = getLiveWindowMs();
        const y = sumYieldHoursInWindow(data.yield_by_hour, wsMs, weMs);
        const pass = y.pass;
        const failed = y.failed;
        const total = pass + failed;
        const passPct = total > 0 ? (pass / total) * 100 : 0;
        return { pass, failed, total, passPct };
      }

      return basicYield;
    }

    // Inquiry modes
    if (inquiryQMode === "day"){
      return basicYield;
    }

    if (inquiryQMode === "shift"){
      const hasHourly = Array.isArray(data?.yield_by_hour?.hours) && data.yield_by_hour.hours.length > 0;

      if (hasHourly){
        const { wsMs, weMs } = shiftWindowMsForDate(dateVal, inquiryShift);
        const y = sumYieldHoursInWindow(data.yield_by_hour, wsMs, weMs);
        const pass = y.pass;
        const failed = y.failed;
        const total = pass + failed;
        const passPct = total > 0 ? (pass / total) * 100 : 0;
        return { pass, failed, total, passPct };
      }

      return basicYield;
    }

    // Week / Month: use pre-aggregated yield if available
    if (inquiryQMode === "week" || inquiryQMode === "month"){
      const pass = Number(data?.yield_agg?.pass || 0);
      const failed = Number(data?.yield_agg?.failed || 0);
      const total = pass + failed;
      const passPct = total > 0 ? (pass / total) * 100 : 0;
      return { pass, failed, total, passPct };
    }

    return basicYield;
  }

  function overlapSeconds(a0, a1, b0, b1){
    const s = Math.max(a0, b0);
    const e = Math.min(a1, b1);
    return Math.max(0, (e - s) / 1000);
  }

