(()=>{
window.r1={start:Date.now(),actions:[],errors:[],requests:[],draws:[],holds:false};
addEventListener('error',e=>r1.errors.push(e.message));
addEventListener('unhandledrejection',e=>r1.errors.push(String(e.reason)));
const original=fetch;
window.fetch=async(...args)=>{let start=performance.now();let r=await original(...args);r1.requests.push({url:String(args[0]),status:r.status,ms:performance.now()-start,time:Date.now()});return r;};
const draw=TempoV2ScienceLayer.draw;
TempoV2ScienceLayer.draw=function(ctx,t,r,f){
let ops=[];const proxy=new Proxy(ctx,{get(o,k){if(['moveTo','lineTo','arc','fillRect'].includes(k))return(...a)=>{ops.push({k,a});return o[k](...a)};let v=o[k];return typeof v==='function'?v.bind(o):v;},set(o,k,v){o[k]=v;return true}});
draw(proxy,t,r,f);
let points=r.layer==='shape'?Object.values(r.data.hulls_xy_m).flat():r.layer==='passing'?(r.data.lane_xy_m||[]):r.layer==='forecast'?(r.data.predicted_xy_m||[]):[];
if(r.layer==='relations'){let nodes=Object.fromEntries(r.data.nodes.map(n=>[n.node_id,n.xy_m]));points=Object.values(r.data.edges).flat().slice(0,12).flatMap(e=>[nodes[e.src_id],nodes[e.dst_id]]);}
let errors=points.map(([x,y])=>{let px=t.padX+(t.flip180?t.L-x:x)*t.scale,py=t.padY+(t.flip180?y:t.W_m-y)*t.scale;return Math.min(...ops.filter(o=>o.k!=='fillRect').map(o=>Math.hypot(o.a[0]-px,o.a[1]-py)))});
r1.draws.push({time:Date.now(),match:r.match_id,index:r.canonical_index,layer:r.layer,coherent:r.match_id===f.match_id&&r.snapshot_id===f.snapshot_id&&r.canonical_index===f.index,flip:t.flip180,dpr:devicePixelRatio,points:points.length,error:errors.length?Math.max(...errors):null});
r1.last={t,r,f};
};
window.r1Step=async(mode,index)=>{
await TempoV2App.goToFrame(index,true);
let s=document.getElementById('analysisSelect');s.value=mode;s.dispatchEvent(new Event('change'));
if(['passing','relations','forecast'].includes(mode)){let p=document.getElementById('analysisPlayer');p.selectedIndex=Math.min(2,p.options.length-1);p.dispatchEvent(new Event('change'));}
await new Promise(r=>setTimeout(r,900));
let f=TempoV2App.getCommittedState().currentFrame;
r1.actions.push({time:Date.now(),mode,match:f.match_id,snapshot:f.snapshot_id,period:f.period,index:f.index,source:f.source_frame_id,status:document.getElementById('analysisStatus').textContent,direction:document.getElementById('orientationPill').textContent});
};
r1.loop=(async()=>{
let n=0;
while(Date.now()-r1.start<610000){
if(!r1.holds){
try{
if(n%16===0)await TempoV2App.loadMatch(n%32===0?'metrica_game_1':'DFL-MAT-J03WMX',250);
await r1Step(['shape','space','passing','relations','changes','candidates','forecast','off'][n%8],250+(n%5)*25);
}catch(e){r1.errors.push(String(e))}
n++;
}
await new Promise(r=>setTimeout(r,7000));
}
r1.end=Date.now();
})();
return {started:r1.start};
})()
