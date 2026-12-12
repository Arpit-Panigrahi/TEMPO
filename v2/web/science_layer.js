/* Canvas projection only. All measures and predictions come from the server. */
(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.TempoV2ScienceLayer=factory();}(typeof globalThis!=='undefined'?globalThis:this,function(){
'use strict';
function pair(p){return Array.isArray(p)&&p.length===2&&p.every(Number.isFinite);}
function draw(ctx,t,r,frame){
 if(!r||!r.available||!r.data)return;
 var d=r.data,home='#9bc5f2',away='#efbb95';
 ctx.save();ctx.beginPath();ctx.rect(Math.min(t.toX(0),t.toX(t.L)),Math.min(t.toY(0),t.toY(t.W_m)),Math.abs(t.toX(t.L)-t.toX(0)),Math.abs(t.toY(t.W_m)-t.toY(0)));ctx.clip();
 function path(points,color,dash,close){if(!points||!points.length||!points.every(pair))return;ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=2.5;ctx.setLineDash(dash||[]);points.forEach(function(p,i){ctx[i?'lineTo':'moveTo'](t.toX(p[0]),t.toY(p[1]));});if(close){ctx.closePath();ctx.fillStyle=color;ctx.globalAlpha=.12;ctx.fill();ctx.globalAlpha=1;}ctx.stroke();}
 if(r.layer==='shape'){
  Object.keys(d.hulls_xy_m||{}).forEach(function(team){path(d.hulls_xy_m[team],team==='home'?home:away,team==='home'?[]:[7,4],true);});
  (d.features.teams||[]).forEach(function(team){var p=team.centroid_xy_m;if(pair(p)){ctx.setLineDash([]);ctx.strokeStyle=team.team_id==='home'?home:away;ctx.beginPath();ctx.arc(t.toX(p[0]),t.toY(p[1]),5,0,Math.PI*2);ctx.stroke();}});
 }else if(r.layer==='space'){
  (d.grid_points_xy_m||[]).forEach(function(p,i){if(!pair(p))return;var lo=d.margin_lower_s[i],hi=d.margin_upper_s[i];if(!Number.isFinite(lo)||!Number.isFinite(hi))return;
   var x0=t.toX(p[0]-2.5),x1=t.toX(p[0]+2.5),y0=t.toY(p[1]-2.5),y1=t.toY(p[1]+2.5),x=Math.min(x0,x1),y=Math.min(y0,y1),w=Math.abs(x1-x0),h=Math.abs(y1-y0);
   ctx.fillStyle=lo>1e-12?home:hi < -1e-12?away:'#deded5';ctx.globalAlpha=.26;ctx.fillRect(x,y,w,h);ctx.globalAlpha=.65;ctx.strokeStyle='#f3f0e8';ctx.lineWidth=1;ctx.setLineDash([]);ctx.beginPath();
   if(lo<=1e-12&&hi>=-1e-12){ctx.moveTo(x,y+h);ctx.lineTo(x+w,y);}
   else if(lo>1e-12){ctx.arc(t.toX(p[0]),t.toY(p[1]),1.5,0,Math.PI*2);}
   else{ctx.rect(t.toX(p[0])-1.5,t.toY(p[1])-1.5,3,3);}ctx.stroke();ctx.globalAlpha=1;
  });
 }else if(r.layer==='passing'){path(d.lane_xy_m,'#fff4d5',[9,5]);}
 else if(r.layer==='relations'){
  var nodes={};(d.nodes||[]).forEach(function(n){nodes[n.node_id]=n.xy_m;});
  Object.values(d.edges||{}).flat().slice(0,12).forEach(function(e){path([nodes[e.src_id],nodes[e.dst_id]],e.src_team===e.dst_team?home:away,e.src_team===e.dst_team?[]:[5,5]);});
 }else if(r.layer==='forecast'){
  var p=frame.players&&frame.players[d.player_id];path((p&&pair(p.xy_m)?[p.xy_m]:[]).concat(d.predicted_xy_m||[]),'#fff4d5',[6,5]);
  var end=(d.predicted_xy_m||[]).at(-1);if(pair(end)){ctx.setLineDash([3,3]);ctx.strokeStyle='#fff4d5';ctx.beginPath();ctx.arc(t.toX(end[0]),t.toY(end[1]),8,0,Math.PI*2);ctx.stroke();}
 }
 ctx.restore();
}
return {draw:draw};
}));
