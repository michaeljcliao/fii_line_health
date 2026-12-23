  // ---- Machines shown on the main page
  const MACHINES = [
    { id: "demo_machine", label: "Demo Machine", needsRefresh: false },
  ];

  const FILE_ONLY_STATIONS = [];

  function getMachineMeta(machineId){
    return MACHINES.find(m => m.id === machineId) || { id: machineId, needsRefresh: false };
  }

  let currentMachineId = MACHINES[0].id;
  let currentErrorTableRows = [];
  let errSortKey = null;   // "count" | "seconds" | null
  let errSortDir = "desc"; // "asc" | "desc"
  let liveMode = "today";  // "today" | "shift"
  let inquiryMode = false;          // true when a date is selected
  let inquiryQMode = "day";         // "shift" | "day" | "production" | "week" | "month"
  let inquiryShift = "s1";          // "s3" | "s1" | "s2"
  let _lastValidDateMain = "";      // for weekend blocking
  let _lastValidDateModal = "";

  const FULL_DAY_SEC = 24 * 3600;
  const ADJUSTED_SYNC_INTERVAL_MS = 5 * 60 * 1000;

  let exportMode = "day";

  async function loadMachinesFromHealth(){
    const res = await fetch("/api/health", { cache: "no-store" });
    const data = await res.json();

    const entries = Object.entries(data.machines || {});
    MACHINES = entries.map(([id, meta]) => ({
      id,
      label: meta.machine_name || id,
      needsRefresh: !!meta.supports_refresh
    }));
  }

