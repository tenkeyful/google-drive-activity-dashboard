const $ = (id) => document.getElementById(id);
let pageOffset = 0, pageSize = 100, allEvents = [], dailyChart, actionChart;
let monthCursor = new Date(); monthCursor.setDate(1);
let heatmapYear = new Date().getFullYear(), dailyRows = [], selectedHeatDay = "";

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
function setConnection(on){
  $("sideDot").classList.toggle("on",on);
  $("sideConnection").textContent=on?"Google connected":"Not connected";
  $("connectBtn").textContent=on?"Google connected":"Connect Google Drive";
  $("connectBtn").disabled=on;
}
async function refreshStatus(){
  try{
    const s=await api("/api/status"); setConnection(s.connected);
    $("statusTitle").textContent=s.phase==="live"?"Live tracking active":s.phase==="historical"?"Importing historical activity":s.connected?"Google Drive connected": "Not connected";
    $("statusMessage").textContent=s.last_error || s.message || "";
    $("statusPulse").classList.toggle("on",s.running);
    $("startBtn").disabled=!s.connected || s.running;
    $("startBtn").textContent=s.running ? (s.phase==="historical"?`Importing · ${s.history_pages||0} pages`:"Tracking active") : s.historical_done?"Resume tracking":"Import history & start tracking";
    if(s.last_error) $("statusbar").classList.add("error"); else $("statusbar").classList.remove("error");
  }catch(e){console.error(e)}
}
async function loadSummary(){
  const data=await api("/api/summary");
  $("totalMetric").textContent=fmtNum(data.total);
  $("filesMetric").textContent=fmtNum(data.unique_files);
  const hist=(data.sources.find(x=>x.source==="activity_api")||{}).count||0;
  const changes=(data.sources.find(x=>x.source==="changes_api")||{}).count||0;
  $("historyMetric").textContent=fmtNum(hist); $("changesMetric").textContent=fmtNum(changes);
  $("latestStamp").textContent=data.latest?`LATEST EVENT · ${niceDate(data.latest).toUpperCase()}`:"NO DATA YET";
  dailyRows=data.daily||[]; renderDaily(dailyRows); renderActions(data.actions||[]); renderHeatmap(dailyRows); renderCalendar(dailyRows);
  const select=$("actionFilter"), selected=select.value;
  select.innerHTML='<option>All actions</option>'+data.actions.map(x=>`<option>${esc(x.action)}</option>`).join("");
  if([...select.options].some(o=>o.value===selected))select.value=selected;
}
function renderDaily(rows){
  const last=rows.slice(-45);
  const labels=last.map(x=>x.day.slice(5));
  if(dailyChart)dailyChart.destroy();
  dailyChart=new Chart($("dailyChart"),{type:"line",data:{labels,datasets:[{data:last.map(x=>x.count),borderColor:"#426ee8",backgroundColor:"rgba(66,110,232,.10)",fill:true,tension:.32,pointRadius:2,pointHoverRadius:4,borderWidth:2}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false},tooltip:{displayColors:false}},scales:{x:{grid:{display:false},ticks:{color:"#929ba5",maxTicksLimit:8,font:{size:9}}},y:{beginAtZero:true,grid:{color:"#eef0f3"},ticks:{color:"#929ba5",precision:0,font:{size:9}}}}}});
}
function renderActions(rows){
  const sorted=rows.slice(0,7), colors=["#426ee8","#7d9bf0","#a6b9f5","#9aa8b6","#c2cbd4","#5b8f82","#d7a45c"];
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
  const select=$("heatmapYear"), previous=select.value;
  select.innerHTML=Array.from({length:maxYear-minYear+1},(_,i)=>minYear+i).map(y=>`<option value="${y}">${y}</option>`).join("");
  if([...select.options].some(o=>Number(o.value)===heatmapYear))select.value=String(heatmapYear);
  $("prevYear").disabled=heatmapYear<=minYear;
  $("nextYear").disabled=heatmapYear>=maxYear;
  const start=new Date(heatmapYear,0,1), end=new Date(heatmapYear,11,31);
  start.setDate(start.getDate()-start.getDay());
  const max=Math.max(1,...[...map.entries()].filter(([day])=>day.startsWith(String(heatmapYear))).map(([,count])=>count));
  const cells=[];
  for(let d=new Date(start);d<=end || d.getDay()!==0;d.setDate(d.getDate()+1)){
    const key=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
    const inYear=d.getFullYear()===heatmapYear, count=inYear?(map.get(key)||0):0;
    const level=count===0?0:count/max<.2?1:count/max<.45?2:count/max<.7?3:4;
    const attrs=inYear?`data-day="${key}" title="${key}: ${count} events" aria-label="${key}, ${count} events"`:'disabled aria-hidden="true"';
    cells.push(`<button type="button" class="heat-cell h${level} ${inYear?"":"outside-year"} ${selectedHeatDay===key?"selected":""}" ${attrs}></button>`);
  }
  $("heatmap").innerHTML=cells.join("");
  $("heatmap").querySelectorAll(".heat-cell[data-day]").forEach(el=>el.addEventListener("click",()=>showHeatmapDay(el.dataset.day)));
}
async function showHeatmapDay(day){
  selectedHeatDay=day; renderHeatmap(dailyRows);
  const panel=$("heatmapDetails");
  panel.innerHTML=`<div class="details-heading"><b>${new Date(day+"T12:00:00").toLocaleDateString([], {weekday:"long",month:"long",day:"numeric",year:"numeric"})}</b><span>Loading activity…</span></div>`;
  const start=new Date(day+"T00:00:00"), end=new Date(day+"T00:00:00"); end.setDate(end.getDate()+1);
  const q=new URLSearchParams({limit:"5000",offset:"0",start:start.toISOString(),end:end.toISOString()});
  try{
    const data=await api("/api/events?"+q.toString());
    const count=data.total||0;
    panel.innerHTML=`<div class="details-heading"><b>${new Date(day+"T12:00:00").toLocaleDateString([], {weekday:"long",month:"long",day:"numeric",year:"numeric"})}</b><span>${fmtNum(count)} event${count===1?"":"s"}</span></div>`+
      (count?`<div class="day-events">${data.events.map(e=>`<article class="day-event"><div class="day-event-top"><b>${esc(e.action)}</b><time>${esc(niceDate(e.event_time))}</time></div><div class="day-event-file">${esc(e.target||"Untitled item")}</div><div class="day-event-meta">Actor: ${esc(e.actor||"Unknown")} · ${e.source==="activity_api"?"Historical activity":"Change feed"}</div>${e.details?`<div class="day-event-meta">${esc(e.details)}</div>`:""}</article>`).join("")}</div>`:`<div class="details-placeholder">No recorded events for this day.</div>`);
  }catch(e){panel.innerHTML=`<div class="details-placeholder">Could not load this day's events: ${esc(e.message)}</div>`}
}
function renderCalendar(rows){
  const map=new Map(rows.map(x=>[x.day,x.count]));
  const y=monthCursor.getFullYear(),m=monthCursor.getMonth();
  $("monthLabel").textContent=monthCursor.toLocaleDateString([], {month:"long",year:"numeric"});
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
    $("startDate").value=el.dataset.day;$("endDate").value=el.dataset.day;$("searchInput").value="";$("actionFilter").value="All actions";loadEvents(true);$("timeline").scrollIntoView({behavior:"smooth"});
  }));
}
function esc(s){return String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
async function loadEvents(reset=true){
  if(reset){pageOffset=0;allEvents=[]}
  const q=new URLSearchParams({limit:String(pageSize),offset:String(pageOffset)});
  if($("searchInput").value)q.set("q",$("searchInput").value);
  if($("actionFilter").value)q.set("action",$("actionFilter").value);
  if($("startDate").value)q.set("start",new Date($("startDate").value+"T00:00:00").toISOString());
  if($("endDate").value){const d=new Date($("endDate").value+"T00:00:00");d.setDate(d.getDate()+1);q.set("end",d.toISOString())}
  const data=await api("/api/events?"+q.toString());
  allEvents=reset?data.events:allEvents.concat(data.events);
  $("resultCount").textContent=`Showing ${fmtNum(allEvents.length)} of ${fmtNum(data.total)} matching events`;
  $("loadMore").style.display=allEvents.length<data.total?"inline-block":"none";
  $("eventRows").innerHTML=allEvents.length?allEvents.map(e=>`<tr>
    <td>${esc(e.action)}<span class="event-sub">${e.source==="activity_api"?"Historical activity":"Change feed"}</span></td>
    <td>${esc(e.target)}${e.target_id?`<span class="event-sub">${esc(e.target_id)}</span>`:""}</td>
    <td>${esc(e.actor)}</td><td>${esc(niceDate(e.event_time))}</td>
    <td><span class="source-pill">${e.source==="activity_api"?"ACTIVITY API":"CHANGES API"}</span></td></tr>`).join(""):'<tr><td colspan="5" class="empty">No matching events.</td></tr>';
  pageOffset+=data.events.length;
}
async function refreshAll(){
  await refreshStatus();
  await loadSummary();
  await loadEvents(true);
}
$("connectBtn").addEventListener("click",async()=>{
  try{const r=await api("/api/connect",{method:"POST"});toast(r.message);setTimeout(refreshStatus,1200);setTimeout(refreshStatus,5000)}catch(e){toast(e.message)}
});
$("startBtn").addEventListener("click",async()=>{
  try{const r=await api("/api/start",{method:"POST"});toast(r.message);refreshStatus()}catch(e){toast(e.message)}
});
$("exportBtn").addEventListener("click",()=>{window.location="/api/export.csv"});
$("filterBtn").addEventListener("click",()=>loadEvents(true).catch(e=>toast(e.message)));
$("loadMore").addEventListener("click",()=>loadEvents(false).catch(e=>toast(e.message)));
$("prevYear").addEventListener("click",()=>{heatmapYear--;renderHeatmap(dailyRows)});
$("nextYear").addEventListener("click",()=>{heatmapYear++;renderHeatmap(dailyRows)});
$("heatmapYear").addEventListener("change",e=>{heatmapYear=Number(e.target.value);selectedHeatDay="";renderHeatmap(dailyRows);$("heatmapDetails").innerHTML='<div class="details-placeholder">Choose a day in the heatmap to see its activity.</div>'});
$("prevMonth").addEventListener("click",()=>{monthCursor.setMonth(monthCursor.getMonth()-1);loadSummary()});
$("nextMonth").addEventListener("click",()=>{monthCursor.setMonth(monthCursor.getMonth()+1);loadSummary()});
$("searchInput").addEventListener("keydown",e=>{if(e.key==="Enter")loadEvents(true)});
setInterval(async()=>{await refreshStatus();await loadSummary();await loadEvents(true)},15000);
refreshAll().catch(e=>toast(e.message));
