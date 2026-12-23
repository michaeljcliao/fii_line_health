  // ----------------------------
  // Adjusted Sync auto-trigger (LIVE mode only)
  // ----------------------------
  let ADJUSTED_SYNC_MACHINES = [];

  async function initDashboard(){
    // await loadMachinesFromHealth();

    // ADJUSTED_SYNC_MACHINES = MACHINES.map(m => m.id);
    ADJUSTED_SYNC_MACHINES = MACHINES;

    const grid = document.getElementById("machinesGrid");
    grid.innerHTML = "";
    for (const m of MACHINES) grid.appendChild(buildMachineCard(m));

    const errorGrid = document.getElementById("errorGrid");
    errorGrid.innerHTML = "";
    for (const m of MACHINES) errorGrid.appendChild(buildErrorCard(m));

    renderExportMachineChecks();

    currentMachineId = MACHINES.length ? MACHINES[0].id : "";

    setLiveMode("today");
    setInquiryMode(false);
    wireInquiryBars();
    setQMode("day");
    setShiftMode("s1");
    setExportMode("day");

    const oeeToday = fmtYMD(new Date());
    document.getElementById("oeeStartDate").value = oeeToday;
    document.getElementById("oeeEndDate").value = oeeToday;

    await refreshActive();

    setInterval(() => {
      const dateVal = document.getElementById("mainDatePick").value;
      if (dateVal) return;
      refreshActive();
    }, 10000);

    setInterval(() => {
      const dateVal = document.getElementById("mainDatePick").value;
      if (dateVal) return;
      if (document.getElementById("modalOverlay").style.display === "flex") {
        refreshDetail();
      }
    }, 10000);

    runAdjustedSyncLoop();
    setInterval(runAdjustedSyncLoop, ADJUSTED_SYNC_INTERVAL_MS);
  }

  const _adjustedSyncInFlight = new Map(); // machineId -> boolean

  async function triggerAdjustedSync(machineId){
    if (_adjustedSyncInFlight.get(machineId)) return; // no overlap for same machine

    _adjustedSyncInFlight.set(machineId, true);
    try{
      await fetch(`/api/adjusted_sync/${encodeURIComponent(machineId)}`, {
        method: "POST",
        cache: "no-store"
      });
    } catch(e){
      // don't break the dashboard
      console.warn("adjusted_sync failed", machineId, e);
    } finally {
      _adjustedSyncInFlight.set(machineId, false);
    }
  }

  function isLiveMode(){
    const dateVal = document.getElementById("mainDatePick")?.value || "";
    return !dateVal; // LIVE mode = no date selected
  }

  async function runAdjustedSyncLoop(){
    if (!isLiveMode()) return;  // 
    for (const mid of ADJUSTED_SYNC_MACHINES){
      if (!MACHINES.some(m => m.id === mid)) continue;
      triggerAdjustedSync(mid);
    }
  }

  initDashboard();
