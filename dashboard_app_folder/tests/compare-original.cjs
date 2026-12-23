const vm=require('vm'),fs=require('fs'),assert=require('assert/strict'),path=require('path');
const root=path.resolve(__dirname,'..');
if(!process.argv[2]){console.error('Usage: node tests/compare-original.cjs /path/to/original.html');process.exit(2);}
const original=fs.readFileSync(process.argv[2],'utf8');
const html=fs.readFileSync(root+'/templates/index.html','utf8');
const scripts=[...html.matchAll(/<script src="([^"]+)"/g)].map(m=>root+m[1]);
const css=[...html.matchAll(/<link rel="stylesheet" href="([^"]+)"/g)].map(m=>root+m[1]);
assert.equal(css.map(f=>fs.readFileSync(f,'utf8')).join(''),original.slice(original.indexOf('  <style>')+10,original.indexOf('  </style>')));
const ids=new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]));
const src=original.slice(original.indexOf('\n<script>')+9,original.lastIndexOf('</script>'));
function run(sources){
 const elements=new Map(),timers=[],errors=[];
 function node(id){
   if(elements.has(id))return elements.get(id);
   const el={id,value:'',dataset:{},style:{},children:[],events:[],classList:{toggle(){},add(){},remove(){}},addEventListener(name){this.events.push(name)},appendChild(n){this.children.push(n)},querySelectorAll(){return []},querySelector(){return node('sub'+id)},innerHTML:'',textContent:''};
   elements.set(id,el);return el;
 }
 let n=0;
 const document={getElementById(id){assert(ids.has(id),'missing element '+id);return node(id)},querySelectorAll(){return []},createElement(){return node('created'+(++n))},addEventListener(){}};
 const c=vm.createContext({document,console:{error:(...a)=>errors.push(String(a)),warn(){}},setInterval:(cb,ms)=>timers.push(ms),setTimeout(){},URLSearchParams,fetch:async()=>{throw Error('Unexpected fetch in mock')},alert(){}});
 sources.forEach((s,i)=>vm.runInContext(s,c,{filename:'script-'+i}));
 return new Promise(resolve=>setImmediate(()=>{
  assert.deepEqual(errors,[]);
  const outputs=vm.runInContext(`JSON.stringify({
    date:productionDayParts('2026-12-22'), duration:fmtHMS(3700), export:apiUrl('demo_machine','2026-12-22'),
    yield:computeYieldForCurrentView({yield:{pass:12,failed:2}},'2026-12-22'),
    report:buildOperationalReportHtml({start_date:'2026-12-21',end_date:'2026-12-23',mode:'day',machine_labels:{screw2:'Screw 2'},buckets:[],errors:[]}),
    gap:(()=>{const g=buildGapAlertGroups([{machine:{id:'hs',label:'HS'},ct:{available:true,gap_points:[{timestamp:'2026-12-23T09:01:00',seconds:60}]}}],'30',120);return [gapReportCsv(gapReportData(g,'30',120)),gapReportHtml(g,'30',120,null)]})(),
    tab:activeTab, mode:inquiryQMode, machine:currentMachineId
  })`,c);
  resolve({outputs,timers,events:[...elements.values()].filter(e=>e.events.length).map(e=>[e.id,e.events]).sort(),machineCards:node('machinesGrid').children.length,errorCards:node('errorGrid').children.length});
 }));
}
(async()=>{
 const before=await run([src]),after=await run(scripts.map(f=>fs.readFileSync(f,'utf8')));
 assert.deepEqual(after,before);
 assert.equal(after.machineCards,1);assert.equal(after.errorCards,1);
 assert.equal(after.timers.length,3);
 console.log('PASS: CSS concatenation is byte-identical; mocked startup, listener registration, card creation, timers, sample date/yield functions and operational/gap HTML and CSV outputs match.');
})().catch(e=>{console.error(e);process.exit(1)});
