const $ = (id) => document.getElementById(id);
let pageOffset = 0, pageSize = 100, allEvents = [], dailyChart, actionChart;
let metricIndex = 0, selectedHour = null, heatmapView = "2d", accountProfileLoaded = false;
let monthCursor = new Date(); monthCursor.setDate(1);
let heatmapYear = new Date().getFullYear(), dailyRows = [], selectedDayFilter = "";

async function api(path, options={}) {
  const res = await fetch(path, {headers:{"Content-Type":"application/json"}, ...options});
  const body = await res.json().catch(()=>({}));
  if (!res.ok) throw new Error(body.detail || body.message || `Request failed (${res.status})`);
  return body;
}
function toast(message) {
  const el=$("toast"); el.textContent=message; el.classList.add("show");
  clearTimeout(toast.timer); toast.timer=setTimeout(()=>el.classList.remove("show"),3600);
}
function fmtNum(n){return Number(n||0).toLocaleString()}
function niceDate(s){
  if(!s)return "—";
  const d=new Date(s); return isNaN(d)?"—":d.toLocaleString([], {month:"short",day:"numeric",year:"numeric",hour:"numeric",minute:"2-digit"});
}
function showMetric(index){
  metricIndex=(index+4)%4;
  document.querySelectorAll("#metricTrack .metric").forEach((el,i)=>el.classList.toggle("active",i===metricIndex));
  document.querySelectorAll("#metricDots button").forEach((el,i)=>el.classList.toggle("active",i===metricIndex));
  $("metricPosition").textContent=`${String(metricIndex+1).padStart(2,"0")} / 04`;
}
function setConnection(on){
  $("connectBtn").textContent=on?"Change Google account":"Connect Google Drive";
  $("connectBtn").classList.toggle("ghost",on);
  $("connectBtn").classList.toggle("primary",!on);
  $("disconnectBtn").hidden=!on;
}
async function refreshStatus(){
  try{
    const s=await api("/api/status"); setConnection(s.connected);
    $("statusTitle").textContent=s.phase==="live"?"Live tracking active":s.phase==="historical"?"Importing historical activity":s.connected?"Google Drive connected": "Not connected";
    $("statusMessage").textContent=s.last_error || s.message || "";
    $("startBtn").disabled=!s.connected || s.running;
    $("startBtn").textContent=s.running ? (s.phase==="historical"?`Importing · ${s.history_pages||0} pages`:"Tracking active") : s.historical_done?"Resume tracking":"Import history & start tracking";
    if(s.last_error) $("statusbar").classList.add("error"); else $("statusbar").classList.remove("error");
    if(s.connected && !accountProfileLoaded) await loadAccount(); else if(!s.connected) resetAccount();
  }catch(e){console.error(e)}
}
async function loadSummary(){
  const data=await api("/api/summary");
  $("totalMetric").textContent=fmtNum(data.total);
  $("filesMetric").textContent=fmtNum(data.unique_files);
  const hist=(data.sources.find(x=>x.source==="activity_api")||{}).count||0;
  const changes=(data.sources.find(x=>x.source==="changes_api")||{}).count||0;
  $("historyMetric").textContent=fmtNum(hist); $("changesMetric").textContent=fmtNum(changes);
  $("latestStamp").textContent=data.latest?`Latest event happened at ${niceDate(data.latest)}`:"Latest event happened at —";
  dailyRows=data.daily||[]; renderDaily(dailyRows); renderActions(data.actions||[]); renderHeatmap(dailyRows); renderCalendar(dailyRows); renderContributionSummary(data.contributions||{},dailyRows);
  const select=$("actionFilter"), selected=select.value;
  select.innerHTML='<option>All actions</option>'+data.actions.map(x=>`<option>${esc(x.action)}</option>`).join("");
  if([...select.options].some(o=>o.value===selected))select.value=selected;
}
function renderContributionSummary(stats,rows){
  $("contributionTotal").textContent=fmtNum(stats.total||0);
  $("contributionBest").textContent=fmtNum(stats.best_day||0);
  $("contributionBestDate").textContent=stats.best_day_date?new Date(stats.best_day_date+"T12:00:00").toLocaleDateString([], {month:"short",day:"numeric"}):"No activity yet";
  $("contributionAverage").textContent=Number(stats.average||0).toFixed(2);
  $("longestStreak").textContent=fmtNum(stats.longest_streak||0);
  $("currentStreak").textContent=fmtNum(stats.current_streak||0);
  const active=rows.filter(x=>Number(x.count)>0).map(x=>x.day).sort();
  $("contributionRange").textContent=active.length?`${new Date(active[0]+"T12:00:00").toLocaleDateString([], {month:"short",day:"numeric"})} → ${new Date(active.at(-1)+"T12:00:00").toLocaleDateString([], {month:"short",day:"numeric"})}`:"No contributions yet";
  const shortRange=(a,b)=>a?`${new Date(a+"T12:00:00").toLocaleDateString([], {month:"short",day:"numeric"})} → ${new Date((b||a)+"T12:00:00").toLocaleDateString([], {month:"short",day:"numeric"})}`:"—";
  $("longestStreakDates").textContent=shortRange(stats.longest_start,stats.longest_end);
  $("currentStreakDates").textContent=stats.current_streak?shortRange(stats.current_start,stats.current_end):"No active current streak";
}

function renderDaily(rows){
  const year=new Date().getFullYear();
  const counts=new Map(rows.filter(x=>x.day.startsWith(String(year))).map(x=>[x.day,Number(x.count||0)]));
  const labels=[], values=[];
  for(let d=new Date(year,0,1);d<=new Date(year,11,31);d.setDate(d.getDate()+1)){
    const key=`${year}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
    labels.push(key.slice(5)); values.push(counts.get(key)||0);
  }
  if(dailyChart)dailyChart.destroy();
  dailyChart=new Chart($("dailyChart"),{type:"line",data:{labels,datasets:[{data:values,borderColor:"#1769c2",backgroundColor:"rgba(23,105,194,.10)",fill:true,tension:.28,pointRadius:0,pointHoverRadius:3,borderWidth:2}]},options:{responsive:true,maintainAspectRatio:false,interaction:{intersect:false,mode:"index"},plugins:{legend:{display:false},tooltip:{displayColors:false,callbacks:{title:items=>`${year} · ${items[0]?.label||""}`}}},scales:{x:{grid:{display:false},ticks:{color:"#64748b",maxTicksLimit:12,font:{size:9}}},y:{beginAtZero:true,grid:{color:"#e6edf2"},ticks:{color:"#64748b",precision:0,font:{size:9}}}}}});
}
function renderActions(rows){
  const sorted=rows.slice(0,7), colors=["#1769c2","#16856b","#e5b323","#63a7df","#75b9a6","#f0d36a","#94a3b8"];
  if(actionChart)actionChart.destroy();
  actionChart=new Chart($("actionChart"),{type:"doughnut",data:{labels:sorted.map(x=>x.action),datasets:[{data:sorted.map(x=>x.count),backgroundColor:colors,borderWidth:0,hoverOffset:4}]},options:{responsive:true,maintainAspectRatio:false,cutout:"72%",plugins:{legend:{display:false}}}});
  $("actionLegend").innerHTML=sorted.map((x,i)=>`<span><i style="background:${colors[i]}"></i>${esc(x.action)} · ${fmtNum(x.count)}</span>`).join("");
}
function renderHeatmap(rows){
  const map=new Map(rows.map(x=>[x.day,x.count]));
  const years=rows.map(x=>Number(x.day.slice(0,4))).filter(Number.isFinite);
  const minYear=years.length?Math.min(...years):new Date().getFullYear();
  const maxYear=Math.max(new Date().getFullYear(),years.length?Math.max(...years):new Date().getFullYear());
  if(heatmapYear<minYear)heatmapYear=minYear;
  const select=$("heatmapYear");
  select.innerHTML=Array.from({length:maxYear-minYear+1},(_,i)=>minYear+i).map(y=>`<option value="${y}">${y}</option>`).join("");
  if([...select.options].some(o=>Number(o.value)===heatmapYear))select.value=String(heatmapYear);
  $("prevYear").disabled=heatmapYear<=minYear;
  $("nextYear").disabled=heatmapYear>=maxYear;
  const start=new Date(heatmapYear,0,1), end=new Date(heatmapYear,11,31);
  start.setDate(start.getDate()-start.getDay());
  const max=Math.max(1,...[...map.entries()].filter(([day])=>day.startsWith(String(heatmapYear))).map(([,count])=>count));
  const cells=[], dayCells=[];
  for(let d=new Date(start);d<=end || d.getDay()!==0;d.setDate(d.getDate()+1)){
    const key=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
    const inYear=d.getFullYear()===heatmapYear, count=inYear?(map.get(key)||0):0;
    const level=count===0?0:count/max<.2?1:count/max<.45?2:count/max<.7?3:4;
    const isSelected=inYear&&selectedDayFilter===key;
    const attrs=inYear?`data-day="${key}" title="${key}: ${count} events" aria-label="${key}, ${count} events" aria-pressed="${isSelected}"`:'disabled aria-hidden="true"';
    cells.push(`<button type="button" class="heat-cell h${level} ${inYear?"":"outside-year"} ${isSelected?"selected":""}" ${attrs}></button>`);
    if(inYear) dayCells.push({key,count,level,week:Math.floor((d-start)/86400000/7),weekday:d.getDay()});
  }
  $("heatmap").innerHTML=cells.join("");
  $("heatmap").querySelectorAll(".heat-cell[data-day]").forEach(cell=>{
    cell.addEventListener("click",()=>{
      selectedDayFilter=cell.dataset.day;
      selectedHour=null;
      $("hourSelection").textContent="";
      $("searchInput").value="";
      $("actionFilter").selectedIndex=0;
      $("sourceFilter").value="all";
      $("actorFilter").value="";
      $("heatmap").querySelectorAll(".heat-cell[data-day]").forEach(tile=>{
        const selected=tile===cell;
        tile.classList.toggle("selected",selected);
        tile.setAttribute("aria-pressed",String(selected));
      });
      loadEvents(true).then(()=>$("timeline").scrollIntoView({behavior:"smooth"})).catch(e=>toast(e.message));
    });
  });
  $("heatmap3d").innerHTML=renderIsometricHeatmap(dayCells,max);
  applyHeatmapView();
}
function renderIsometricHeatmap(days,maxCount){
  // GitHub-style contribution terrain: each date is a diamond tile with an extruded activity column.
  const palette=["#edf2f4","#d6e8f7","#a9cff0","#6ba8e8","#1769c2"];
  const dark=["#d9e3e9","#b8d4eb","#82b5e3","#477fc2","#104d96"];
  const ordered=[...days].sort((a,b)=>(a.week+a.weekday)-(b.week+b.weekday)||a.week-b.week);
  const parts=[];
  for(const item of ordered){
    const {key,count,level,week,weekday}=item;
    const cx=105+(week-weekday)*15+90, baseY=92+(week+weekday)*7;
    const height=count?Math.max(5,Math.round(62*count/maxCount)):0;
    const topY=baseY-height;
    const top=`${cx},${topY-8} ${cx+15},${topY} ${cx},${topY+8} ${cx-15},${topY}`;
    const baseRight=`${cx+15},${baseY}`, baseBottom=`${cx},${baseY+8}`, baseLeft=`${cx-15},${baseY}`;
    const topRight=`${cx+15},${topY}`, topBottom=`${cx},${topY+8}`, topLeft=`${cx-15},${topY}`;
    const title=`${key}: ${count} ${count===1?"event":"events"}`;
    parts.push(`<g class="iso-day" aria-label="${title}"><title>${title}</title><polygon class="iso-side" points="${topRight} ${baseRight} ${baseBottom} ${topBottom}" fill="${dark[level]}"/><polygon class="iso-side" points="${topBottom} ${baseBottom} ${baseLeft} ${topLeft}" fill="${dark[level]}"/><polygon class="iso-top" points="${top}" fill="${palette[level]}"/></g>`);
  }
  return `<svg class="isometric-terrain" viewBox="0 0 1100 570" role="group" aria-label="Three-dimensional activity heatmap for ${heatmapYear}">${parts.join("")}</svg>`;
}

function applyHeatmapView(){
  const both=heatmapView==="both";
  const stage=$("heatmapStage");
  stage.hidden=heatmapView==="2d";
  stage.style.display=stage.hidden?"none":"block";
  const flatShell=$("heatmap").closest(".heatmap-shell");
  const raisedShell=$("heatmap3dShell");
  flatShell.hidden=heatmapView==="3d";
  raisedShell.hidden=heatmapView==="2d";
  flatShell.style.display=flatShell.hidden?"none":"flex";
  raisedShell.style.display=raisedShell.hidden?"none":"flex";
  flatShell.classList.toggle("half-map",both);
  raisedShell.classList.toggle("half-map",both);
  const views=$("heatmap").closest(".heatmap-views");
  views.classList.toggle("view-both",both);
  views.classList.toggle("view-3d",heatmapView==="3d");
}

function renderCalendar(rows){
  const map=new Map(rows.map(x=>[x.day,x.count]));
  const years=[...new Set(rows.map(x=>Number(x.day.slice(0,4))).filter(Number.isFinite))];
  const minYear=years.length?Math.min(...years):new Date().getFullYear(), maxYear=Math.max(new Date().getFullYear(),years.length?Math.max(...years):new Date().getFullYear());
  const monthSelect=$("calendarMonth"), yearSelect=$("calendarYear");
  if(!monthSelect.options.length)monthSelect.innerHTML=Array.from({length:12},(_,i)=>`<option value="${i}">${new Date(2000,i,1).toLocaleDateString([], {month:"long"})}</option>`).join("");
  yearSelect.innerHTML=Array.from({length:maxYear-minYear+1},(_,i)=>minYear+i).map(y=>`<option value="${y}">${y}</option>`).join("");
  monthSelect.value=String(monthCursor.getMonth()); yearSelect.value=String(monthCursor.getFullYear());
  const y=monthCursor.getFullYear(),m=monthCursor.getMonth();
  const first=new Date(y,m,1), days=new Date(y,m+1,0).getDate();
  const names=["SUN","MON","TUE","WED","THU","FRI","SAT"];
  let html=names.map(n=>`<div class="cal-day head">${n}</div>`).join("");
  for(let i=0;i<first.getDay();i++)html+='<div class="cal-day blank"></div>';
  for(let day=1;day<=days;day++){
    const key=`${y}-${String(m+1).padStart(2,"0")}-${String(day).padStart(2,"0")}`;
    const count=map.get(key)||0, today=new Date().toDateString()===new Date(y,m,day).toDateString();
    html+=`<div class="cal-day ${today?"today":""}" data-day="${key}">${day}${count?`<span class="count">${count} events</span>`:""}</div>`;
  }
  $("calendarGrid").innerHTML=html;
  document.querySelectorAll(".cal-day[data-day]").forEach(el=>el.addEventListener("click",()=>{
    selectedHour=null;selectedDayFilter=el.dataset.day;
    $("searchInput").value="";$("actionFilter").value="All actions";loadEvents(true);$("timeline").scrollIntoView({behavior:"smooth"});
  }));
}

function esc(s){return String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
async function loadEvents(reset=true){
  if(reset){pageOffset=0;allEvents=[]}
  const q=new URLSearchParams({limit:String(pageSize),offset:String(pageOffset)});
  if($("searchInput").value)q.set("q",$("searchInput").value);
  if($("actionFilter").value)q.set("action",$("actionFilter").value);
  if(selectedDayFilter){const start=new Date(selectedDayFilter+"T00:00:00Z"),end=new Date(start);end.setUTCDate(end.getUTCDate()+1);q.set("start",start.toISOString());q.set("end",end.toISOString())}
  if($("sourceFilter").value)q.set("source",$("sourceFilter").value);
  if($("actorFilter").value)q.set("actor",$("actorFilter").value);
  if(selectedHour!==null)q.set("hour",String(selectedHour));
  const data=await api("/api/events?"+q.toString());
  allEvents=reset?data.events:allEvents.concat(data.events);
  $("resultCount").textContent=`Showing ${fmtNum(allEvents.length)} of ${fmtNum(data.total)} matching events`;
  $("loadMore").style.display=allEvents.length<data.total?"inline-block":"none";
  $("eventRows").innerHTML=allEvents.length?allEvents.map(e=>`<tr>
    <td>${esc(e.action)}</td>
    <td>${e.target_id?`<button class="file-history-link" data-file-id="${esc(e.target_id)}" data-file-name="${esc(e.target)}">${esc(e.target)}</button>`:esc(e.target)}</td>
    <td>${esc(e.actor)}</td><td>${esc(niceDate(e.event_time))}</td></tr>`).join(""):'<tr><td colspan="4" class="empty">No matching events.</td></tr>';
  pageOffset+=data.events.length;
  document.querySelectorAll(".file-history-link").forEach(el=>el.addEventListener("click",()=>showFileHistory(el.dataset.fileId,el.dataset.fileName)));
}
async function loadAnalytics(){
  const data=await api("/api/analytics");
  const actors=new Map();
  (data.actors||[]).forEach(r=>{const name=(r.actor||"").trim();const clean=!name||/unknown actor|unknown|^$|^null$/i.test(name)?"Unknown":name;actors.set(clean,(actors.get(clean)||0)+Number(r.count||0));});
  const actorRows=[...actors.entries()].map(([actor,count])=>({actor,count})).sort((a,b)=>b.count-a.count).slice(0,10);
  const actorSelect=$("actorFilter"), selectedActor=actorSelect.value;
  actorSelect.innerHTML='<option value="">All actors</option>'+actorRows.map(r=>`<option value="${esc(r.actor)}">${esc(r.actor)}</option>`).join("");
  if([...actorSelect.options].some(o=>o.value===selectedActor))actorSelect.value=selectedActor;
  const render=(rows,labelKey)=>rows.length?rows.map(r=>`<div class="analytics-row"><span>${esc(r[labelKey])}</span><b>${fmtNum(r.count)}</b></div>`).join(""):'<span class="muted">No data yet</span>';
  $("actorAnalytics").innerHTML=actorRows.length?actorRows.map(r=>`<button type="button" class="analytics-row actor-choice" data-actor="${esc(r.actor)}"><span>${esc(r.actor)}</span><b>${fmtNum(r.count)}</b></button>`).join(""):'<span class="muted">No data yet</span>';
  $("actorAnalytics").querySelectorAll("[data-actor]").forEach(b=>b.addEventListener("click",()=>{actorSelect.value=b.dataset.actor;loadEvents(true).catch(e=>toast(e.message));$("timeline").scrollIntoView({behavior:"smooth"})}));
  $("mimeAnalytics").innerHTML=render(data.mime_types||[],"mime_type");
  renderHourClock(data.hours||[]);
}
function renderHourClock(rows){
  const counts=Array.from({length:24},(_,hour)=>Number(rows.find(x=>Number(x.hour)===hour)?.count||0));
  const max=Math.max(1,...counts), clock=$("hourClockChart");
  clock.innerHTML='<div class="clock-face" role="group" aria-label="Hourly activity log"></div>';
  counts.forEach((count,hour)=>{
    const btn=document.createElement("button");
    btn.type="button";btn.className=`clock-hour ${hour>=6&&hour<18?"day":"night"}${selectedHour===hour?" selected":""}`;
    btn.style.setProperty("--activity",String(.35+.65*count/max));
    btn.innerHTML=`<span>${String(hour).padStart(2,"0")}:00</span><small>${fmtNum(count)}</small>`;
    btn.title=`${String(hour).padStart(2,"0")}:00 UTC · ${fmtNum(count)} events`;
    btn.setAttribute("aria-label",btn.title);
    btn.addEventListener("click",()=>{
      selectedHour=selectedHour===hour?null:hour;
      clock.querySelectorAll(".clock-hour").forEach((el,i)=>el.classList.toggle("selected",i===selectedHour));
      $("hourSelection").textContent=selectedHour===null?"":`${String(hour).padStart(2,"0")}:00 UTC · ${fmtNum(count)} events`;
      selectedDayFilter="";$("searchInput").value="";$("actorFilter").value="";
      $("timeline").scrollIntoView({behavior:"smooth"});loadEvents(true).catch(err=>toast(err.message));
    });
    clock.querySelector(".clock-face").appendChild(btn);
  });
}
async function showFileHistory(fileId,name){
  $("historyTitle").textContent=name||"File history";
  $("historyBody").innerHTML='<p class="muted">Loading file history…</p>';
  $("historyModal").hidden=false;
  try{
    const data=await api(`/api/files/${encodeURIComponent(fileId)}/history`);
    $("historyBody").innerHTML=data.events.length?data.events.map(e=>`<article class="history-event"><b>${esc(e.action)}</b><time>${esc(niceDate(e.event_time))}</time><p class="event-sub">Actor: ${esc(e.actor)}</p></article>`).join(""):'<p class="muted">No other events are recorded for this file ID.</p>';
  }catch(e){$("historyBody").innerHTML=`<p class="muted">${esc(e.message)}</p>`}
}
async function loadAccount(){
  const profile=await api("/api/account");
  accountProfileLoaded=true;
  $("accountName").textContent=profile.name||"Google account";
  $("accountEmail").textContent=profile.email||"Connected Google account";
  const avatar=$("accountAvatar");
  avatar.textContent=profile.photo?"":(profile.name||profile.email||"G").trim().charAt(0).toUpperCase();
  avatar.style.backgroundImage=profile.photo?`url("${profile.photo.replace(/"/g,"\\\"")}")`:"none";
  avatar.classList.toggle("has-photo",!!profile.photo);
}
function resetAccount(){
  accountProfileLoaded=false;
  $("accountName").textContent="Google Drive";
  $("accountEmail").textContent="Connect an account to see its profile";
  $("accountAvatar").textContent="G";$("accountAvatar").style.backgroundImage="none";$("accountAvatar").classList.remove("has-photo");
}
async function refreshAll(){
  await refreshStatus();
  await loadSummary();
  await loadEvents(true);
  await loadAnalytics();
}
$("connectBtn").addEventListener("click",async()=>{
  try{
    const connected=$("connectBtn").textContent.startsWith("Change");
    if(connected&&!confirm("Switch Google accounts? The current account will be disconnected. Locally imported activity will remain and new account activity will be added to the same local database."))return;
    if(connected) resetAccount();
    const r=await api("/api/connect",{method:"POST",body:JSON.stringify({switch_account:connected})});toast(r.message);setTimeout(refreshStatus,1200);setTimeout(refreshStatus,5000);
  }catch(e){toast(e.message)}
});
$("startBtn").addEventListener("click",async()=>{
  try{const r=await api("/api/start",{method:"POST"});toast(r.message);refreshStatus()}catch(e){toast(e.message)}
});
$("disconnectBtn").addEventListener("click",async()=>{
  if(!confirm("Disconnect Google Drive? Imported activity remains on this device."))return;
  try{await api("/api/disconnect",{method:"POST"});toast("Disconnected. Local activity was kept.");refreshAll()}catch(e){toast(e.message)}
});
$("closeHistory").addEventListener("click",()=>{$("historyModal").hidden=true});
$("historyModal").addEventListener("click",e=>{if(e.target.id==="historyModal")$("historyModal").hidden=true});
$("filterBtn").addEventListener("click",()=>{selectedHour=null;selectedDayFilter="";$("hourSelection").textContent="";loadEvents(true).catch(e=>toast(e.message))});
$("loadMore").addEventListener("click",()=>loadEvents(false).catch(e=>toast(e.message)));
$("prevYear").addEventListener("click",()=>{heatmapYear--;renderHeatmap(dailyRows)});
$("nextYear").addEventListener("click",()=>{heatmapYear++;renderHeatmap(dailyRows)});
$("heatmapYear").addEventListener("change",e=>{heatmapYear=Number(e.target.value);renderHeatmap(dailyRows)});
$("prevMonth").addEventListener("click",()=>{monthCursor.setMonth(monthCursor.getMonth()-1);renderCalendar(dailyRows)});
$("nextMonth").addEventListener("click",()=>{monthCursor.setMonth(monthCursor.getMonth()+1);renderCalendar(dailyRows)});
$("calendarMonth").addEventListener("change",e=>{monthCursor.setMonth(Number(e.target.value));renderCalendar(dailyRows)});
$("calendarYear").addEventListener("change",e=>{monthCursor.setFullYear(Number(e.target.value));renderCalendar(dailyRows)});
$("prevMetric").addEventListener("click",()=>showMetric(metricIndex-1));
$("nextMetric").addEventListener("click",()=>showMetric(metricIndex+1));
$("metricDots").querySelectorAll("button").forEach((b,i)=>b.addEventListener("click",()=>showMetric(i)));
document.querySelectorAll("[data-heat-view]").forEach(b=>b.addEventListener("click",()=>{heatmapView=b.dataset.heatView;document.querySelectorAll("[data-heat-view]").forEach(x=>x.classList.toggle("active",x===b));applyHeatmapView()}));
$("searchInput").addEventListener("keydown",e=>{if(e.key==="Enter")loadEvents(true)});
setInterval(async()=>{await refreshStatus();await loadSummary();await loadEvents(true);await loadAnalytics()},15000);
refreshAll().catch(e=>toast(e.message));


