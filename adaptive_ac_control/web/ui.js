"use strict";
const $=id=>document.getElementById(id);
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const num=(v,n=1)=>Number.isFinite(v)?v.toLocaleString("de-DE",{minimumFractionDigits:n,maximumFractionDigits:n}):"–";
const time=(t,day=false)=>new Date(t*1000).toLocaleString("de-DE",{...(day?{day:"2-digit",month:"2-digit"}:{}),hour:"2-digit",minute:"2-digit"});
const inputDate=t=>{const d=new Date(t*1000);return new Date(+d-d.getTimezoneOffset()*60000).toISOString().slice(0,16)};
const clip=(v,l,h)=>Math.max(l,Math.min(v,h));
const archive=window.AAC_ARCHIVE;
let state,zi=0,di=0,report,runId=0,active,chartFns=[],draft;
const zone=()=>state.config.zones[zi],device=()=>zone().devices[di];
function say(s,err=false){$("status").textContent=s;$("status").className=err?"error":""}
async function request(path,data){
 const r=await fetch("./api/"+path,data?{method:"POST",headers:{"Content-Type":"application/json","X-AC-UI":"1"},body:JSON.stringify(data)}:{});
 const result=await r.json();
 if(!r.ok)throw Error(result.error||"Anfrage fehlgeschlagen.");
 return result;
}
const sliders=[
 ["band","Komfortband",.1,.8,.05," K",2],
 ["wait","Mindestabstand",0,30,1," min",0],
 ["horizon","Vorausschau",5,90,5," min",0],
 ["gain","Reaktion auf Rückstand",0,2,.1,"×",1],
 ["limit","Geräteobergrenze",18,32,1," °C",0]
];
function controls(){
 $("controls").innerHTML=sliders.map(([k,label,low,high,step,unit,n])=>{
  const v=zone()[k]??1;
  return '<label><span class="row">'+label+'<output id="o'+k+'">'+num(v,n)+unit+'</output></span><input type="range" id="r'+k+'" min="'+Math.min(v,low)+'" max="'+Math.max(v,high)+'" step="'+step+'" value="'+v+'"></label>'
 }).join("");
 for(const [k,,,,,unit,n] of sliders)$("r"+k).oninput=e=>{$("o"+k).textContent=num(+e.target.value,n)+unit;render()};
}
function selectZone(i,j,refresh=false){
 zi=i;di=j;
 $("zones").innerHTML=state.config.zones.map((z,k)=>'<button aria-pressed="'+(k===zi)+'" class="'+(k===zi?'on':'')+'">'+esc(z.name)+'</button>').join("");
 [...$("zones").children].forEach((el,k)=>el.onclick=()=>selectZone(k,0));
 $("devices").innerHTML=zone().devices.map((d,k)=>'<option value="'+k+'">'+esc(d.name)+'</option>').join("");
 $("devices").value=di;controls();return load(refresh);
}
function range(end){$("start").value=inputDate(end-86400);$("end").value=inputDate(end)}
async function load(refresh){
 const token=++runId;
 const start=Date.parse($("start").value)/1000,end=Date.parse($("end").value)/1000;
 if(!archive&&(!Number.isFinite(start+end)||start>=end)){say("Bitte einen gültigen Zeitraum eingeben.",true);return}
 $("load").disabled=true;$("results").hidden=true;
 say(refresh?"Messdaten werden eingelesen …":"Verlauf wird ausgewertet …");
 try{
  let res;
  if(archive){
   res=archive.periods[+$("period").value].views[zi+"."+di];
   $("start").value=inputDate(res.start);$("end").value=inputDate(res.end);
  }else{
   const demo=!state.live||!state.config.zones.some(z=>z.devices.some(d=>d.climate));
   res=await request("report",{zone:zi,device:di,start,end,refresh,demo});
  }
  if(token!==runId)return;
  report=res;
  $("profile").options[1].disabled=!res.saved;
  if(!res.saved&&$("profile").value==="saved")$("profile").value="fit";
  $("source").textContent=archive?"PRIVATE AUSWERTUNG · OFFLINE":res.demo?"DEMO · SYNTHETISCHE DATEN":"HOME ASSISTANT · NUR LESEN";
  const covered=res.points.filter(p=>p.room!==null);
  const incomplete=covered.length&&(covered[0].t-res.start>zone().stale*60||res.end-covered.at(-1).t>zone().stale*60);
  const meta=res.demo?"Erfundene Beispielwerte. ":res.shared?"Gemeinsamer Raumfühler. Kein eigener Fühlerabstand für dieses Gerät. ":"";
  const extra=state.sync?.error||(!archive&&!res.demo&&state.sync?.last?" · Automatischer Abruf "+time(state.sync.last,true):"");
  say((incomplete?"Rand des Zeitraums ohne frische Messwerte. ":"")+meta+time(res.start,true)+" – "+time(res.end,true)+" · "+res.points.length+" Raumänderungen · "+res.fit.excluded+" ausgeschlossen"+extra,!!state.sync?.error);
  if(!res.points.length){say("Keine Raumänderungen in diesem Zeitraum. Bitte Verlauf laden, Recorder-Aufbewahrung und Sensor-ID prüfen.",true);return}
  $("results").hidden=false;
  render();
 }catch(e){if(token===runId)say(e.message,true)}
 finally{if(token===runId)$("load").disabled=false}
}
function simulation(r,params,stats){
 let prior=null,lastWrite=-Infinity,log=[],history=[],count=0,previous=null;
 const learned=k=>stats?.[k]?.n>=3?stats[k].median:null;
 for(const p of r.points){
  let reason="",slope=null;
  const gap=previous&&((p.t-previous.t)/60>zone().stale||previous.segment!==p.segment&&previous.target===p.target);
  if(!p.ok){
   prior=null;history=[];previous=null;lastWrite=-Infinity;
   log.push({...p,suggest:null,reason:p.mode==="off"?"Gerät aus":"Keine gültige Heizphase"});continue;
  }
  if(prior===null||gap){
   prior=p.setting;history=[];lastWrite=-Infinity;
  }
  if(previous&&p.segment!==previous.segment)history=[];
  const span=Math.max(15,Math.min(120,3*r.cadence/60));
  history=history.filter(x=>p.t-x.t<=span*60);
  const a=history[0];
  if(a&&p.t-a.t>=Math.min(10,span/2)*60){
   slope=clip((p.room-a.room)*3600/(p.t-a.t),-3,3);
  }
  history.push(p);
  const err=p.target-p.room;
  const speed=(p.outdoor===null?null:learned(p.outdoor<=3?"cold":"mild"))??learned("rate");
  const effective=slope===null?0:slope>0&&speed!==null ? .75*slope+.25*speed:slope;
  const future=err-effective*params.horizon/60;
  const typical=learned(err>params.band?"warm":"hold");
  const correction=typical!==null&&p.inside!==null?clip((p.inside-p.room-typical)*.2,-.4,.4):0;
  const hold=learned("bias")??0;
  const want=clip(Math.round(p.target+hold+params.gain*future+correction),7,params.limit);
  let next=prior;
  if(gap||!previous)reason="Neuer Messabschnitt";
  else if((p.t-lastWrite)<params.wait*60)reason="Mindestabstand";
  else if(Math.abs(future)<=params.band&&Math.abs(err)<=params.band)reason="Im Komfortband";
  else if(want===prior)reason="Geräteziel passt";
  else if(want<prior&&future>params.band&&prior<=params.limit)reason="Rückstand · halten";
  else if(want>prior&&future < -params.band)reason="Nachwärme abwarten";
  else{
   next=Math.min(params.limit,prior+Math.sign(want-prior));
   reason=next>prior?"Rückstand · erhöhen":"Vorlauf · senken";
   if(next!==prior){lastWrite=p.t;count++}
  }
  log.push({...p,suggest:next,reason,slope,future});
  previous=p;prior=next;
 }
 return {log,count}
}
function plot(id,lines,band){
 const el=$(id),r=report, w=Math.max(290,Math.round(el.clientWidth)),h=id==="temp"?232:138;
 const left=43, right=w-12,top=14,bot=h-26;
 let vals=lines.flatMap(l=>l.a.map(p=>p[1])).filter(Number.isFinite);
 if(!vals.length){el.onpointermove=null;el.innerHTML='<p class="hint">Keine gültigen Werte vorhanden.</p>';return}
 let lo=Math.floor((Math.min(...vals)-.25)*2)/2,hi=Math.ceil((Math.max(...vals)+.25)*2)/2;
 const x=t=>left+(t-r.start)*(right-left)/(r.end-r.start),y=v=>top+(hi-v)*(bot-top)/(hi-lo);
 const s=v=>v.toFixed(1),marks=w<500?3:6;
 let svg='<svg role="img" aria-label="'+(id==="temp"?"Gemessene Temperaturen":"Gerätesollwerte")+'" viewBox="0 0 '+w+' '+h+'">';
 for(let k=0;k<=4;k++){
  const v=lo+(hi-lo)*k/4,u=y(v);
  svg+='<path d="M'+left+' '+u+'H'+right+'" stroke="#e5ecec"/><text x="'+(left-6)+'" y="'+(u+4)+'" text-anchor="end">'+num(v,1)+'°</text>';
 }
 for(let k=0;k<=marks;k++){
  const t=r.start+(r.end-r.start)*k/marks;
  svg+='<text x="'+x(t)+'" y="'+(h-5)+'" text-anchor="'+(k===0?'start':k===marks?'end':'middle')+'">'+
       (r.end-r.start>86400?new Date(t*1000).toLocaleDateString("de-DE",{day:"2-digit",month:"2-digit"}):time(t))+'</text>';
 }
 if(band){
  for(const [i,p] of r.points.entries()){
   if(!p.ok)continue;
   const until=Math.min(r.points[i+1]?.t??r.end,p.t+zone().stale*60);
   svg+='<rect x="'+s(x(p.t))+'" y="'+s(y(p.target+band))+'" width="'+s(x(until)-x(p.t))+'" height="'+s(y(p.target-band)-y(p.target+band))+'" fill="#179c7518"/>';
  }
 }
 for(const l of lines){
  let path="",before=null, dots="";
  for(const [t,v] of l.a){
   if(!Number.isFinite(v)){before=null;continue}
   const xx=s(x(t)),yy=s(y(v));
   if(!before||(!l.long&&t-before>zone().stale*60))path+="M"+xx+" "+yy;
   else path+=l.step?"H"+xx+"V"+yy:"L"+xx+" "+yy;
   if(l.dots&&l.a.length<130)dots+='<circle cx="'+xx+'" cy="'+yy+'" r="2.7" fill="'+l.color+'" stroke="white"/>';
   before=t;
  }
  if(l.long&&before)path+="H"+right;
  svg+='<path d="'+path+'" stroke="'+l.color+'" stroke-width="'+(l.width||2.1)+'" stroke-linecap="round" stroke-linejoin="round" '+(l.dash?'stroke-dasharray="6 4"':'')+' fill="none"/>'+dots;
 }
 el.innerHTML=svg+'<path class="marker" stroke="#1b3c44" stroke-dasharray="3 3" fill="none"/></svg>';
 const marker=el.querySelector(".marker");
 chartFns.push(t=>marker.setAttribute("d",t?"M"+x(t)+" "+top+"V"+bot:""));
 el.onpointermove=e=>{
  const t=r.start+clip((e.clientX-el.getBoundingClientRect().left-left)/(right-left),0,1)*(r.end-r.start);
  const p=active.log.reduce((a,b)=>Math.abs(a.t-t)<Math.abs(b.t-t)?a:b);
  chartFns.forEach(f=>f(p.t));
  $("hover").textContent=time(p.t,true)+" · Raum "+num(p.room,2)+" °C · Ziel "+num(p.target)+" °C · Außen "+num(p.outdoor)+" °C · Gerät "+num(p.setting,0)+" °C · Vorschlag "+num(p.suggest,0)+" °C · "+p.reason;
 };
 el.onpointerleave=()=>chartFns.forEach(f=>f(0));
}
function render(){
 if(!report||$("results").hidden)return;
 const r=report,m=$("profile").value,fit=m==="saved"&&r.saved?r.saved.fit:r.fit;
 const params=Object.fromEntries(sliders.map(([k])=>[k,+$("r"+k).value]));
 const {stats}=fit;
 active=simulation(r,params,m==="none"?null:stats);
 const items=[
  ["Mittlere Abweichung",num(r.mae,2)+" K","Je gültigem Messpunkt"],
  ["Heizphase",num(r.n,0),"Verwertbare Raumwerte"],
  ["Geräteziel geändert",num(r.actual,0)+"×","Gemeldete Wechsel"],
  ["Typischer Abstand",num(r.medianGap)+" min","Zwischen Wertänderungen"]
 ];
 $("kpi").innerHTML=items.map(([a,b,c])=>"<div><small>"+a+"</small><b>"+b+"</b><small>"+c+"</small></div>").join("");
 chartFns=[];
 const line=(key,color,opts={})=>({a:active.log.map(p=>[p.t,p[key]]),color,...opts});
 const lines=[line("target","#bb6a20",{step:true,dash:true,width:1.7}),line("room","#007965",{dots:true})];
 $("insLabel").hidden=!$("inside").checked;
 if($("inside").checked)lines.push(line("inside","#397cb6",{step:true,width:1.5}));
 plot("temp",lines,params.band);
 plot("commands",[{a:r.settings.map(([t,v,mode])=>[t,mode==="heat"?v:null]),step:true,color:"#adbcba",long:true,width:1.5},
                  line("suggest","#7551ae",{step:true,width:2.4})]);
 $("compare").innerHTML='Vorgeschlagene Zielwechsel<strong>'+active.count+' statt '+r.actual+'</strong><small>Rechentest auf dem gemessenen Verlauf. Keine Prognose von Energie, Raumkurve oder Verdichterstarts.</small>';
 $("hover").textContent="Messpunkt über der Kurve auswählen. Lücken im Raumsignal werden nicht interpoliert.";
 const meta=[
  ["warm","Fühlerabstand beim Aufheizen","K","Geräte-Ist minus Raum-Ist unterhalb des Komfortbands. Die Differenz fließt nur relativ zu ihrem typischen Wert ein."],
  ["hold","Fühlerabstand nahe Ziel und darüber","K","Gleiche Differenz, sobald das Defizit höchstens dem gespeicherten Komfortband entspricht."],
  ["rate","Positive Aufheizrate","K/h","Temperaturanstieg in getrennten Fenstern ab "+num(fit.window)+" min bei konstantem Raumziel. Nur positive Werte bis 5 K/h."],
  ["cold","Aufheizrate bis 3 °C außen","K/h","Teilmenge der Anstiege bei kühlem Wetter. Bei weniger als drei Fenstern gilt die allgemeine Rate."],
  ["mild","Aufheizrate über 3 °C außen","K/h","Auswahl nach Außenwert zu Beginn des Fensters. Anstiege können auch von Sonne oder anderen Geräten stammen."],
  ["bias","Geräteziel beim Halten","K","Geräteziel minus Raumziel bei unveränderter Vorgabe, innerhalb des Bands und maximal 0,4 K/h Drift zwischen den Endpunkten."]
 ];
 $("learn").innerHTML=meta.map(([key,title,unit,why])=>{
  const a=stats[key],isRate=unit==="K/h",max=isRate?5:10,min=isRate?0:-5;
  const pct=v=>clip(100*(v-min)/(max-min),0,100);
  const mark=a.n?'<div class="dist"><span style="left:'+pct(a.low)+'%;width:'+(pct(a.high)-pct(a.low))+'%"></span><b style="left:'+pct(a.median)+'%"></b></div><small>Mittlere 50 % · '+num(a.low,2)+' bis '+num(a.high,2)+' '+unit+'</small>':'';
  return '<article><h3>'+title+'</h3><strong>'+(a.n?num(a.median,2)+" "+unit:"Noch offen")+'</strong><small>'+a.n+(isRate||key==="bias"?" Fenster":" Messpunkte")+(a.n<3?" · zu wenig Daten":" · Median")+'</small>'+mark+'<p>'+(r.shared&&["warm","hold"].includes(key)?"Erst mit einem separaten Raumfühler kann der Abstand für dieses Innengerät gelernt werden.":why)+'</p></article>'
 }).join("");
 if(!r.n)$("compare").textContent="Keine gültige Heizphase. In diesem Abschnitt werden weder neue Kennwerte noch Stellvorschläge abgeleitet.";
 const z=zone();
 $("sensor").innerHTML='<h2>Messrhythmus</h2><p>Vorgabe <b>'+(z.cadence?num(z.cadence,0)+" Sekunden":"automatisch")+'</b> · Median <b>'+num(r.medianGap)+' min</b> · 95 % der Abstände bis <b>'+num(r.p95)+' min</b>.</p><p>'+r.staleGaps+' Abstände über '+num(z.stale,0)+' Minuten. Nach längeren Pausen beginnt ein neuer Trend. Ein gleichbleibender Messwert kann im Recorder unsichtbar sein. Die Meldezeit des physischen Sensors lässt sich daraus nicht sicher ableiten.</p><p><b>'+(m==="saved"&&r.saved?"Hintergrundprofil bis "+time(r.saved.end,true):m==="none"?"Simulation ohne Lernwerte. Karten zeigen den gewählten Zeitraum.":"Rückblick auf das gewählte Fenster")+'</b>. Der Test darf Lernwerte aus dem dargestellten Zeitraum enthalten. Er ist keine unabhängige Erfolgsmessung. Das gespeicherte Band für die Lernphasen beträgt ±'+num(z.band,2)+' K.</p>';
 const c=r.compressor;
 $("motor").innerHTML='<h2>Verdichter · optional</h2>'+(c?
 '<p><b>'+num(c.active,0)+' min</b> geschätzte Aktivität · '+c.starts+' erkannte Übergänge · '+c.coverage+' % Abdeckung</p><p>'+esc(c.unit||"Einzelgerät")+' · '+(c.source==="action"?"Heiz- oder Kühlmeldung von "+c.members+" Innengerät(en). Kein Nachweis physischer Starts.":"Schwellwert des konfigurierten Sensors mit 20 % Hysterese. Signalqualität prüfen.")+' Minutenraster. Gemeinsame Außengeräte nur einmal zählen.</p>':
 '<p>Auswertung ausgeschaltet. Optional lassen sich der gemeldete Heizbetrieb, ein Leistungssensor oder eine Frequenz auswerten.</p>')+'<p>Diese Diagnose beeinflusst in Version 0.1 die Stellvorschläge nicht.</p>';
 $("rows").innerHTML='<table><thead><tr>'+["Zeit","Raum","Ziel","Außen","Gerät innen","Geräteziel","Lüfter","Trend K/h","Vorschlag","Grund"].map(h=>"<th>"+h+"</th>").join("")+'</tr></thead><tbody>'+active.log.slice(-250).reverse().map(p=>"<tr>"+[time(p.t,true),num(p.room,2),num(p.target),num(p.outdoor),num(p.inside),num(p.setting),p.fan||"–",num(p.slope,2),num(p.suggest),p.reason].map(x=>"<td>"+esc(x)+"</td>").join("")+"</tr>").join("")+"</tbody></table>";
}
function fields(){
 function field(obj,key,label,type="text",list=null){
  const value=obj[key];
  const el=document.createElement("label");
  el.textContent=label;
  const input=document.createElement(type==="select"?"select":"input");
  if(type==="select")for(const [v,title] of Object.entries(list))input.add(new Option(title,v));
  else input.type=type;
  if(type==="number"){input.step="any";input.required=true}
  if(type==="checkbox"){input.checked=value;el.className="inline"}
  else input.value=value;
  if(list===true)input.setAttribute("list","entities");
  input.oninput=()=>{obj[key]=type==="number"?input.valueAsNumber:type==="checkbox"?input.checked:input.value};
  el.append(input);return el
 }
 $("fields").replaceChildren();
 draft.zones.forEach((z,i)=>{
  const details=document.createElement("details"),sum=document.createElement("summary");
  sum.textContent=z.name;details.open=i===zi;details.append(sum);
  const grid=document.createElement("div");grid.className="fields";details.append(grid);
  grid.append(field(z,"name","Bereich"),field(z,"learn","Im Hintergrund lernen","checkbox"));
  for(const [k,l] of Object.entries({room:"Raumtemperatur · °C",target:"Raumziel · °C",outdoor:"Außenfühler · °C",enable:"Heizfreigabe · optional",boost:"Booster +0,5 K · erstes Gerät, optional"}))grid.append(field(z,k,l,"text",true));
  for(const [k,l] of Object.entries({cadence:"Meldeintervall in s · 0 = automatisch",stale:"Trend nach Pause zurücksetzen · min",band:"Komfortband ± K",wait:"Mindestabstand · min",horizon:"Vorausschau · min",limit:"Maximale Vorgabe · °C"}))grid.append(field(z,k,l,"number"));
  z.devices.forEach((d,j)=>{
   const h=document.createElement("h3");h.textContent="Innengerät "+(j+1);grid.append(h);
   grid.append(field(d,"name","Name"),field(d,"climate","Lokale climate-Entität","text",true),
    field(d,"room","Eigener Raumfühler · optional","text",true),field(d,"unit","Außengerät · gleiche Gruppe = gleicher Name"),
    field(d,"source","Verdichterschätzung","select",{off:"Aus",action:"Betriebsmeldung (Gruppe)",watts:"Leistung in W",kw:"Leistung in kW",hz:"Frequenz in Hz"}),
    field(d,"power","Leistungs- oder Frequenzsensor","text",true),field(d,"threshold","Schwelle in W bzw. Hz","number"),field(d,"powerAge","Max. Signalalter · min","number"));
  });
  $("fields").append(details);
 })
}
function settings(){
 draft=JSON.parse(JSON.stringify(state.config));fields();$("msg").textContent="";$("settings").showModal();
 request("entities").then(ids=>{$("entities").replaceChildren(...ids.map(id=>new Option(id,id)))}).catch(()=>{$("msg").textContent="Keine Vorschläge, IDs bitte eingeben."})
}
async function init(){
 try{
  state=archive?.state||await request("status");
  if(archive){
   for(const k of ["prefs","start","end","day","load"])$(k).disabled=true;
   $("prefs").textContent="Offline";
   const choose=document.createElement("select");choose.id="period";choose.setAttribute("aria-label","Gespeicherte Zeiträume");
   archive.periods.forEach((v,i)=>choose.add(new Option(v.label,i)));
   choose.onchange=()=>load(false);
   $("day").replaceWith(choose);$("load").hidden=true;
  }else range(Date.now()/1000);
  $("devices").onchange=e=>selectZone(zi,+e.target.value);
  $("load").onclick=()=>load(true);
  if(!archive)$("day").onclick=()=>{range(Date.now()/1000);load(true)};
  $("inside").onchange=render;$("profile").onchange=render;
  $("reset").onclick=()=>{controls();$("profile").value="fit";render()};
  $("prefs").onclick=settings;$("close").onclick=()=>$("settings").close();
  $("config").onsubmit=async e=>{
   e.preventDefault();$("save").disabled=true;
   try{await request("config",draft);state=await request("status");$("settings").close();await selectZone(zi,di,true)}
   catch(error){$("msg").textContent=error.message}finally{$("save").disabled=false}
  };
  $("import").onchange=async e=>{
   try{
    const v=JSON.parse(await e.target.files[0].text());
    if(v.zones.length!==2||v.zones[0].devices.length!==2||v.zones[1].devices.length!==1)throw Error();
    draft=v;fields();$("msg").textContent="Profil geladen. Bitte prüfen und speichern."
   }catch{$("msg").textContent="Profil konnte nicht gelesen werden."}
   e.target.value="";
  };
  $("export").onclick=()=>{
   const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify(draft,null,2)],{type:"application/json"}));
   a.download="ac-profile.private.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  let timer;window.addEventListener("resize",()=>{clearTimeout(timer);timer=setTimeout(render,160)});
  await selectZone(0,0);
  if(!archive && state.live)setInterval(async()=>{
   if(document.hidden||$("settings").open||$("load").disabled)return;
   try{
    state=await request("status");
    if(Math.abs(Date.parse($("end").value)-Date.now())<600000){
     const width=Date.parse($("end").value)-Date.parse($("start").value);
     $("start").value=inputDate((Date.now()-width)/1000);
     $("end").value=inputDate(Date.now()/1000);
     await load(false);
    }
   }catch(e){say(e.message,true)}
  },300000);
 }catch(e){say(e.message,true)}
}
init();
