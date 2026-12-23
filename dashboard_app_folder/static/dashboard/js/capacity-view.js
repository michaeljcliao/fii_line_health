  function capacityCard(machine,metrics,ct,rank){
    const isVision=machine.id==="hs";
    const ctAvailable=ct?.available && !ct.truncated && (isVision || ct.sample_count>=10);
    const isCandidate=rank?.id===machine.id;
    const warning=metrics.stopPct>=5;
    const cls=isCandidate?' constraint':warning?' warning':'';
    const label=isCandidate?'<span class="capacityTag red">Likely constraint</span>':
      warning?'<span class="capacityTag amber">High stop</span>':
      '<span class="capacityTag">Monitoring</span>';
    const fmt=capFmt;
    const parts=[['Run',metrics.runPct,'var(--run)'],['Idle',metrics.idlePct,'var(--idle)'],
      ['Stop',metrics.stopPct,'var(--stop)'],['Unknown',metrics.unknownPct,'#64748b']];
    const segments=parts.map(([name,pct,color])=>`<span title="${name}: ${pct.toFixed(1)}%" style="width:${Math.max(0,pct)}%;background:${color}"></span>`).join('');
    const legend=parts.map(([name,pct,color])=>`<span><span style="color:${color}">●</span> ${name} ${pct.toFixed(1)}%</span>`).join('');
    const trend=Number(ct?.gap_trend_pct);
    const trendText=ct?.gap_trend_pct==null?'—':`${trend>0?'+':''}${fmt(trend,'%')}`;
    const trendColor=ct?.gap_trend_pct==null?'var(--text)':trend>30?'#f87171':trend>10?'#fbbf24':'var(--text)';
    const leftDetail=ctAvailable?
      `<div>${isVision?"Average vision CT":ct.cycle_basis==="screw"?"Average screw CT":"Average CT"}<b>${fmt(ct.avg_sec,' s')}</b></div><div>Gap trend<b style="color:${trendColor}">${trendText}</b></div>`:
      `<div>Processed units<b>${Math.round(metrics.units)}</b></div><div>CT feed<b>${CT_MACHINE_IDS.has(machine.id)?'Unavailable':'Not instrumented'}</b></div>`;
    const rightDetail=ctAvailable?capGapBox(ct):
      `<div class="capacityGapStats"><div class="capacityGapStatsLabel">Gap distribution</div><div class="subtitle">No inter-cycle gap data</div></div>`;
    const basis=ctAvailable?`${ct.sample_count} valid ${isVision?"vision ":""}cycles · ${ct.gap_count||0} consecutive gaps · ${ct.sampling==='last_50'?'last 50 cycles':'selected range'}`:
      CT_MACHINE_IDS.has(machine.id)?'CT unavailable / insufficient data':'No cycle timing feed';
    const fresh=ct?.as_of?` · computed ${capEsc(ct.as_of.replace('T',' '))}`:'';
    const canFlip=ctAvailable&&Array.isArray(ct.gap_points)&&ct.gap_points.length>0;
    const flipped=canFlip&&flippedCapacityCards.has(machine.id);
    return `<article class="card capacityCard${cls}${flipped?' flipped':''}" data-capacity-machine="${capEsc(machine.id)}"
      tabindex="${canFlip?'0':'-1'}" aria-label="${capEsc(machine.label)} capacity card${canFlip?', click to flip to gap trend':''}">
      <div class="capacityFront">
        <div class="capacityHead"><h3>${capEsc(machine.label)}</h3>${label}</div>
        <div class="capacityMain">
          <div><div class="capacityLabel">Observed running UPH</div><div class="capacityBig">${fmt(metrics.observed)}</div><div class="subtitle">UPH</div></div>
          <div><div class="capacityLabel">Actual UPH</div><div class="capacityBig actual">${fmt(metrics.actual)}</div><div class="subtitle">UPH</div></div>
        </div>
        <div class="capacityBar">${segments}</div><div class="capacityLegend">${legend}</div>
        <div class="capacityDetail" style="grid-template-columns:1fr 1.4fr;align-items:stretch;">
          <div style="display:grid;gap:8px;align-content:start;padding:0;background:none;">${leftDetail}</div>
          <div style="padding:0;background:none;">${rightDetail}</div>
        </div>
        <div class="capacityNote">${basis}${fresh}${ct?.truncated?' · CT query truncated':''}${canFlip?' · Click card for gap trend':''}</div>
        ${isCandidate?'<div class="capacityNote capacityWarningText">High runtime utilization with limited observed headroom. Investigate upstream/downstream waiting.</div>':''}
      </div>
      <div class="capacityBack">
        <div class="capacityBackHead"><h3 style="margin:0;font-size:18px;">${capEsc(machine.label)} · Gap trend</h3><span class="capacityTag">Click to return</span></div>
        <div class="subtitle">Consecutive inter-cycle gaps · ${ct?.gap_count||0} valid pairs, timestamped at the next cycle start</div>
        ${canFlip?capGapChart(ct):'<div class="capacityNote">Gap history is not available.</div>'}
        <div class="capacityNote">${isVision?"HS gaps include time between vision steps on the same board and between boards.":"Long gaps can reflect starvation, blocking, stops, or other interruptions."}</div>
      </div>
    </article>`;
  }
  async function refreshCapacityCards(){
    const version=++capacityRequestVersion;
    const dateVal=document.getElementById("mainDatePick").value;
    const grid=document.getElementById("capacityGrid");
    const summary=document.getElementById("capacitySummary");
    if(!grid.children.length)summary.textContent="Calculating capacity and cycle times…";
    try{
      const reportWindow=ctWindow(dateVal);
      const rows=await Promise.all(MACHINES.map(async machine=>{
        try{
          const data=await fetchMachine(machine.id,dateVal);
          const y=computeYieldForCurrentView(data,dateVal);
          applyLiveWindowIfNeeded(data,dateVal);
          const metrics=capacityMetrics(data,y);
          let ct=null;
          if(CT_MACHINE_IDS.has(machine.id)){
            try{ct=await fetchCtStats(machine.id,dateVal);}catch(error){console.warn("CT unavailable",machine.id,error);}
          }
          return {machine,metrics,ct};
        }catch(error){console.error("Capacity request failed",machine.id,error);return {machine,error};}
      }));
      if(version!==capacityRequestVersion || activeTab!=="capacity" ||
         dateVal!==document.getElementById("mainDatePick").value)return;
      gapAlertRows=rows;
      gapAlertReportWindow=reportWindow;
      renderGapAlerts();
      const valid=rows.filter(r=>r.metrics&&r.metrics.units>=10 && r.metrics.runPct<=101);
      // Ranking uses comparable observed running rates for ALL six machines.
      // CT rates are displayed only where trustworthy and are NOT silently mixed
      // with the runtime-proxy rates for ranking.
      const candidates=valid.filter(r=>r.metrics.observed>0&&r.metrics.runPct>=75);
      candidates.sort((a,b)=>b.metrics.runPct-a.metrics.runPct || a.metrics.observed-b.metrics.observed);
      const rank=candidates[0]?{id:candidates[0].machine.id}:null;
      grid.innerHTML=rows.map(r=>r.error?
        `<article class="card capacityCard"><h3>${capEsc(r.machine.label)}</h3><p class="capacityWarningText">Data unavailable</p></article>`:
        capacityCard(r.machine,r.metrics,r.ct,rank)).join("");
      const ctRows=rows.filter(r=>r.ct?.available && !r.ct.truncated && (r.machine.id==="hs" || r.ct.sample_count>=10));
      const count=ctRows.length;
      const boardCtRows=ctRows.filter(r=>Number.isFinite(r.ct.capacity_uph));
      const slowCt=boardCtRows.length>1 ? boardCtRows.reduce((a,b)=>a.ct.capacity_uph<b.ct.capacity_uph?a:b) : null;
      const ctComment=slowCt ? ` Lowest CT-based capacity among cobots: ${capEsc(slowCt.machine.label)}
        (${capFmt(slowCt.ct.capacity_uph)} UPH). Compare with the running-rate candidate; methods differ.` : '';
      summary.innerHTML=rank?
        `<strong>Likely constraint: ${capEsc(candidates[0].machine.label)}</strong> — ${capFmt(candidates[0].metrics.runPct,"%")} RUN,
         ${capFmt(candidates[0].metrics.observed)} observed running UPH. CT available for ${count} of 6 instrumented stations.
         Ranking uses the same runtime-based comparison for all six machines; verify before treating it as causal.${ctComment}`:
        `No strong candidate based on current utilization. CT available for ${count} of 6 instrumented stations. Check stop time and cycle trends.`;
      document.getElementById("lastUpdated").textContent=`Capacity updated: ${new Date().toLocaleTimeString()}`;
    }catch(error){
      console.error("Capacity refresh failed",error);
      if(version===capacityRequestVersion) summary.textContent="Capacity refresh failed; check machine connectivity.";
    }
  }

  document.getElementById('capacityGrid').addEventListener('click', event=>{
    const card=event.target.closest('[data-capacity-machine]');
    if(!card||card.tabIndex<0)return;
    const id=card.dataset.capacityMachine;
    if(flippedCapacityCards.has(id))flippedCapacityCards.delete(id);
    else flippedCapacityCards.add(id);
    card.classList.toggle('flipped',flippedCapacityCards.has(id));
  });
  document.getElementById('capacityGrid').addEventListener('keydown', event=>{
    if(event.key!=='Enter'&&event.key!==' ')return;
    const card=event.target.closest('[data-capacity-machine]');
    if(!card||card.tabIndex<0)return;
    event.preventDefault();card.click();
  });

