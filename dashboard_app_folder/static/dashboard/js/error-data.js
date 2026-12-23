  function apiErrUrl(machineId, dateVal){
    if (dateVal) return `/api/errors/${encodeURIComponent(machineId)}?date=${encodeURIComponent(dateVal)}`;
    return `/api/errors/${encodeURIComponent(machineId)}?hours=24`;
  }

  async function fetchErrorDay(machineId, ymd){
    const res = await fetch(`/api/errors/${encodeURIComponent(machineId)}?date=${encodeURIComponent(ymd)}`, { cache: "no-store" });
    return await res.json();
  }

  async function fetchErrorDetailDay(machineId, ymd){
    const res = await fetch(`/api/errors/${encodeURIComponent(machineId)}/detail?date=${encodeURIComponent(ymd)}`, { cache: "no-store" });
    return await res.json();
  }

  async function fetchErrors(machineId, dateVal){
    // Live: keep existing behavior
    if (!dateVal){
      const res = await fetch(`/api/errors/${encodeURIComponent(machineId)}?hours=24`, { cache: "no-store" });
      return await res.json();
    }

    // Whole Day: existing behavior
    if (inquiryQMode === "day"){
      return await fetchErrorDay(machineId, dateVal);
    }

    if (inquiryQMode === "production"){
      const parts = productionDayParts(dateVal);
      const details = await Promise.all(parts.map(({ date }) => fetchErrorDetailDay(machineId, date)));
      const intervals = [];
      const itemMap = new Map();
      parts.forEach(({ wsMs, weMs }, index) => {
        const detail = details[index];
        const clipped = (detail.intervals || []).map(it => clipIntervalToWindow(it, wsMs, weMs)).filter(Boolean);
        intervals.push(...clipped);
        const fullTable = new Map((detail.table || []).map(row => [row.label, row]));
        const items = Array.from(aggLabelSecondsFromIntervals(clipped), ([label, seconds]) => {
          const full = fullTable.get(label);
          const count = full?.seconds > 0 ? Math.round(full.count * seconds / full.seconds) : 0;
          return { label, seconds, count };
        });
        mergeErrorItemsIntoMap(itemMap, items);
      });
      const items = mapToSortedItems(itemMap);
      const totalSec = items.reduce((sum, row) => sum + row.seconds, 0);
      for (const row of items) row.pct = totalSec > 0 ? row.seconds / totalSec * 100 : 0;
      return {
        machine_id: machineId,
        machine_name: details[0].machine_name || machineId,
        window_start: new Date(parts[0].wsMs).toISOString(),
        window_end: new Date(parts[1].weMs).toISOString(),
        total_error_seconds: totalSec,
        total_events: items.reduce((sum, row) => sum + row.count, 0),
        intervals,
        items
      };
    }

    // By Shift: use /detail then clip intervals by shift window
    if (inquiryQMode === "shift"){
      const detail = await fetchErrorDetailDay(machineId, dateVal);
      const { wsMs, weMs } = shiftWindowMsForDate(dateVal, inquiryShift);

      const clippedIntervals = (detail.intervals || [])
        .map(it => clipIntervalToWindow(it, wsMs, weMs))
        .filter(Boolean);

      // Time-accurate aggregation by label from clipped intervals
      const secMap = aggLabelSecondsFromIntervals(clippedIntervals);

      // Counts are not available per shift from backend.
      // We estimate counts by proportional time per label using full-day table.
      const fullTable = Array.isArray(detail.table) ? detail.table : [];
      const fullSecByLabel = new Map(fullTable.map(r => [r.label, Number(r.seconds||0)]));
      const fullCntByLabel = new Map(fullTable.map(r => [r.label, Number(r.count||0)]));

      const items = [];
      let totalSec = 0;
      let totalCnt = 0;

      for (const [label, sec] of secMap.entries()){
        const fullSec = Math.max(0, Number(fullSecByLabel.get(label) || 0));
        const fullCnt = Math.max(0, Number(fullCntByLabel.get(label) || 0));
        const ratio = (fullSec > 0) ? (sec / fullSec) : 0;
        const estCnt = Math.round(fullCnt * ratio);

        items.push({
          label,
          seconds: sec,
          count: estCnt,
          pct: 0
        });

        totalSec += sec;
        totalCnt += estCnt;
      }

      // pct recompute
      for (const it of items){
        it.pct = totalSec > 0 ? (it.seconds / totalSec) * 100 : 0;
      }

      return {
        machine_id: machineId,
        machine_name: detail.machine_name || machineId,
        window_start: new Date(wsMs).toISOString(),
        window_end: new Date(weMs).toISOString(),
        total_error_seconds: totalSec,
        total_events: totalCnt,
        items
      };
    }

    // The Week (Mon–Fri): aggregate 5 weekdays using day endpoint
    if (inquiryQMode === "week"){
      const mon = mondayOfWeek(dateVal);
      const itemMap = new Map();
      let totalSec = 0;
      let totalCnt = 0;

      for (let i = 0; i < 5; i++){
        const d = new Date(mon); d.setDate(mon.getDate() + i);
        const ymd = fmtYMD(d);
        const day = await fetchErrorDay(machineId, ymd);

        totalSec += Number(day.total_error_seconds || 0);
        totalCnt += Number(day.total_events || 0);
        mergeErrorItemsIntoMap(itemMap, Array.isArray(day.items) ? day.items : []);
      }

      const friEnd = new Date(mon); friEnd.setDate(mon.getDate() + 5); friEnd.setHours(0,0,0,0);

      const items = mapToSortedItems(itemMap);
      const denom = Math.max(1, items.reduce((a,x)=>a+Number(x.seconds||0), 0));
      for (const it of items){
        it.pct = (Number(it.seconds||0) / denom) * 100;
      }

      return {
        machine_id: machineId,
        machine_name: (items.length ? undefined : undefined), // not needed
        window_start: new Date(mon).toISOString(),
        window_end: friEnd.toISOString(),
        total_error_seconds: totalSec,
        total_events: totalCnt,
        items
      };
    }

    // The Month: aggregate month; if current month, only up to yesterday
    if (inquiryQMode === "month"){
      const baseDate = new Date(dateVal + "T00:00:00");
      const y = baseDate.getFullYear();
      const m = baseDate.getMonth();

      const first = new Date(y, m, 1); first.setHours(0,0,0,0);
      const nextMonth = new Date(y, m + 1, 1); nextMonth.setHours(0,0,0,0);

      const now = new Date();
      const todayStart = new Date(now); todayStart.setHours(0,0,0,0);

      let endCap = nextMonth;
      const isCurrentMonth = (y === todayStart.getFullYear() && m === todayStart.getMonth());
      if (isCurrentMonth){
        endCap = new Date(Math.min(nextMonth.getTime(), todayStart.getTime())); // exclusive end: today 00:00
      }

      const itemMap = new Map();
      let totalSec = 0;
      let totalCnt = 0;

      for (let d = new Date(first); d < endCap; d.setDate(d.getDate() + 1)){
        const ymd = fmtYMD(d);
        const day = await fetchErrorDay(machineId, ymd);

        totalSec += Number(day.total_error_seconds || 0);
        totalCnt += Number(day.total_events || 0);
        mergeErrorItemsIntoMap(itemMap, Array.isArray(day.items) ? day.items : []);
      }

      const items = mapToSortedItems(itemMap);
      const denom = Math.max(1, items.reduce((a,x)=>a+Number(x.seconds||0), 0));
      for (const it of items){
        it.pct = (Number(it.seconds||0) / denom) * 100;
      }

      return {
        machine_id: machineId,
        window_start: first.toISOString(),
        window_end: endCap.toISOString(),
        total_error_seconds: totalSec,
        total_events: totalCnt,
        items
      };
    }

    // fallback
    return await fetchErrorDay(machineId, dateVal);
  }

  async function refreshAgent(machineId){
    try{
      await fetch(`/api/refresh/${encodeURIComponent(machineId)}`, {
        method: "POST",
        cache: "no-store"
      });
    } catch(e){
      // refresh failing should NOT break dashboard GET
      console.warn("refreshAgent failed", machineId, e);
    }
  }

