// Standalone JS tests for replay, plus optional offline snapshot rendering in a minimal DOM.
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const ui=fs.readFileSync("adaptive_ac_control/web/ui.js","utf8");
const doc=fs.readFileSync("adaptive_ac_control/web/index.html","utf8");
const archive=process.argv[2]?JSON.parse(fs.readFileSync(process.argv[2],"utf8")):null;
const elements={};
class Element {
 constructor(id){this.id=id;this.children=[];this.options=[];this.clientWidth=750;this.value="";this.hidden=false}
 set innerHTML(v){
  this.html=v;
  if(this.id==="zones")this.children=[{},{}];
  if(this.id==="controls"){
   for(const a of v.matchAll(/id="(\w+)"[^>]*?value="([^"]+)"/g))elements[a[1]]=Object.assign(new Element(a[1]),{value:a[2]});
   for(const a of v.matchAll(/output id="(\w+)"/g))elements[a[1]]=new Element(a[1]);
  }
 }
 setAttribute(k,v){this[k]=v}
 querySelector(){return new Element()}
 add(x){if(this.options.length===0)this.value=x.value;this.options.push(x)}
 replaceWith(x){delete elements[this.id];elements[x.id]=x}
}
for(const m of doc.matchAll(/ id="(\w+)"/g))elements[m[1]]=new Element(m[1]);
elements.profile.options=[{},{},{}];elements.profile.value="fit";
const context={window:{AAC_ARCHIVE:archive,addEventListener(){}},
 document:{getElementById:id=>elements[id],createElement:()=>new Element()},
 Option:class{constructor(label,value){this.value=value}},console};
vm.createContext(context);
vm.runInContext(ui.replace(/\ninit\(\);\s*$/,""),context);
const ev=s=>vm.runInContext(s,context);
ev("state={config:{zones:[{stale:10}]}}");
const params={horizon:20,wait:5,band:.2,gain:1,limit:27};
const points=Array.from({length:8},(_,i)=>({ok:true,room:19,setting:20,target:22,t:120*i,segment:1}));
let result=context.simulation({points,cadence:90},params,null);
assert.equal(result.count,3);
assert.equal(result.log.at(-1).suggest,23);
points[2].ok=false;
result=context.simulation({points,cadence:90},params,null);
assert.equal(result.log[2].suggest,null);
assert.equal(result.log[3].reason,"Neuer Messabschnitt");
assert.equal(context.simulation({points:[],cadence:0},params,null).count,0);
console.log("Replay tests passed");
async function testArchive(){
 await context.init();
 assert.equal(elements.status.className,"",elements.status.textContent);
 for(let i=0;i<archive.periods.length;i++){
  elements.period.value=i;
  for(const [z,d] of [[0,0],[0,1],[1,0]]){
   await context.selectZone(z,d);
   assert.equal(elements.results.hidden,false,elements.status.textContent);
   assert(!elements.status.className,elements.status.textContent);
   assert(elements.temp.html.includes("<svg"));
   for(let size of [320,820]){
    elements.temp.clientWidth=size;elements.inside.checked=size===320;
    for(let n of [0,5,20]){
     elements.rwait.value=n;
     context.render();
     for(const k of ["temp","commands","learn","rows","compare"])assert(!/NaN|undefined|Infinity/.test(elements[k].html),k);
    }
   }
   console.log(i,z,d,ev("report.actual"),ev("active.count"));
  }
 }
}
if(archive)testArchive().catch(e=>{console.error(e);process.exitCode=1});
