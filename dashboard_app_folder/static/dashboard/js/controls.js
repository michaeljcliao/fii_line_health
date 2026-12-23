  // ---- Wire up controls
  document.getElementById("errorOverlay").addEventListener("click", (e) => {
    if (e.target.id === "errorOverlay") closeErrorDetail();
  });

  const mainDatePick = document.getElementById("mainDatePick");
  const modalDatePick = document.getElementById("datePick");

  mainDatePick.addEventListener("change", async () => {
    const v = mainDatePick.value;

    if (v && isWeekend(v)){
      alert("Weekends (Saturday/Sunday) are not allowed. Please choose a weekday.");
      mainDatePick.value = _lastValidDateMain || "";
      return;
    }

    _lastValidDateMain = v || _lastValidDateMain;

    const isInquiry = !!v;
    setInquiryMode(isInquiry);

    if (document.getElementById("modalOverlay").style.display === "flex") {
      modalDatePick.value = v;
      _lastValidDateModal = v || _lastValidDateModal;
      await refreshDetail();
    }
    await refreshActive();
  });

  modalDatePick.addEventListener("change", async () => {
    const v = modalDatePick.value;

    if (v && isWeekend(v)){
      alert("Weekends (Saturday/Sunday) are not allowed. Please choose a weekday.");
      modalDatePick.value = _lastValidDateModal || "";
      return;
    }

    _lastValidDateModal = v || _lastValidDateModal;

    mainDatePick.value = v;
    _lastValidDateMain = v || _lastValidDateMain;

    const isInquiry = !!v;
    setInquiryMode(isInquiry);

    await refreshActive();
    await refreshDetail();
  });

  wireSegToggle("mainLiveToggle", async (mode) => {
    setLiveMode(mode);
    mainDatePick.value = "";
    if (document.getElementById("modalOverlay").style.display === "flex") {
      modalDatePick.value = "";
    }
    setInquiryMode(false);

    if (document.getElementById("modalOverlay").style.display === "flex") {
      await refreshDetail();
    }
    await refreshActive();
  });

  wireSegToggle("modalLiveToggle", async (mode) => {
    setLiveMode(mode);
    modalDatePick.value = "";
    mainDatePick.value = "";
    setInquiryMode(false);
    await refreshActive();
    await refreshDetail();
  });

