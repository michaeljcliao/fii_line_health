  // ---- Capacity Report: reuses existing selected-window yield/runtime aggregation.
  // CT is fetched as a compact summary; raw events never enter the browser.
  const CT_MACHINE_IDS = new Set(["hs", "screw1", "screw2", "cobot1", "cobot2", "cobot3"]);
  let capacityRequestVersion = 0;

  function localIso(dt){
    // SQL timestamps are station-local, not UTC. Preserve local wall-clock time.
    const p = n => String(n).padStart(2,"0");
    return `${dt.getFullYear()}-${p(dt.getMonth()+1)}-${p(dt.getDate())}T${p(dt.getHours())}:${p(dt.getMinutes())}:${p(dt.getSeconds())}`;
  }
  function ctWindow(dateVal){
    if (!dateVal){
      const {wsMs,weMs}=getLiveWindowMs();
      return {start:new Date(wsMs),end:new Date(weMs),live:true,weekdays:false};
    }
    const d=new Date(dateVal+"T00:00:00");
    if (inquiryQMode==="production"){
      const { start, end } = productionDayWindow(dateVal);
      return {start,end,live:false,weekdays:false};
    }
    if (inquiryQMode==="shift"){
      const {wsMs,weMs}=shiftWindowMsForDate(dateVal,inquiryShift);
      return {start:new Date(wsMs),end:new Date(weMs),live:false,weekdays:false};
    }
    if (inquiryQMode==="week"){
      const mon=mondayOfWeek(dateVal);
      const end=new Date(mon);end.setDate(mon.getDate()+5);
      return {start:mon,end,live:false,weekdays:false};
    }
    if (inquiryQMode==="month"){
      const start=new Date(d.getFullYear(),d.getMonth(),1);
      const next=new Date(d.getFullYear(),d.getMonth()+1,1);
      const today=new Date();today.setHours(0,0,0,0);
      const end=d.getFullYear()===today.getFullYear()&&d.getMonth()===today.getMonth()
        ? new Date(Math.min(next.getTime(),today.getTime())) : next;
      return {start,end,live:false,weekdays:false};
    }
    const end=new Date(d);end.setDate(d.getDate()+1);
    return {start:d,end,live:false,weekdays:false};
  }
  async function fetchCtStats(machineId,dateVal){
    if (!CT_MACHINE_IDS.has(machineId))return null;
    const w=ctWindow(dateVal);
    if (w.end<=w.start)return null;
    const q=new URLSearchParams({start:localIso(w.start),end:localIso(w.end),live:w.live?"1":"0",weekdays_only:w.weekdays?"1":"0"});
    const res=await fetch(`/api/cycle_time/${encodeURIComponent(machineId)}?${q}`,{cache:"no-store"});
    if (!res.ok)throw new Error(`CT API ${res.status}`);
    return await res.json();
  }
  function capFmt(value,suffix=""){
    return Number.isFinite(value) ? `${value.toFixed(1)}${suffix}` : "—";
  }
  function capEsc(value){
    return String(value).replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[ch]));
  }
  function capacityMetrics(data,y){
    const top=data.top||{};
    const run=Math.max(0,Number(top.run_seconds||0));
    const idle=Math.max(0,Number(top.idle_seconds||0));
    const stop=Math.max(0,Number(top.stop_seconds||0));
    const window=Math.max(1,Number(top.adjusted_window_seconds)||
      (new Date(top.window_end)-new Date(top.window_start))/1000||1);
    const units=y.total;
    const actual=units*3600/window;
    const observed=run>0?units*3600/run:null;
    const known=run+idle+stop;
    const unknown=Math.max(0,window-known);
    return {actual,observed,runPct:100*run/window,idlePct:100*idle/window,
      stopPct:100*stop/window,unknownPct:100*unknown/window,units,
      headroom:observed===null?null:observed-actual};
  }
  // Preserve the selected side when the live dashboard refreshes every 10 seconds.
  const flippedCapacityCards = new Set();
  function capGapBox(ct){
    const vals=[ct?.gap_min_sec,ct?.gap_q1_sec,ct?.gap_median_sec,
      ct?.gap_q3_sec,ct?.gap_max_sec,ct?.gap_avg_sec];
    if(vals.some(v=>!Number.isFinite(v)))return '<div class="subtitle">Gap distribution unavailable</div>';
    const [min,q1,median,q3,max,mean]=vals;
    const axisMax=Math.max(max,1); const x=v=>14+(Math.max(0,v)/axisMax)*242;
    return `<div class="capacityGapStats"><div class="capacityGapStatsLabel">Inter-cycle gap · ${ct.gap_count||0} gaps (seconds)</div>
      <svg class="capacityGapBox" viewBox="0 0 270 86" role="img" aria-label="Gap distribution: minimum ${min}, first quartile ${q1}, median ${median}, third quartile ${q3}, maximum ${max}, mean ${mean} seconds">
        <line x1="${x(min)}" y1="35" x2="${x(max)}" y2="35" stroke="#a5b4c7" stroke-width="2"/>
        <line x1="${x(min)}" y1="24" x2="${x(min)}" y2="46" stroke="#a5b4c7" stroke-width="2"/>
        <line x1="${x(max)}" y1="24" x2="${x(max)}" y2="46" stroke="#a5b4c7" stroke-width="2"/>
        <rect x="${x(q1)}" y="22" width="${Math.max(1,x(q3)-x(q1))}" height="26" fill="#395f85" stroke="#93c5fd" rx="3"/>
        <line x1="${x(median)}" y1="21" x2="${x(median)}" y2="49" stroke="#fff" stroke-width="2"/>
        <path d="M${x(mean)} 14 l5 6 -5 6 -5 -6 Z" fill="#fbbf24" stroke="#111827" stroke-width="0.6"/>
        <text x="14" y="72" fill="#9ca3af" font-size="10">${capFmt(min)} min</text>
        <text x="256" y="72" fill="#9ca3af" font-size="10" text-anchor="end">${capFmt(max)} max</text>
      </svg>
      <div class="capacityGapStatsRow"><span>Median <b>${capFmt(median)} s</b></span><span>Mean <b style="color:#fbbf24">${capFmt(mean)} s</b></span></div>
    </div>`;
  }
  function capGapChart(ct){
    const points=ct?.gap_points||[];
    if(!points.length)return '<div class="subtitle">No valid consecutive gaps in the selected sample.</div>';
    const W=530,H=230,left=46,right=15,top=12,bottom=36;
    const innerW=W-left-right,innerH=H-top-bottom;
    const values=points.map(p=>Number(p.seconds));
    const ymax=Math.max(1,...values)*1.1;
    const x=i=>left+(points.length===1?innerW/2:i*innerW/(points.length-1));
    const y=v=>top+innerH-(v/ymax)*innerH;
    const plot=values.map((v,i)=>`${i===0?'M':'L'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
    const grid=[0,.25,.5,.75,1].map(f=>{
      const yy=y(ymax*f);return `<line x1="${left}" y1="${yy}" x2="${W-right}" y2="${yy}" stroke="#64748b" stroke-opacity=".25"/><text x="${left-7}" y="${yy+4}" fill="#aeb8c6" font-size="11" text-anchor="end">${(ymax*f).toFixed(0)}</text>`;
    }).join('');
    const ticks=[0,Math.floor((points.length-1)/2),points.length-1].filter((n,i,a)=>a.indexOf(n)===i).map(i=>{
      const stamp=String(points[i].timestamp||'').replace('T',' ');
      return `<text x="${x(i)}" y="${H-14}" fill="#aeb8c6" font-size="10" text-anchor="${i===0?'start':i===points.length-1?'end':'middle'}">${capEsc(stamp.slice(5,16))}</text>`;
    }).join('');
    const dots=points.map((p,i)=>`<circle cx="${x(i)}" cy="${y(values[i])}" r="2.6" fill="#60a5fa"><title>${capEsc(String(p.timestamp).replace('T',' '))}: ${capFmt(values[i])} seconds</title></circle>`).join('');
    return `<svg class="capacityGapChart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Trend of ${points.length} consecutive inter-cycle gaps by timestamp">
      ${grid}<line x1="${left}" y1="${top}" x2="${left}" y2="${top+innerH}" stroke="#94a3b8"/>
      <path d="${plot}" fill="none" stroke="#60a5fa" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      ${dots}${ticks}<text x="10" y="11" fill="#aeb8c6" font-size="11">s</text>
      <text x="${W/2}" y="${H-1}" fill="#aeb8c6" font-size="11" text-anchor="middle">Next cycle start</text>
    </svg>`;
  }
