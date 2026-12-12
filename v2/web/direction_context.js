/* Display context only. Never changes canonical data or scientific inputs. */
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.TempoV2Direction=factory();}(typeof globalThis!=='undefined'?globalThis:this,function(){
'use strict';
var VERSION='direction-context.1', KEY='tempo.v2.direction.1';
function screenRight(goal,flip){return goal==='max'?!flip:flip;}
function create(storage){
 var entries={};
 try{var saved=JSON.parse(storage.getItem(KEY)||'{}');if(saved&&typeof saved==='object'&&!Array.isArray(saved))entries=Object.fromEntries(Object.keys(saved).slice(-64).map(function(k){return [k,saved[k]];}));}catch(e){/* Local settings are optional. */}
 function key(f){return f&&f.snapshot_id?JSON.stringify([f.match_id,f.snapshot_id,f.period]):null;}
 function read(f){
  var k=key(f),s=k&&entries[k],home=s&&['min','max'].includes(s.home)?s.home:null;
  return {version:VERSION,match_id:f&&f.match_id,snapshot_id:f&&f.snapshot_id,period:f&&f.period,
   home:home,away:home?(home==='max'?'min':'max'):null,source:home?'user_confirmed':'unknown',
   evidence:home?'User confirmed this half; away attacks the opposite goal by the two-sided football convention.':'No verified team/period direction supplied.',
   mode:home&&s.mode==='home_right'?'home_right':'recorded'};
 }
 function save(f,s){var k=key(f);if(!k)return;entries=Object.assign({},entries,{[k]:s});var keys=Object.keys(entries);if(keys.length>64)entries=Object.fromEntries(keys.slice(-64).map(x=>[x,entries[x]]));try{storage.setItem(KEY,JSON.stringify(entries));}catch(e){/* Retain in-memory context for this session. */}}
 return {read:read,confirm:function(f,home){save(f,{home:['min','max'].includes(home)?home:null,mode:'recorded'});},view:function(f,mode){var s=read(f);save(f,{home:s.home,mode:mode==='home_right'?'home_right':'recorded'});}};
}
function draw(ctx,t,d){
 if(!d||!d.home)return;
 ctx.save();ctx.lineWidth=2;ctx.setLineDash([]);ctx.font='600 16px Segoe UI, sans-serif';ctx.textAlign='center';
 ['home','away'].forEach(function(team,i){
  var y=i?4:t.W_m-4,goal=d[team],a=goal==='max'?t.L*.36:t.L*.64,b=goal==='max'?t.L*.64:t.L*.36;
  var x0=t.toX(a),x1=t.toX(b),py=t.toY(y),sign=x1>x0?1:-1;
  ctx.strokeStyle=team==='home'?'#b8d8ff':'#ffd2b4';ctx.fillStyle=ctx.strokeStyle;
  ctx.beginPath();ctx.moveTo(x0,py);ctx.lineTo(x1,py);ctx.lineTo(x1-sign*7,py-5);ctx.moveTo(x1,py);ctx.lineTo(x1-sign*7,py+5);ctx.stroke();
  ctx.fillText(team==='home'?'Home attacks':'Away attacks',(x0+x1)/2,py-7);
 });ctx.restore();
}
return {create:create,screenRight:screenRight,draw:draw};
}));
