  function renderExportMachineChecks(){
    const wrap = document.getElementById("exportMachineChecks");
    if (!wrap) return;

    wrap.innerHTML = "";
    for (const m of MACHINES){
      const lab = document.createElement("label");
      lab.className = "checkRow";
      lab.innerHTML = `
        <input type="checkbox" class="exportMachineChk" value="${m.id}" checked />
        <span>${m.label}</span>
      `;
      wrap.appendChild(lab);
    }

    for (const station of FILE_ONLY_STATIONS){
      const lab = document.createElement("label");
      lab.className = "checkRow";
      lab.innerHTML = `
        <input type="checkbox" class="fileOnlyStationChk" value="${station.id}" checked />
        <span>${station.label}</span>
      `;
      wrap.appendChild(lab);
    }
  }

  function getSelectedExportMachines(){
    const allChk = document.getElementById("exportAllMachines");
    if (allChk && allChk.checked){
      return MACHINES.map(m => m.id);
    }

    return Array.from(document.querySelectorAll(".exportMachineChk:checked"))
      .map(el => el.value)
      .filter(Boolean);
  }

  function getSelectedFileStations(){
    return Array.from(document.querySelectorAll(".exportMachineChk:checked, .fileOnlyStationChk:checked"))
      .map(el => el.value)
      .filter(Boolean);
  }

  function setExportMode(mode){
    exportMode = ["day", "week", "month"].includes(mode) ? mode : "day";

    document.querySelectorAll("#exportModeBar .pillBtn").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.exportMode === exportMode);
    });
    const descriptions = {
      day: "CSV rows and report bars are grouped by calendar day.",
      week: "CSV rows and report bars are grouped into Monday–Sunday calendar weeks.",
      month: "CSV rows and report bars are grouped by calendar month."
    };
    document.getElementById("exportRangeHelper").textContent = descriptions[exportMode];
  }

  function openExportModal(){
    const selected = document.getElementById("mainDatePick").value || fmtYMD(new Date());
    if (!document.getElementById("exportStartDate").value) document.getElementById("exportStartDate").value = selected;
    if (!document.getElementById("exportEndDate").value) document.getElementById("exportEndDate").value = selected;
    document.getElementById("exportStatus").textContent = "";
    document.getElementById("exportOverlay").style.display = "flex";
  }

  function closeExportModal(){
    document.getElementById("exportOverlay").style.display = "none";
  }

  function normalizeToMonday(dateStr){
    const d = new Date(dateStr + "T00:00:00");
    const day = d.getDay(); // Sun=0 ... Sat=6
    const diffToMon = (day === 0) ? -6 : (1 - day);
    d.setDate(d.getDate() + diffToMon);
    return fmtYMD(d);
  }

  function buildExportUrl(){
    const machines = getSelectedExportMachines();
    if (!machines.length){
      alert("Please select at least one machine.");
      return null;
    }

    const params = new URLSearchParams();
    params.set("mode", exportMode);
    params.set("machines", machines.join(","));

    const range = getExportRange();
    if (!range) return null;
    params.set("start_date", range.startDate);
    params.set("end_date", range.endDate);

    return `/api/export/shifts?${params.toString()}`;
  }

  function getExportRange(){
    const startDate = document.getElementById("exportStartDate").value;
    const endDate = document.getElementById("exportEndDate").value;
    if (!startDate || !endDate){
      alert("Please select both Start Date and End Date.");
      return null;
    }
    if (endDate < startDate){
      alert("End Date must be the same as or later than Start Date.");
      return null;
    }
    return { startDate, endDate };
  }

  function mmddyyyy(ymd){
    const [y,m,d] = String(ymd).split("-");
    return `${m}/${d}/${y}`;
  }

