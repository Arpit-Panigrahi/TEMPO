import subprocess
from pathlib import Path

def test_snapshot_bound_direction_context():
    script = r"""
const assert=require('assert'), api=require('./v2/web/direction_context.js');
let data={};const storage={getItem:k=>data[k]||null,setItem:(k,v)=>data[k]=v};
const c=api.create(storage),f={match_id:'m',snapshot_id:'s',period:1};
assert.equal(c.read(f).source,'unknown');
c.confirm(f,'max');assert.equal(c.read(f).home,'max');assert.equal(c.read(f).away,'min');
assert.equal(c.read({...f,period:2}).source,'unknown');
assert.equal(c.read({...f,snapshot_id:'new'}).source,'unknown');
assert.equal(c.read({...f,match_id:'other'}).source,'unknown');
assert.equal(api.screenRight('max',false),true);assert.equal(api.screenRight('max',true),false);
assert.equal(api.create(storage).read(f).source,'user_confirmed');
c.confirm(f,'unknown');assert.equal(c.read(f).source,'unknown');
assert.equal(c.read({...f,attacking_direction:{home:'left_to_right'}}).source,'unknown');
c.confirm(f,'min');c.view(f,'home_right');assert.equal(c.read(f).mode,'home_right');
assert.equal(c.read({...f,period:2}).mode,'recorded');
assert.equal(api.create({getItem:()=>'{bad',setItem:()=>{throw Error('blocked')}}).read(f).source,'unknown');
console.log('direction identity, reset, persistence, unknown and flip PASS');
"""
    r=subprocess.run(['node','-e',script],cwd=Path(__file__).resolve().parents[2],capture_output=True,text=True)
    assert r.returncode==0,r.stdout+r.stderr


def test_latest_intent_debounce_and_busy_retry():
    script = r"""
const assert=require('assert'), api=require('./v2/web/analysis_controller.js');
(async()=>{
 const frame={match_id:'m',snapshot_id:'s',period:1,index:1,source_frame_id:1};let calls=0;
 const c=api.create({debounceMs:20,onChange:()=>{},fetchImpl:async()=>{calls++;return {status:calls===1?503:200,ok:calls!==1,json:async()=>calls===1?{error:{code:'science_busy'}}:{...frame,canonical_index:1,layer:'shape',available:true}}}});
 const a=c.update({frame,layer:'space'});const b=c.update({frame,layer:'shape'});await Promise.all([a,b]);assert.equal(calls,2);assert.equal(c.result().layer,'shape');
 let attempts=0;const d=api.create({onChange:()=>{},fetchImpl:async()=>{attempts++;return {status:503,ok:false,json:async()=>({error:{code:'science_busy'}})}}});
 await d.update({frame,layer:'shape'});assert.equal(attempts,3);assert.equal(d.status(),'error');
 let cancelledCalls=0;const e=api.create({debounceMs:20,onChange:()=>{},fetchImpl:async()=>{cancelledCalls++;throw Error('must not request')}});
 const p=e.update({frame,layer:'shape'});await e.update({frame,layer:'off'});await p;assert.equal(cancelledCalls,0);
 console.log('bounded retries and latest intent PASS');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    r=subprocess.run(['node','-e',script],cwd=Path(__file__).resolve().parents[2],capture_output=True,text=True)
    assert r.returncode==0,r.stdout+r.stderr
