"""003P browser module regressions run actual JavaScript in Node."""
import subprocess
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]


def test_analysis_race_and_projection():
    script = r"""
const assert = require('assert');
const api = require('./v2/web/analysis_controller.js');
const draw = require('./v2/web/science_layer.js');
const geom = require('./v2/web/pitch_geometry.js');
(async () => {
 let resolve, events=[];
 const c=api.create({fetchImpl:()=>new Promise(r=>resolve=r),onChange:s=>events.push(s)});
 const f={match_id:'m',snapshot_id:'s',period:1,index:4,source_frame_id:9};
 const p=c.update({frame:f,layer:'shape',playing:false,player_id:null});
 c.update({frame:{...f,index:5},layer:'off',playing:false});
 resolve({ok:true,json:async()=>({match_id:'m',snapshot_id:'s',period:1,canonical_index:4,source_frame_id:9,layer:'shape',available:true,data:{}})});
 await p; assert.equal(c.result(),null);
 assert.equal(events.at(-1).status,'off');
 let calls=0;
 const b=api.create({fetchImpl:async()=>{calls++;return {ok:true,json:async()=>({match_id:'m',snapshot_id:'wrong',period:1,canonical_index:4,source_frame_id:9,layer:'shape',available:true})}},onChange:()=>{}});
 await b.update({frame:f,layer:'shape',playing:true});assert.equal(calls,0);
 await b.update({frame:f,layer:'shape',playing:false});assert.equal(b.result(),null);
 assert.equal(b.status(),'error');
 for(const flip of [false,true]) {
  const t=geom.createTransform({canvasW:900,canvasH:600,pitchL:105,pitchW:68,flip180:flip});
  const points=[];
  const ctx=new Proxy({moveTo:(x,y)=>points.push([x,y]),lineTo:(x,y)=>points.push([x,y])},{get:(o,k)=>k in o?o[k]:()=>{},set:(o,k,v)=>(o[k]=v,true)});
  draw.draw(ctx,t,{layer:'passing',available:true,data:{lane_xy_m:[[10,20],[30,40]]}},f);
  assert(points.some(p=>Math.abs(p[0]-t.toX(10))<1e-8 && Math.abs(p[1]-t.toY(20))<1e-8));
 }
 console.log('analysis race, playback gate, mismatch and projection PASS');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr
