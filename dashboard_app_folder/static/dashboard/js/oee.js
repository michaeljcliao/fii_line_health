  function formatOeeDuration(seconds){
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    return `${hours}h ${String(minutes).padStart(2,"0")}m ${String(secs).padStart(2,"0")}s`;
  }

  function escapeHtml(value){
    return String(value ?? "").replace(/[&<>'"]/g, ch => ({
      "&":"&amp;", "<":"&lt;", ">":"&gt;", "'":"&#39;", '"':"&quot;"
    })[ch]);
  }

  function renderOeeRows(rows){
    const body = document.getElementById("oeeTableBody");
    const wrap = document.getElementById("oeeTableWrap");
    body.innerHTML = "";
    if (!Array.isArray(rows) || rows.length === 0){
      wrap.style.display = "none";
      return;
    }

    body.innerHTML = rows.map((row, index) => {
      const states = row.line_state_seconds || {};
      return `<tr data-oee-index="${index}">
        <td>${escapeHtml(row.label || row.key || "-")}</td>
        <td>${formatOeeDuration(states.run)}</td>
        <td>${formatOeeDuration(states.idle)}</td>
        <td>${formatOeeDuration(states.stop)}</td>
        <td>${formatOeeDuration(states.unknown)}</td>
        <td>${formatOeeDuration(row.total_seconds)}</td>
        <td>${Number(row.coverage_pct || 0).toFixed(2)}%</td>
        <td>${Number(row.yield_pass || 0).toLocaleString()}</td>
        <td>${Number(row.yield_failed || 0).toLocaleString()}</td>
        <td>${Number(row.total_yield || 0).toLocaleString()}</td>
        <td>${Number(row.ideal_yield || 0).toLocaleString(undefined,{maximumFractionDigits:2})}</td>
        <td>${Number(row.availability_pct || 0).toFixed(2)}%</td>
        <td>${Number(row.performance_pct || 0).toFixed(2)}%</td>
        <td>${Number(row.quality_pct || 0).toFixed(2)}%</td>
        <td class="oeeValue">${Number(row.oee_pct || 0).toFixed(2)}%</td>
      </tr>`;
    }).join("");
    wrap.style.display = "block";
  }


  // OEE visualization: uses only the existing API's calculated percentages.
  const OEE_METRICS = {oee_pct:"OEE",availability_pct:"Availability",performance_pct:"Performance",quality_pct:"Quality"};
  const OEE_SERIES = [{id:"s1",name:"1st Shift",color:"#60a5fa"},{id:"s2",name:"2nd Shift",color:"#2dd4bf"},{id:"s3",name:"3rd Shift",color:"#c084fc"}];
  const oeePlot = {rows:[],periods:[],series:[],metric:"oee_pct",hidden:new Set(),selected:null,granularity:"shift_day"};
  function oeeShift(value){
    const v=String(value??"").trim().toLowerCase();
    const m=v.match(/^(?:s|shift\s*)?([123])(?:st|nd|rd)?(?:\s*shift)?$/);
    return m ? "s"+m[1] : null;
  }
  function oeeValue(row, metric){
    if (!row || row[metric] == null || row[metric] === "" || (row.coverage_pct != null && Number(row.coverage_pct)<=0)) return null;
    const n=Number(row[metric]); return Number.isFinite(n) && n>=0 ? n : null;
  }
  function oeePeriodLabel(period){return oeePlot.granularity.includes("week") ? "Week of "+period : period;}
  function initOeePlot(rows, granularity){
    const visual=document.getElementById("oeeVisuals");
    oeePlot.rows=Array.isArray(rows)?rows:[]; oeePlot.granularity=granularity;
    oeePlot.hidden.clear(); oeePlot.selected=null; oeePlot.metric="oee_pct";
    const shifted=granularity.startsWith("shift_");
    oeePlot.series=shifted?OEE_SERIES:[{id:"all",name:"All Shifts",color:"#60a5fa"}];
    const map=new Map();
    oeePlot.rows.forEach((row,index)=>{
      const key=String(row.key??"");
      const period=(key.match(/^\d{4}-\d{2}(?:-\d{2})?/) || String(row.label??"").match(/\d{4}-\d{2}(?:-\d{2})?/))?.[0];
      const shift=shifted?(oeeShift(row.shift)||oeeShift(key.split("|")[1])||oeeShift(String(row.label??"").match(/[123](?:st|nd|rd) Shift/i)?.[0])):"all";
      if(!period||!shift)return;
      if(!map.has(period))map.set(period,{key:period,rows:{},indices:[]});
      const item=map.get(period);item.rows[shift]=row;item.indices.push(index);
    });
    const keys=[...map.keys()].sort();
    // Insert missing calendar buckets so a line never bridges missing dates/weeks.
    if(keys.length){
      const cursor=new Date(keys[0]+(keys[0].length===7?"-01":"")+"T00:00:00Z");
      const last=keys[keys.length-1];
      for(let i=0;i<20000;i++){
        const key=cursor.toISOString().slice(0,granularity==="month"?7:10);
        if(key>last)break;
        if(!map.has(key))map.set(key,{key,rows:{},indices:[]});
        if(granularity==="month")cursor.setUTCMonth(cursor.getUTCMonth()+1);
        else cursor.setUTCDate(cursor.getUTCDate()+(granularity.includes("week")?7:1));
      }
    }
    oeePlot.periods=[...map.values()].sort((a,b)=>a.key.localeCompare(b.key));
    visual.hidden=!oeePlot.rows.length;
    if(visual.hidden)return;
    renderOeeCards(); renderOeeChart();
  }
  function renderOeeCards(){
    const periods=oeePlot.periods, latest=periods.at(-1), previous=periods.at(-2);
    document.getElementById("oeeSummaryCards").innerHTML=oeePlot.series.map(series=>{
      const current=oeeValue(latest?.rows[series.id],"oee_pct"), prior=oeeValue(previous?.rows[series.id],"oee_pct");
      const delta=current===null||prior===null?null:current-prior;
      return `<div class="oeeCard"><div style="color:${series.color};font-weight:800;font-size:13px;">${series.name} OEE</div><div class="oeeCardValue" style="color:${series.color}">${current===null?"—":current.toFixed(2)+"%"}</div><div class="subtitle">${latest?escapeHtml(oeePeriodLabel(latest.key)):"No recognized periods"}</div><div style="font-size:12px;margin-top:6px;color:${delta===null?"var(--muted)":delta>=0?"#86efac":"#fca5a5"}">${delta===null?"No comparable previous period":`${delta>=0?"+":""}${delta.toFixed(2)} pp vs previous period`}</div></div>`;
    }).join("");
  }
  function inspectOeePeriod(index, select=false){
    const p=oeePlot.periods[index]; if(!p)return;
    document.getElementById("oeeInspect").innerHTML=`<strong>${escapeHtml(oeePeriodLabel(p.key))}</strong>`+oeePlot.series.filter(s=>!oeePlot.hidden.has(s.id)).map(s=>{
      const v=oeeValue(p.rows[s.id],oeePlot.metric);
      return `<span style="color:${s.color}">${s.name}: <b>${v===null?"—":v.toFixed(2)+"%"}</b></span>`;
    }).join("");
    const marker=document.getElementById("oeeHoverMarker");
    if(marker){const x=document.querySelector(`#oeeChart [data-period="${index}"]`)?.dataset.x;if(x){marker.setAttribute("x1",x);marker.setAttribute("x2",x);marker.setAttribute("visibility","visible");}}
    if(select){
      oeePlot.selected=index;
      document.querySelectorAll("#oeeTableBody tr").forEach(tr=>tr.classList.toggle("oeeSelected",p.indices.includes(Number(tr.dataset.oeeIndex))));
    }
  }
  function renderOeeChart(){
    const {periods,series,metric,hidden}=oeePlot;
    const chart=document.getElementById("oeeChart");
    document.getElementById("oeeTrendTitle").textContent=`Line ${OEE_METRICS[metric]} Trend`;
    document.getElementById("oeeTrendSubtitle").textContent=`${periods.length} periods · ${oeePlot.granularity.includes("week")?"Weekly":oeePlot.granularity==="month"?"Monthly":"Daily"}${series.length===3?" by shift":" · all shifts"}`;
    document.querySelectorAll("#oeeMetricBar button").forEach(b=>{const active=b.dataset.metric===metric;b.classList.toggle("active",active);b.setAttribute("aria-pressed",String(active));});
    const legend=document.getElementById("oeeLegend");
    legend.innerHTML=series.map(s=>`<button type="button" data-series="${s.id}" aria-pressed="${!hidden.has(s.id)}"><span style="color:${s.color}">●</span> ${s.name}</button>`).join("");
    legend.querySelectorAll("button").forEach(b=>b.onclick=()=>{const id=b.dataset.series;hidden.has(id)?hidden.delete(id):hidden.add(id);renderOeeChart();});
    if(!periods.length){chart.innerHTML='<p class="subtitle">No recognized period keys in API response.</p>';document.getElementById("oeeInspect").textContent="";return;}
    const W=Math.max(900,periods.length*38+100), H=300,L=62,R=35,T=20,B=245;
    chart.style.minWidth=`${Math.max(560,periods.length*32+90)}px`;
    let max=100;
    for(const p of periods)for(const s of series){const v=oeeValue(p.rows[s.id],metric);if(v!==null)max=Math.max(max,v);}
    max=Math.ceil(max/25)*25;
    const x=i=>periods.length===1?(L+W-R)/2:L+i*(W-R-L)/(periods.length-1);
    const y=v=>B-v/max*(B-T);
    let svg=`<svg viewBox="0 0 ${W} ${H}" role="group" aria-label="${OEE_METRICS[metric]} historical line chart">`;
    for(let i=0;i<=4;i++){const v=max*i/4, yy=y(v);svg+=`<line x1="${L}" x2="${W-R}" y1="${yy}" y2="${yy}" stroke="#334155" stroke-dasharray="3 5"/><text x="${L-10}" y="${yy+4}" text-anchor="end">${Number(v.toFixed(1))}%</text>`;}
    const step=Math.max(1,Math.ceil(periods.length/Math.max(5,Math.floor(W/90))));
    periods.forEach((p,i)=>{if(i%step===0||i===periods.length-1)svg+=`<text x="${x(i)}" y="${B+23}" text-anchor="middle">${escapeHtml(p.key)}</text>`;});
    series.filter(s=>!hidden.has(s.id)).forEach(s=>{
      let path="",open=false;
      periods.forEach((p,i)=>{const v=oeeValue(p.rows[s.id],metric);if(v===null){open=false;return;}path+=`${open?"L":"M"}${x(i)},${y(v)} `;open=true;});
      svg+=`<path d="${path}" fill="none" stroke="${s.color}" stroke-width="2.8" stroke-linejoin="round"/>`;
      periods.forEach((p,i)=>{const v=oeeValue(p.rows[s.id],metric);if(v!==null)svg+=`<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="${s.color}" stroke="#111a2e" stroke-width="1.2"/>`;});
    });
    svg+=`<line id="oeeHoverMarker" x1="0" x2="0" y1="${T}" y2="${B}" stroke="#94a3b8" stroke-dasharray="4 4" visibility="hidden" pointer-events="none"/>`;
    periods.forEach((p,i)=>{const left=i===0?L-15:(x(i-1)+x(i))/2;const right=i===periods.length-1?W-R+15:(x(i)+x(i+1))/2;svg+=`<rect data-period="${i}" data-x="${x(i)}" x="${left}" y="${T}" width="${right-left}" height="${B-T+30}" fill="transparent" tabindex="0" role="button" aria-label="Inspect ${escapeHtml(p.key)}"/>`;});
    chart.innerHTML=svg+"</svg>";
    chart.querySelectorAll("[data-period]").forEach(el=>{const i=Number(el.dataset.period);el.onpointerenter=()=>inspectOeePeriod(i);el.onfocus=()=>inspectOeePeriod(i);el.onclick=()=>inspectOeePeriod(i,true);el.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();inspectOeePeriod(i,true);}};});
    inspectOeePeriod(oeePlot.selected??periods.length-1);
  }

  async function calculateOee(){
    const startDate = document.getElementById("oeeStartDate").value;
    const endDate = document.getElementById("oeeEndDate").value;
    const granularity = document.getElementById("oeeGranularity").value;
    const button = document.getElementById("calculateOeeBtn");
    const status = document.getElementById("oeeStatus");

    status.classList.remove("error");
    if (!startDate || !endDate){
      status.textContent = "Select both a start date and an end date.";
      status.classList.add("error");
      return;
    }
    if (endDate < startDate){
      status.textContent = "End Date must be the same as or later than Start Date.";
      status.classList.add("error");
      return;
    }

    const params = new URLSearchParams({
      granularity,
      start_date: startDate,
      end_date: endDate,
    });
    button.disabled = true;
    status.textContent = "Retrieving Screw 2 and cobot data and calculating OEE...";
    document.getElementById("oeeTableWrap").style.display = "none";
    document.getElementById("oeeVisuals").hidden = true;

    try{
      const response = await fetch(`/api/line/oee?${params.toString()}`, {cache:"no-store"});
      const data = await response.json().catch(() => ({}));
      if (!response.ok){
        const details = data.failures
          ? Object.entries(data.failures).map(([id, message]) => `${id}: ${message}`).join("; ")
          : (data.error || `Request failed (${response.status})`);
        throw new Error(details);
      }
      renderOeeRows(data.rows);
      initOeePlot(data.rows, granularity);
      status.textContent = `${data.rows.length} result row(s). Ideal rate: ${data.ideal_rate_boards_per_run_hour} boards per RUN hour.`;
    } catch(error){
      renderOeeRows([]);
      initOeePlot([], granularity);
      status.textContent = `OEE calculation failed: ${error.message}`;
      status.classList.add("error");
    } finally {
      button.disabled = false;
    }
  }


