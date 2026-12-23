  let gapAlertRows=[];
  let gapAlertReportWindow=null;
  const gapStamp=value=>String(value).replace('T',' ').slice(0,19);
  function buildGapAlertGroups(rows,thresholdMode,windowSeconds){
    const alerts=[];
    for(const row of rows){
      const ct=row.ct;
      if(row.error||!ct?.available||ct.truncated)continue;
      const threshold=thresholdMode==='iqr'
        ? (Number.isFinite(ct.gap_q1_sec)&&Number.isFinite(ct.gap_q3_sec)
          ? ct.gap_q3_sec+1.5*Math.max(0,ct.gap_q3_sec-ct.gap_q1_sec):NaN)
        : Number(thresholdMode);
      for(const point of ct.gap_points||[]){
        const seconds=Number(point.seconds), time=new Date(point.timestamp).getTime();
        if(!Number.isFinite(seconds)||seconds<0||!Number.isFinite(time)||!Number.isFinite(threshold))continue;
        if(thresholdMode!=='0'&&seconds<=threshold)continue;
        // Use wall-clock arithmetic for the machine's timezone-free timestamps.
        const wallTime=Date.parse(String(point.timestamp).replace(' ','T')+'Z');
        if(!Number.isFinite(wallTime))continue;
        const gapStart=new Date(wallTime-Math.round(seconds*1000)).toISOString().slice(0,23).replace('T',' ');
        alerts.push({gapStart,machine:row.machine,seconds,time,timestamp:point.timestamp,threshold,gapType:point.gap_type,nextVisionCycle:point.vision_cycle_no});
      }
    }
    alerts.sort((a,b)=>a.time-b.time||b.seconds-a.seconds);
    const groups=[];
    for(const alert of alerts){
      let group=groups[groups.length-1];
      // Anchor each cluster at its earliest timestamp to prevent unlimited chaining.
      if(!group||alert.time-group.start>windowSeconds*1000){
        group={start:alert.time,gapStart:alert.gapStart,gapEnd:alert.timestamp,items:[],max:0};groups.push(group);
      }
      group.items.push(alert);
      if(alert.gapStart<group.gapStart)group.gapStart=alert.gapStart;
      group.gapEnd=alert.timestamp;
      group.max=Math.max(group.max,alert.seconds);
    }
    groups.forEach(group=>group.items.sort((a,b)=>b.seconds-a.seconds||a.time-b.time));
    return groups.sort((a,b)=>b.max-a.max||b.start-a.start);
  }
  function renderGapAlerts(){
    const target=document.getElementById('gapAlertList');
    const mode=document.getElementById('gapAlertThreshold').value;
    const windowSeconds=Number(document.getElementById('gapAlertWindow').value);
    const groups=buildGapAlertGroups(gapAlertRows,mode,windowSeconds);
    const valid=gapAlertRows.filter(r=>!r.error&&r.ct?.available&&!r.ct.truncated&&r.ct.gap_points?.length);
    const missing=gapAlertRows.filter(r=>CT_MACHINE_IDS.has(r.machine.id)&&!valid.includes(r));
    const note=missing.length?`<div class="capacityNote capacityWarningText">Gap data unavailable: ${missing.map(r=>capEsc(r.machine.label)).join(', ')}</div>`:'';
    const timeline=document.getElementById('capacityGapTimeline');
    if(!groups.length){
      const message=`<div class="subtitle">${valid.length?'No gaps exceed the selected threshold.':'No timestamped gap data available.'}</div>`;
      target.innerHTML=message+note;
      delete target.dataset.markup;
      timeline.innerHTML=message;
      delete timeline.dataset.markup;
      return;
    }
    // Keep expanded groups open when the live view refreshes or ranks change.
    const markup=gapAlertMarkup(groups)+note;
    if(target.dataset.markup!==markup){
      const expanded=new Set(Array.from(target.querySelectorAll('details[open]'),item=>item.dataset.groupKey));
      target.innerHTML=gapAlertMarkup(groups,expanded)+note;
      target.dataset.markup=markup;
    }
    const chart=gapReportTimeline(groups);
    if(timeline.dataset.markup!==chart){
      timeline.innerHTML=chart;
      timeline.dataset.markup=chart;
    }
  }
  function gapAlertMarkup(groups,expanded=new Set()){
    const max=groups[0].max;
    return `<div class="subtitle">${groups.reduce((n,g)=>n+g.items.length,0)} gaps · ${groups.length} time groups · ranked by longest gap</div>`+groups.map((group,index)=>{
      const heading=`#${index+1} ${capEsc(gapStamp(group.gapStart))} - ${capEsc(gapStamp(group.gapEnd))}`;
      const rows=group.items.map(item=>`<div class="gapAlertRow"><strong>${capFmt(item.seconds/60)} mins</strong><b>${capEsc(item.machine.label)} (${capEsc(item.machine.id)})</b><div class="subtitle">Resumed at ${capEsc(gapStamp(item.timestamp))}</div><div class="gapAlertBar" style="width:${Math.max(1,max>0?item.seconds/max*100:0)}%"></div></div>`).join('');
      const count=new Set(group.items.map(item=>item.machine.id)).size;
      const key=`${group.gapStart}|${group.gapEnd}`;
      const span=(gapWallTime(group.gapEnd)-gapWallTime(group.gapStart))/1000;
      const duration=span<60 ? `${Number(span.toFixed(3))} s` : `${capFmt(span/60)} min`;
      return `<details class="gapAlertGroup" data-gap-rank="${index+1}" data-group-key="${capEsc(key)}"${expanded.has(key)?' open':''}><summary>${heading} <span class="subtitle">· ${duration} · ${count} ${count===1?'machine':'machines'}</span></summary>${rows}</details>`;
    }).join('');
  }
  function gapReportData(groups,mode,windowSeconds){
    const fields=['group_rank','group_start','group_end','machine_id','machine_name',
      'gap_start','gap_end','gap_seconds','threshold_seconds','threshold_method','group_window_seconds','gap_type','next_vision_cycle_no'];
    const stamp=value=>String(value).replace('T',' ');
    const method=mode==='iqr'?'Q3 + 1.5×IQR':mode==='0'?'All gaps':'Fixed seconds';
    const records=[];
    for(const [index,group] of groups.entries()){
      for(const item of group.items){
        records.push([index+1,gapStamp(group.gapStart),gapStamp(group.gapEnd),item.machine.id,item.machine.label,
          item.gapStart,stamp(item.timestamp),item.seconds,item.threshold,method,windowSeconds,item.gapType||"",item.nextVisionCycle??""]);
      }
    }
    return {fields,records};
  }
  function gapReportCsv(report){
    const cell=value=>{
      let text=String(value??'');
      // Prevent spreadsheet formulas in machine labels or other text cells.
      if(typeof value==='string'&&/^[=+\-@\t\r]/.test(text))text="'"+text;
      return '"'+text.replace(/"/g,'""')+'"';
    };
    return '\uFEFF'+[report.fields,...report.records].map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n';
  }
  const gapWallTime=value=>Date.parse(String(value).replace(' ','T')+'Z');
  function gapReportTimeline(groups){
    const start=Math.min(...groups.map(group=>gapWallTime(group.gapStart)));
    const end=Math.max(...groups.map(group=>gapWallTime(group.gapEnd)));
    const minute=60000;
    const step=[1,5,10,15,30,60,120,360,720,1440].find(n=>(end-start)<=n*minute*5)
      || Math.ceil((end-start)/(5*1440*minute))*1440;
    const tickMs=step*minute;
    const axisStart=Math.floor(start/tickMs)*tickMs;
    const axisEnd=Math.max(axisStart+tickMs,Math.ceil(end/tickMs)*tickMs);
    const x=time=>60+(time-axisStart)/(axisEnd-axisStart)*664;
    const changes=new Map();
    const groupSpans=groups.map(group=>group.items.map(item=>({
      start:gapWallTime(item.gapStart),end:gapWallTime(item.timestamp)
    })).filter(span=>span.end>span.start));
    for(const spans of groupSpans){
      for(const {start,end} of spans){
        changes.set(start,(changes.get(start)||0)+1);
        changes.set(end,(changes.get(end)||0)-1);
      }
    }
    const relatedRanks=(start,end)=>groupSpans.flatMap((spans,index)=>
      spans.some(span=>span.start<end && span.end>start)?[index+1]:[]
    ).join(' ');
    // Keep boundaries where one gap resumes and another starts at the same instant.
    const times=[...changes.keys()].sort((a,b)=>a-b);
    const colors=['#315383','#528fe0','#82b8f5','#c4e1ff'];
    const y=54;
    const format=time=>new Date(time).toISOString().slice(0,23).replace('T',' ').replace(/\.000$/,'');
    const duration=ms=>ms<minute ? `${Number((ms/1000).toFixed(1))}s` : `${(ms/minute).toFixed(1)}m`;
    const intervals=[];
    const blocks=[];
    let active=0;
    let peak=0;
    for(let i=0;i<times.length-1;i++){
      const start=times[i];
      const end=times[i+1];
      active+=changes.get(start);
      if(active===0)continue;
      peak=Math.max(peak,active);
      intervals.push({start,end,active});
    }

    const chunks=[];
    for(const interval of intervals){
      let chunk=chunks[chunks.length-1];
      if(!chunk || interval.start-chunk.end>=minute){
        chunk={start:interval.start,end:interval.end,gapMs:0,intervals:[]};
        chunks.push(chunk);
      }
      chunk.end=interval.end;
      chunk.gapMs+=interval.end-interval.start;
      chunk.intervals.push(interval);
    }

    for(const chunk of chunks){
      const width=x(chunk.end)-x(chunk.start);
      const total=duration(chunk.gapMs);
      const chunkLabel=`Chunk ${format(chunk.start)} to ${format(chunk.end)} · Total gap time ${total} · Elapsed span ${duration(chunk.end-chunk.start)}`;
      blocks.push(`<rect x="${x(chunk.start)}" y="5" width="${width}" height="19" rx="3" fill="#0e7490" data-gap-ranks="${relatedRanks(chunk.start,chunk.end)}" role="button" tabindex="0" aria-label="${chunkLabel}"><title>${chunkLabel}</title></rect>`);
      if(width>=total.length*8+8){
        blocks.push(`<text x="${x(chunk.start)+width/2}" y="19" text-anchor="middle" pointer-events="none">${total}</text>`);
      }
      for(const {start,end,active} of chunk.intervals){
        const label=`${format(start)} to ${format(end)} · ${active} active ${active===1?'gap':'gaps'} · Total gap time in chunk ${total}`;
        const color=colors[Math.min(active,colors.length)-1];
        blocks.push(`<rect x="${x(start)}" y="32" width="${x(end)-x(start)}" height="16" fill="${color}" data-gap-ranks="${relatedRanks(start,end)}" role="button" tabindex="0" aria-label="${label}"><title>${label}</title></rect>`);
      }
    }
    const legend=colors.slice(0,peak).map((color,index)=>{
      const count=index===colors.length-1 && peak>colors.length ? `${colors.length}+` : index+1;
      return `<span><i style="background:${color}"></i>${count} active</span>`;
    }).join('');
    const ticks=[];
    const showDate=new Date(axisStart).getUTCDate()!==new Date(axisEnd).getUTCDate() || axisEnd-axisStart>=86400000;
    for(let tick=axisStart;tick<=axisEnd;tick+=tickMs){
      const label=new Date(tick).toISOString().slice(showDate?5:11,16).replace('T',' ');
      const anchor=tick===axisStart?'start':tick===axisEnd?'end':'middle';
      ticks.push(`<line x1="${x(tick)}" x2="${x(tick)}" y1="4" y2="${y}" stroke="#293750"/><text x="${x(tick)}" y="${y+19}" text-anchor="${anchor}">${label}</text>`);
    }
    return `<svg viewBox="0 0 750 ${y+47}" role="group" aria-label="Merged gap chunks and simultaneous gap counts by time">
      ${ticks.join('')}<path d="M60 ${y}H724" stroke="#64748b"/>${blocks.join('')}
      <text x="392" y="${y+39}" text-anchor="middle">Local time</text>
    </svg>
    <div class="gapCountLegend"><span>Peak ${peak}</span>${legend}</div>`;
  }

  function bindGapTimelineSelection(timeline,list){
    function selectBlock(event){
      if(event.type==='keydown' && event.key!=='Enter' && event.key!==' ')return;
      const block=event.target.closest('[data-gap-ranks]');
      if(!block)return;
      event.preventDefault();
      const ranks=new Set(block.dataset.gapRanks.split(' '));
      let firstMatch;
      for(const group of list.querySelectorAll('[data-gap-rank]')){
        const matched=ranks.has(group.dataset.gapRank);
        group.classList.toggle('gapAlertMatch',matched);
        if(matched && !firstMatch)firstMatch=group;
      }
      firstMatch?.scrollIntoView({block:'nearest'});
    }
    timeline.addEventListener('click',selectBlock);
    timeline.addEventListener('keydown',selectBlock);
  }

  function gapReportHtml(groups,mode,windowSeconds,reportWindow){
    const windowText=reportWindow
      ? `${gapStamp(localIso(reportWindow.start))} to ${gapStamp(localIso(reportWindow.end))}${reportWindow.weekdays?' (weekdays only)':''}`
      : '';
    const threshold=mode==='iqr'?'Q3 + 1.5 × IQR per machine':mode==='0'?'All gaps':`${mode} seconds`;
    return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Capacity Gap Report</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #0b1220; color: #edf2fa; font: 14px/1.5 system-ui, sans-serif; }
  main { max-width: 850px; margin: auto; padding: 24px 16px; }
  h1 { margin: 0 0 4px; font-size: 25px; }
  h2 { margin: 0; font-size: 17px; }
  p { margin: 5px 0; }
  .subtitle { color: #aebbd0; font-size: 12px; }
  .panel { margin-top: 16px; padding: 16px; background: #111b2e; border: 1px solid #293750; border-radius: 12px; }
  .gapAlertGroup { margin-top: 12px; padding: 10px 12px 2px; border: 1px solid #293750; border-radius: 9px; }
    .gapAlertGroup.gapAlertMatch{border-color:#fbbf24;background:rgba(251,191,36,.13);}
    .gapAlertMatch summary{color:#fde68a;}
    [data-gap-ranks]{cursor:pointer;}
  .gapAlertGroup summary { cursor: pointer; padding-bottom: 7px; }
  .gapAlertGroup header, .gapAlertGroup summary { margin-bottom: 7px; color: #fbbf24; font-size: 13px; font-weight: bold; }
  .gapAlertRow { border-top: 1px solid #293750; padding: 8px 0; }
  .gapAlertRow strong { float: right; color: #fca5a5; padding-left: 8px; }
  .gapAlertBar { height: 4px; margin-top: 6px; border-radius: 3px; background: #f87171; }
  .chart { margin-top: 10px; overflow-x: auto; }
  svg { width: 100%; min-width: 540px; display: block; }
  svg text { fill: #b9c6d9; font: 12px system-ui, sans-serif; }
  svg rect:hover, svg rect:focus { stroke: white; stroke-width: 1; }
  .gapCountLegend { display: flex; flex-wrap: wrap; gap: 4px 12px; color: #b9c6d9; font-size: 12px; }
  .gapCountLegend i { display: inline-block; width: 10px; height: 10px; margin-right: 5px; }
</style>
</head>
<body><main>
  <h1>Capacity Gap Report</h1>
  ${windowText? `<p class="subtitle">Report window · ${capEsc(windowText)}</p>` : ''}
  <p class="subtitle">Threshold ${capEsc(threshold)} · Resume grouping window ${windowSeconds} seconds</p>
  <section class="panel" aria-labelledby="timeline">
    <h2 id="timeline">Gap timelines</h2>
    <p class="subtitle">Top · Gap chunks merge overlaps and breaks shorter than one minute. Total gap time counts each moment with an active gap once.</p>
    <p class="subtitle">Bottom · Brighter blocks show more simultaneous gaps. Hover for details or click a block to highlight related groups.</p>
    <div class="chart" id="exportedGapTimeline">${gapReportTimeline(groups)}</div>
  </section>
  <section class="panel" id="exportedGapList" aria-labelledby="ranking">
    <h2 id="ranking">Long-gap alert ranking</h2>
    ${gapAlertMarkup(groups)}
  </section>
</main>
<script>
${bindGapTimelineSelection.toString()}
bindGapTimelineSelection(document.getElementById('exportedGapTimeline'),document.getElementById('exportedGapList'));
<\/script>
</body>
</html>`;
  }
  bindGapTimelineSelection(document.getElementById('capacityGapTimeline'),document.getElementById('gapAlertList'));
  document.getElementById('exportGapReport').addEventListener('click',()=>{
    const mode=document.getElementById('gapAlertThreshold').value;
    const windowSeconds=Number(document.getElementById('gapAlertWindow').value);
    const groups=buildGapAlertGroups(gapAlertRows,mode,windowSeconds);
    if(!groups.length)return;
    const format=document.getElementById('gapReportFormat').value;
    const html=format==='html';
    const content=html?gapReportHtml(groups,mode,windowSeconds,gapAlertReportWindow)
      :gapReportCsv(gapReportData(groups,mode,windowSeconds));
    const type=html?'text/html;charset=utf-8':'text/csv;charset=utf-8';
    const url=URL.createObjectURL(new Blob([content],{type}));
    const link=document.createElement('a');
    link.href=url;
    const timestamp=localIso(new Date()).replace(/[-:]/g,'').replace('T','_');
    link.download=`gap_report_${timestamp.slice(0,4)}-${timestamp.slice(4,6)}-${timestamp.slice(6,8)}_${timestamp.slice(9)}.${format}`;
    document.body.appendChild(link);link.click();link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  for(const id of ['gapAlertThreshold','gapAlertWindow'])document.getElementById(id).addEventListener('change',renderGapAlerts);

