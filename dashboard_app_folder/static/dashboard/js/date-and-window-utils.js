  function isWeekend(dateStr){
    // dateStr: YYYY-MM-DD
    const d = new Date(dateStr + "T00:00:00");
    const day = d.getDay(); // 0 Sun ... 6 Sat
    return (day === 0 || day === 6);
  }

  function shiftWindowMsForDate(dateStr, shiftKey){
    const base = new Date(dateStr + "T00:00:00");
    const ws = new Date(base);
    const we = new Date(base);

    if (shiftKey === "s3"){         // 00:00 -> 07:00
      ws.setHours(0,0,0,0); we.setHours(7,0,0,0);
    } else if (shiftKey === "s1"){  // 07:00 -> 15:30
      ws.setHours(7,0,0,0); we.setHours(15,30,0,0);
    } else {                        // s2: 15:30 -> 24:00
      ws.setHours(15,30,0,0);
      we.setHours(24,0,0,0);
    }
    return { wsMs: ws.getTime(), weMs: we.getTime() };
  }

  function productionDayWindow(dateVal){
    const start = new Date(dateVal + "T07:00:00");
    const midnight = new Date(start);
    midnight.setHours(24, 0, 0, 0);
    const end = new Date(midnight);
    end.setHours(7, 0, 0, 0);
    return { start, midnight, end };
  }

  function productionDayParts(dateVal){
    const { start, midnight, end } = productionDayWindow(dateVal);
    return [
      { date: dateVal, wsMs: +start, weMs: +midnight },
      { date: fmtYMD(midnight), wsMs: +midnight, weMs: +end }
    ];
  }

  function mondayOfWeek(dateStr){
    const d = new Date(dateStr + "T00:00:00");
    const day = d.getDay(); // Sun=0
    // We want Monday..Friday. If date is weekend we should never allow it anyway.
    const diffToMon = (day === 0) ? -6 : (1 - day);
    d.setDate(d.getDate() + diffToMon);
    return d;
  }

  function fmtYMD(d){
    const y = d.getFullYear();
    const m = String(d.getMonth()+1).padStart(2,"0");
    const day = String(d.getDate()).padStart(2,"0");
    return `${y}-${m}-${day}`;
  }

  function clipIntervalToWindow(it, wsMs, weMs){
    const s0 = new Date(it.start).getTime();
    const s1 = new Date(it.end).getTime();
    const a0 = Math.max(s0, wsMs);
    const a1 = Math.min(s1, weMs);
    if (a1 <= a0) return null;
    return {
      ...it,
      start: new Date(a0).toISOString(),
      end: new Date(a1).toISOString(),
      seconds: (a1 - a0) / 1000
    };
  }

  function aggLabelSecondsFromIntervals(intervals){
    const m = new Map();
    for (const it of (intervals || [])){
      const label = it.label || "Unknown";
      const sec = Number(it.seconds || 0);
      if (sec <= 0) continue;
      m.set(label, (m.get(label) || 0) + sec);
    }
    return m; // label -> seconds
  }

  function mergeErrorItemsIntoMap(map, items){
    for (const it of (items || [])){
      const label = it.label || "Unknown";
      const cur = map.get(label) || { label, seconds: 0, count: 0 };
      cur.seconds += Number(it.seconds || 0);
      cur.count   += Number(it.count || 0);
      map.set(label, cur);
    }
  }

  function mapToSortedItems(map){
    return Array.from(map.values())
      .filter(x => x && x.label)
      .sort((a,b) => (Number(b.seconds||0) - Number(a.seconds||0)) || (Number(b.count||0) - Number(a.count||0)));
  }

  function buildTopFromTotals(windowStartMs, windowEndMs, runSec, idleSec, stopSec){
    const windowSeconds = Math.max(1, (windowEndMs - windowStartMs) / 1000);
    return {
      window_start: new Date(windowStartMs).toISOString(),
      window_end: new Date(windowEndMs).toISOString(),
      segments: [], // not needed for totals bar
      run_seconds: runSec,
      idle_seconds: idleSec,
      stop_seconds: stopSec,
      run_rate_percent: (Number(runSec || 0) / windowSeconds) * 100,
      state: "—"
    };
  }

