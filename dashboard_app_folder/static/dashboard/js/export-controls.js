  document.getElementById("downloadDataBtn").addEventListener("click", openExportModal);
  document.getElementById("closeExportBtn").addEventListener("click", closeExportModal);

  document.getElementById("exportOverlay").addEventListener("click", (e) => {
    if (e.target.id === "exportOverlay") closeExportModal();
  });

  document.querySelectorAll("#exportModeBar .pillBtn").forEach(btn => {
    btn.addEventListener("click", () => setExportMode(btn.dataset.exportMode));
  });

  document.getElementById("exportAllMachines").addEventListener("change", (e) => {
    const checked = !!e.target.checked;
    document.querySelectorAll(".exportMachineChk, .fileOnlyStationChk").forEach(chk => {
      chk.checked = checked;
    });
  });

  document.addEventListener("change", (e) => {
    if (!e.target.matches(".exportMachineChk, .fileOnlyStationChk")) return;

    const all = Array.from(document.querySelectorAll(".exportMachineChk, .fileOnlyStationChk"));
    const checked = all.filter(x => x.checked);
    document.getElementById("exportAllMachines").checked = checked.length === all.length;
  });

  document.getElementById("downloadCsvBtn").addEventListener("click", () => {
    const url = buildExportUrl();
    if (!url) return;
    window.open(url, "_blank");
  });

  document.getElementById("downloadHtmlReportBtn").addEventListener("click", downloadOperationalReport);

  document.getElementById("downloadStationDataBtn").addEventListener("click", async () => {
    const machines = getSelectedFileStations();
    const status = document.getElementById("stationDownloadStatus");
    const button = document.getElementById("downloadStationDataBtn");

    if (!machines.length) {
      alert("Please select at least one station.");
      return;
    }

    const params = new URLSearchParams({ machines: machines.join(",") });
    status.textContent = "Preparing station archives...";
    button.disabled = true;

    try {
      const response = await fetch(`/api/export/stations?${params.toString()}`);
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error("Download unavailable");
      }

      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") || "";
      const filenameMatch = disposition.match(/filename\*?=(?:UTF-8'')?["']?([^"';]+)/i);
      const filename = filenameMatch ? filenameMatch[1] : "station_exports.zip";
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
      status.textContent = `Downloaded ${machines.length} selected station archive(s).`;
    } catch (error) {
      status.textContent = "Download could not be completed.";
    } finally {
      button.disabled = false;
    }
  });
  

  document.getElementById("uploadToStationsBtn").addEventListener("click", async () => {
    const input = document.getElementById("stationUploadFile");
    const status = document.getElementById("stationUploadStatus");
    const machines = getSelectedFileStations();

    if (!input.files.length) {
      alert("Please choose a file.");
      return;
    }

    if (!machines.length) {
      alert("Please select at least one station.");
      return;
    }

    const body = new FormData();
    body.append("file", input.files[0]);
    body.append("machines", machines.join(","));

    status.textContent = "Uploading...";

    try {
      const response = await fetch("/api/files/upload", {
        method: "POST",
        body,
      });

      const result = await response.json();

      if (!response.ok) {
        throw new Error("Upload unavailable");
      }

      const succeeded = result.results.filter(item => item.ok).length;
      status.textContent = `Uploaded to ${succeeded} of ${machines.length} stations.`;
    } catch (error) {
      status.textContent = "Upload could not be completed.";
    }
  });

