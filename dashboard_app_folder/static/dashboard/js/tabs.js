  // ---- Tabs
  let activeTab = "runtime";
  const tabRuntimeBtn = document.getElementById("tabRuntimeBtn");
  const tabCapacityBtn = document.getElementById("tabCapacityBtn");
  const tabErrorBtn = document.getElementById("tabErrorBtn");
  const tabOeeBtn = document.getElementById("tabOeeBtn");
  const runtimeView = document.getElementById("runtimeView");
  const capacityView = document.getElementById("capacityView");
  const errorView = document.getElementById("errorView");
  const oeeView = document.getElementById("oeeView");

  function setTab(tab){
    activeTab = tab;
    const isRuntime = tab === "runtime";
    const isCapacity = tab === "capacity";
    const isError = tab === "error";
    const isOee = tab === "oee";
    runtimeView.style.display = isRuntime ? "block" : "none";
    capacityView.style.display = isCapacity ? "block" : "none";
    errorView.style.display = isError ? "block" : "none";
    oeeView.style.display = isOee ? "block" : "none";
    tabRuntimeBtn.classList.toggle("active", isRuntime);
    tabCapacityBtn.classList.toggle("active", isCapacity);
    tabErrorBtn.classList.toggle("active", isError);
    tabOeeBtn.classList.toggle("active", isOee);

    if (isRuntime) refreshAllCards();
    else if (isCapacity) refreshCapacityCards();
    else if (isError) refreshAllErrorCards();
  }

  tabRuntimeBtn.addEventListener("click", () => setTab("runtime"));
  tabCapacityBtn.addEventListener("click", () => setTab("capacity"));
  tabErrorBtn.addEventListener("click", () => setTab("error"));
  tabOeeBtn.addEventListener("click", () => setTab("oee"));
  document.getElementById("calculateOeeBtn").addEventListener("click", calculateOee);
  document.getElementById("oeeMetricBar").addEventListener("click", event=>{const button=event.target.closest("[data-metric]");if(button&&OEE_METRICS[button.dataset.metric]){oeePlot.metric=button.dataset.metric;renderOeeChart();}});

  function refreshActive(){
    if (activeTab === "runtime") return refreshAllCards();
    if (activeTab === "capacity") return refreshCapacityCards();
    if (activeTab === "error") return refreshAllErrorCards();
    return Promise.resolve();
  }

