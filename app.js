(() => {
"use strict";
const by = id => document.getElementById(id);
const out = (id, value) => { const node=by(id); if(node.textContent!==value)node.textContent=value; };
const local = location.protocol === "http:" && location.hostname === "127.0.0.1";
const num = v => Number.isFinite(v);
const label = {normal:"正常",warning:"注意",critical:"要確認",unknown:"未取得"};
const metric = {cpu_percent:["CPU使用率", "#18825a"], memory_percent:["メモリ","#4475ad"],disk_percent:["ディスク","#b5782e"]};
let period = 60, payload = null, request = 0, timer = 0, controller = null, resizeFrame = 0;
const bytes = n => {
  if (!num(n)) return "—";
  const units = ["B","KiB","MiB","GiB","TiB"];
  let i=0;
  while(n>=1024 && i<units.length-1){n/=1024;i++;}
  return n.toFixed(i===0?0:1)+" "+units[i];
};
const duration = seconds => !num(seconds) ? "—" : Math.floor(seconds/86400)+"日 "+Math.floor(seconds%86400/3600)+"時間";
const when = time => new Date(time).toLocaleTimeString("ja-JP",{hour:"2-digit",minute:"2-digit",second:"2-digit"});
const clear = el => el.replaceChildren();
const textEl = (tag, text, cls) => {
  const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e;
};
const tier = (n, t) => !num(n) ? "unknown" : n>=t.critical ? "critical" : n>=t.warning ? "warning" : "normal";
const state = (id, value, base) => {by(id).className=base+" "+value;};
function row(tbody, cells) {
  const tr=document.createElement("tr");
  for(const c of cells){const td=document.createElement("td");td.append(c);tr.append(td);}
  tbody.append(tr);
}
function notice(mode, stale, publicDemo) {
  out("mode", publicDemo ? "公開デモ" : mode==="fixture" ? "模擬データ" : "ローカル監視");
  const node=by("mode-notice"), box=node.lastElementChild;
  node.classList.toggle("is-stale",stale);
  box.firstElementChild.textContent=stale?"データが更新されていません。":
    publicDemo?"これは公開デモです。":mode==="fixture"?"これはローカル模擬モードです。":"ローカル専用の監視です。";
  box.lastElementChild.textContent=stale?"最後に取得できた値が残っている場合があります。接続を確認してください。":
    publicDemo||mode==="fixture"?"架空のシステムのサンプルです。実在のサーバー情報は含みません。":
    "この端末の指標を表示しています。データは外部へ送信されません。";
}
function render(data) {
  payload=data;
  const s=data.snapshot,t=data.thresholds;
  notice(data.mode,data.stale,!local);
  out("sample-range", s ? (data.stale?"更新停止":"取得 "+when(s.timestamp)) : "データ未取得");
  out("updated",s ? (data.stale?"最終取得 ":"更新 ")+when(s.timestamp) : "取得待ち");
  const level=data.stale||!s?"unknown":s.status;
  out("overview-status",label[level]||"未取得"); state("overview-dot",level,"large-dot");state("status-dot",level,"status-dot");
  out("uptime",duration(s?.uptime_seconds));out("agent-rss",bytes(s?.agent_rss_bytes));
  const checks=s?.checks||[],procs=s?.processes||[];
  out("health-count",checks.length ? checks.filter(x=>x.status==="online").length+" / "+checks.length : "未設定");
  out("service-total",checks.length+" 件");
  for(const k of ["cpu","memory","disk"]){
    const value=s?.[k+"_percent"],l=tier(value,t);
    out(k,num(value)?value.toFixed(1)+"%":"—");out(k+"-badge",label[l]);state(k+"-badge",l,"badge");
    const p=by(k+"-bar");if(num(value))p.value=value;else p.removeAttribute("value");state(k+"-bar",l,"");
  }
  for(const k of ["memory","disk"]){
    out(k+"-detail",bytes(s?.[k+"_used_bytes"])+" / "+bytes(s?.[k+"_total_bytes"]));
  }
  for(const k of ["rx","tx"]){const n=s?.[k+"_bytes_per_sec"];out(k,num(n)?bytes(n)+"/秒":"—");}
  const cb=by("checks"),pb=by("processes");clear(cb);clear(pb);
  for(const c of checks)row(cb,[c.name,textEl("span",c.status==="online"?"正常":"異常","state "+c.status),num(c.latency_ms)?c.latency_ms.toFixed(1)+" ms":"—"]);
  if(!checks.length)row(cb,["設定された監視先なし","—","—"]);
  for(const p of procs)row(pb,[p.name,bytes(p.rss_bytes)]);
  if(!procs.length)row(pb,["対象プロセス未設定","—"]);
  out("threshold-label","注意 "+t.warning+"% / 要確認 "+t.critical+"%");
  const ul=by("alert-list");clear(ul);
  if(data.stale||!s)ul.append(textEl("li","監視データ未取得","muted"));
  for(const a of s?.alerts||[]){
    const li=document.createElement("li");
    li.append(textEl("span",label[a.level]||"要確認","badge "+a.level),
      textEl("span",({"cpu":"CPU","memory":"メモリ","disk":"ディスク"}[a.metric]||a.metric)+(num(a.value)?" "+a.value+"%":"")));
    ul.append(li);
  }
  if(!data.stale&&s&&!s.alerts.length)ul.append(textEl("li","現在、閾値超過やチェック異常はありません。","normal"));
  out("sample-note",data.history.length+" 点 / "+data.interval_seconds+" 秒間隔");
  draw();
}
function draw() {
  const c=by("chart"),ctx=c.getContext("2d"),w=c.clientWidth,h=c.clientHeight;
  if(!w||!h||!ctx)return;
  const ratio=Math.min(devicePixelRatio||1,2),pw=Math.round(w*ratio),ph=Math.round(h*ratio);
  if(c.width!==pw)c.width=pw;if(c.height!==ph)c.height=ph;
  ctx.setTransform(1,0,0,1,0,0);
  ctx.scale(ratio,ratio);ctx.clearRect(0,0,w,h);
  const pad={left:44,right:18,top:17,bottom:32}, cw=w-pad.left-pad.right,ch=h-pad.top-pad.bottom;
  const history=payload?.history||[];
  ctx.font="11px system-ui, sans-serif";ctx.fillStyle="#6a7d74";ctx.strokeStyle="#e3ebe5";ctx.lineWidth=1;
  for(let i=0;i<=4;i++){
    const v=i*25, y=pad.top+ch*(100-v)/100;ctx.beginPath();ctx.moveTo(pad.left,y);ctx.lineTo(w-pad.right,y);ctx.stroke();
    ctx.textAlign="right";ctx.fillText(v+"%",pad.left-7,y+4);
  }
  const end=history.length?Date.parse(history.at(-1).timestamp):Date.now(),start=end-period*60000;
  const x=t=>pad.left+Math.max(0,Math.min(1,(t-start)/(end-start)))*cw;
  const y=v=>pad.top+(1-v/100)*ch;
  const labels=Math.max(2,Math.floor(cw/112));
  for(let j=0;j<=labels;j++){
    const t=start+(end-start)*j/labels;
    ctx.textAlign=j===0?"left":j===labels?"right":"center";
    ctx.fillText(new Date(t).toLocaleTimeString("ja-JP",{hour:"2-digit",minute:"2-digit"}),x(t),h-11);
  }
  const summary=[];
  for(const el of document.querySelectorAll("[data-metric]:checked")){
    const field=el.dataset.metric,[name,color]=metric[field],values=[];
    ctx.strokeStyle=color;ctx.lineWidth=2;ctx.lineJoin="round";ctx.setLineDash(field==="memory_percent"?[5,3]:field==="disk_percent"?[1,4]:[]);ctx.beginPath();
    let open=false,previous=null;
    for(const p of history){
      const v=p[field],t=Date.parse(p.timestamp);
      if(!num(v)||!num(t)||t<start){open=false;continue;}
      if(!open||t-previous>(payload.interval_seconds*1000*3)){ctx.moveTo(x(t),y(v));open=true;}
      else ctx.lineTo(x(t),y(v));
      previous=t;values.push(v);
    }
    ctx.stroke();ctx.setLineDash([]);
    if(values.length===1){ctx.fillStyle=color;ctx.beginPath();ctx.arc(x(previous),y(values[0]),3,0,Math.PI*2);ctx.fill();}
    if(values.length)summary.push(name+"：最大 "+Math.max(...values).toFixed(1)+"%");
  }
  if(!summary.length){
    ctx.textAlign="center";ctx.fillStyle="#6a7d74";ctx.fillText("表示できる指標がありません",w/2,h/2);
  }
  out("chart-legend-summary",summary.join("　/　")||"データなし、または表示項目未選択");
}
async function refresh() {
  clearTimeout(timer);
  const id=++request;by("refresh").disabled=true;
  if(controller)controller.abort();
  controller=new AbortController();
  const activeController=controller;
  const cutoff=setTimeout(()=>activeController.abort(),4000);
  try{
    const data=local?await fetch("/api/snapshot?minutes="+period,{cache:"no-store",credentials:"same-origin",signal:controller.signal}).then(r=>{if(!r.ok)throw Error("http");return r.json();}):PulseDemo.data(period);
    if(id!==request)return;render(data);
  }catch(_){
    if(id!==request||document.hidden)return;
    if(payload)render({...payload,stale:true});
    else {notice("live",true,false);out("updated","接続できません");out("overview-status","未取得");state("overview-dot","unknown","large-dot");state("status-dot","unknown","status-dot");}
  }finally{
    clearTimeout(cutoff);
    if(id===request){by("refresh").disabled=false;controller=null;if(!document.hidden)timer=setTimeout(refresh,local?Math.max(3000,(payload?.interval_seconds||5)*1000):60000);}
  }
}
for(const b of document.querySelectorAll("[data-period]")){
  b.addEventListener("click",()=>{period=Number(b.dataset.period);document.querySelectorAll("[data-period]").forEach(e=>e.setAttribute("aria-pressed",String(e===b)));refresh();});
  b.setAttribute("aria-pressed",String(Number(b.dataset.period)===period));
}
for(const i of document.querySelectorAll("[data-metric]"))i.addEventListener("change",draw);
by("refresh").addEventListener("click",refresh);
function scheduleDraw(){if(resizeFrame)return;resizeFrame=requestAnimationFrame(()=>{resizeFrame=0;draw();});}
if("ResizeObserver" in window)new ResizeObserver(scheduleDraw).observe(by("chart"));else window.addEventListener("resize",scheduleDraw);
document.addEventListener("visibilitychange",()=>{if(document.hidden){clearTimeout(timer);if(controller)controller.abort();}else refresh();});
refresh();
})();
