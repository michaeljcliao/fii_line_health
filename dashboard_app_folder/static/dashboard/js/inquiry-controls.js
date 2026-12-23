  function setQMode(mode){
    inquiryQMode = ["shift", "production", "week", "month"].includes(mode) ? mode : "day";
    // UI toggle active
    document.querySelectorAll("#mainInquiryBar .pillBtn").forEach(b => b.classList.toggle("active", b.dataset.qmode === inquiryQMode));
    document.querySelectorAll("#modalInquiryBar .pillBtn").forEach(b => b.classList.toggle("active", b.dataset.qmode === inquiryQMode));

    const showShift = inquiryQMode === "shift";
    const mainShift = document.getElementById("mainShiftBar");
    const modalShift = document.getElementById("modalShiftBar");
    if (mainShift) mainShift.style.display = showShift ? "inline-flex" : "none";
    if (modalShift) modalShift.style.display = showShift ? "inline-flex" : "none";
  }

  function setShiftMode(shiftKey){
    inquiryShift = (shiftKey === "s3" || shiftKey === "s2") ? shiftKey : "s1";
    document.querySelectorAll("#mainShiftBar .pillBtn").forEach(b => b.classList.toggle("active", b.dataset.shift === inquiryShift));
    document.querySelectorAll("#modalShiftBar .pillBtn").forEach(b => b.classList.toggle("active", b.dataset.shift === inquiryShift));
  }

  function setLiveMode(mode){
    liveMode = (mode === "shift") ? "shift" : "today";

    const main = document.getElementById("mainLiveToggle");
    if (main){
      main.classList.toggle("shift", liveMode === "shift");
      main.querySelectorAll(".segOpt").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.mode === liveMode);
      });
    }

    const modal = document.getElementById("modalLiveToggle");
    if (modal){
      modal.classList.toggle("shift", liveMode === "shift");
      modal.querySelectorAll(".segOpt").forEach(btn => {
        btn.classList.toggle("active", btn.dataset.mode === liveMode);
      });
    }
  }

  function wireSegToggle(rootId, onPick){
    const root = document.getElementById(rootId);
    if (!root) return;
    root.querySelectorAll(".segOpt").forEach(btn => {
      btn.addEventListener("click", () => onPick(btn.dataset.mode));
    });
  }

  function setInquiryMode(isInquiry){
    inquiryMode = !!isInquiry;

    const mainLive = document.getElementById("mainLiveToggle");
    const modalLive = document.getElementById("modalLiveToggle");
    const mainInq  = document.getElementById("mainInquiryControls");
    const modalInq = document.getElementById("modalInquiryControls");

    const goLiveMain  = document.getElementById("goLiveMainBtn");
    const goLiveModal = document.getElementById("goLiveModalBtn");

    if (mainLive) mainLive.style.display = inquiryMode ? "none" : "inline-grid";
    if (modalLive) modalLive.style.display = inquiryMode ? "none" : "inline-grid";

    if (mainInq)  mainInq.style.display  = inquiryMode ? "block" : "none";
    if (modalInq) modalInq.style.display = inquiryMode ? "block" : "none";

    if (goLiveMain)  goLiveMain.style.display  = inquiryMode ? "inline-flex" : "none";
    if (goLiveModal) goLiveModal.style.display = inquiryMode ? "inline-flex" : "none";

    // When entering inquiry mode, force default = Whole Day
    if (inquiryMode){
      inquiryQMode = "day";   // default to Whole Day
      inquiryShift = "s1";    // default shift if user switches to shift later
    }

    setQMode(inquiryQMode);
    setShiftMode(inquiryShift);
  }

  function wireInquiryBars(){
    // Main
    document.querySelectorAll("#mainInquiryBar .pillBtn").forEach(btn => {
      btn.addEventListener("click", async () => {
        setQMode(btn.dataset.qmode);
        await refreshActive();
        if (document.getElementById("modalOverlay").style.display === "flex") await refreshDetail();
      });
    });
    document.querySelectorAll("#mainShiftBar .pillBtn").forEach(btn => {
      btn.addEventListener("click", async () => {
        setShiftMode(btn.dataset.shift);
        await refreshActive();
        if (document.getElementById("modalOverlay").style.display === "flex") await refreshDetail();
      });
    });

    // Modal
    document.querySelectorAll("#modalInquiryBar .pillBtn").forEach(btn => {
      btn.addEventListener("click", async () => {
        setQMode(btn.dataset.qmode);
        await refreshActive();
        await refreshDetail();
      });
    });
    document.querySelectorAll("#modalShiftBar .pillBtn").forEach(btn => {
      btn.addEventListener("click", async () => {
        setShiftMode(btn.dataset.shift);
        await refreshActive();
        await refreshDetail();
      });
    });
  }

  function goBackToLive(){
    const mainDatePick = document.getElementById("mainDatePick");
    const modalDatePick = document.getElementById("datePick");
    mainDatePick.value = "";
    modalDatePick.value = "";
    setInquiryMode(false);
    // Back to live default today (keep your preference)
    setLiveMode(liveMode || "today");
    refreshActive();
    if (document.getElementById("modalOverlay").style.display === "flex") refreshDetail();
    runAdjustedSyncLoop();
  }

document.getElementById("goLiveMainBtn").addEventListener("click", goBackToLive);
document.getElementById("goLiveModalBtn").addEventListener("click", goBackToLive);

