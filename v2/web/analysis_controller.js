/* Exact-key, abortable pause-and-inspect request state. No scientific math. */

(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.TempoV2Analysis=factory();}(typeof globalThis!=='undefined'?globalThis:this,function(){

'use strict';

function matches(r,c){var f=c.frame;return !!(r&&f&&r.match_id===f.match_id&&r.snapshot_id===f.snapshot_id&&r.period===f.period&&r.canonical_index===f.index&&r.source_frame_id===f.source_frame_id&&r.layer===c.layer);}

function create(opts){

 var seq=0,ctrl=null,key=null,value=null,status='off';

 function publish(s,data,message){status=s;value=s==='ready'?data:null;opts.onChange({status:s,data:data||null,message:message||''});}

 function invalidate(){seq++;if(ctrl)ctrl.abort();ctrl=null;key=null;value=null;}

 async function update(c,force){

  var next=JSON.stringify([c.frame&&[c.frame.match_id,c.frame.snapshot_id,c.frame.period,c.frame.index,c.frame.source_frame_id],c.layer,c.player_id,c.team_id,c.horizon_s,c.baseline,c.lookback,c.playing,c.busy]);

  if(next===key&&!force)return;invalidate();key=next;var intent=seq;

  if(c.layer==='off'){if(status!=='off')publish('off');return;}

  if(c.playing||c.busy||!c.frame){if(status==='paused')return;publish('paused',null,c.playing?'Pause replay to inspect this frame.':'Waiting for the displayed frame.');return;}

  if(!c.frame.snapshot_id){publish('error',null,'Snapshot identity unavailable. Reload match data.');return;}

  if(['passing','relations','forecast'].includes(c.layer)&&!c.player_id){publish('unavailable',null,'Select an observed player on the pitch or in the list.');return;}

  ctrl=new AbortController();publish('loading',null,'Loading analysis for this frame…');

  var query=new URLSearchParams({snapshot_id:c.frame.snapshot_id,frame_index:c.frame.index});

  if(c.player_id)query.set('player_id',c.player_id);

  if(c.team_id)query.set('team_id',c.team_id);

  if(c.layer==='forecast'){query.set('horizon_s',c.horizon_s||1);query.set('baseline',c.baseline||'F1_constant_velocity');}

  try{

   var requestSignal=ctrl.signal;
   if(opts.debounceMs) { await new Promise(function(resolve){setTimeout(resolve,opts.debounceMs);}); if(intent!==seq)return; }
   var res,data;
   for(var attempt=0;attempt<3;attempt++) {
    if(intent!==seq)return;
    res=await (opts.fetchImpl||fetch)('/api/v2/matches/'+encodeURIComponent(c.frame.match_id)+'/science/'+c.layer+'?'+query,{signal:requestSignal,cache:'no-store'});
    data=await res.json();if(intent!==seq)return;
    if(res.status!==503 || attempt===2 || !data.error || data.error.code!=='science_busy')break;
    await new Promise(function(resolve){setTimeout(resolve,200*(attempt+1));});
   }

   if(res.status===409){publish('error',null,'The loaded data changed. Reloading a consistent frame…');if(opts.onConflict)opts.onConflict();return;}

   if(!res.ok)throw new Error(res.status===503?'Analysis is busy or unavailable. Retry while paused.':'Analysis could not be loaded.');

   if(!matches(data,c))throw new Error('Analysis did not match the displayed frame. Retry.');

   publish(data.available?'ready':'unavailable',data,data.reason||'');

  }catch(e){if(intent!==seq||e.name==='AbortError')return;publish('error',null,e.message);}

 }

 return {update:update,invalidate:invalidate,result:function(){return value;},status:function(){return status;}};

}

function number(v,unit){return typeof v==='number'&&Number.isFinite(v)?v.toFixed(2)+(unit?' '+unit:''):'Unavailable';}

function interval(v){return Array.isArray(v)?number(v[0])+' to '+number(v[1],'s'):'Unavailable';}

function readable(s){return String(s||'Unavailable').replace(/_/g,' ');}

function createUI(opts){

 var doc=opts.document, ids=['analysisSelect','analysisPanel','analysisStatus','analysisValues','analysisMethods','analysisRetry','analysisPlayer','analysisPlayerField','analysisTeam','analysisTeamField','analysisLookback','analysisLookbackField','analysisHorizon','analysisHorizonField','analysisBaseline','analysisBaselineField'];

 var e={};ids.forEach(function(id){e[id]=doc.getElementById(id);});

 var lastContext=null,playerSignature='';

 function row(label,value){var dt=doc.createElement('dt'),dd=doc.createElement('dd');dt.textContent=label;dd.textContent=value;e.analysisValues.appendChild(dt);e.analysisValues.appendChild(dd);}

 function paint(s){

  e.analysisPanel.hidden=e.analysisSelect.value==='off';e.analysisValues.textContent='';e.analysisRetry.hidden=s.status!=='error';

  var r=s.data,d=r&&r.data,c=lastContext;

  var stamp=c&&c.frame?' · Half '+c.frame.period+' · '+number(c.frame.source_timestamp_s,'s')+' · frame '+c.frame.source_frame_id:'';

  var reasons={artifact_provenance_not_verified:'Unavailable: saved research results have not passed artifact provenance verification.',gross_velocity_anomaly:'Unavailable: an unusually high observed speed makes this model unreliable.',observed_cohort_velocity_incomplete:'Unavailable: velocity is missing for part of the observed player group.',excluded_ball_missing:'Unavailable: ball position is missing.',excluded_inactive_ball:'Unavailable: the ball is recorded out of play.',excluded_airborne_ball:'Unavailable: the ball is above the ground-pass height limit.'};

  e.analysisStatus.textContent=(s.status==='ready'?(r.claim_class==='DESCRIPTIVE'?'Descriptive measurements':'Experimental model — assumptions apply'):(reasons[s.message]||readable(s.message||s.status)))+stamp;

  e.analysisMethods.textContent=r?JSON.stringify({model:r.model_version,snapshot:r.snapshot_id,source_frame:r.source_frame_id,quality:r.quality,assumptions:r.assumptions,config:d&&d.config,remediation:r.remediation},null,2):'';

  if(s.status==='ready'&&d){

   if(r.layer==='shape'){

    (d.features.teams||[]).forEach(function(t){row(t.team_id==='home'?'Home observed shape':'Away observed shape',t.observed_count+' players · width '+number(t.lateral_width_m,'m')+' · span '+number(t.longitudinal_span_m,'m'));row('Area / dispersion',number(t.convex_hull_area_m2,'m²')+' / '+number(t.centroid_dispersion_rms_m,'m'));});

   }else if(r.layer==='space'){

    row('Pitch key','Navy / circles: home earlier; terracotta / squares: away earlier; hatching: uncertain.');row('Ball arrival margin',interval(d.ball_evaluation&&d.ball_evaluation.margin_interval_s));row('Interpretation','Free-space arrival bounds, not possession probability.');

   }else if(r.layer==='passing'){

    var lane=(d.candidates||[]).find(function(x){return x.receiver_player_id===c.player_id;});

    row('Hypothetical ground pass',readable(c.team_id)+' · '+number(d.ball_speed_mps,'m/s')+' assumed ball speed');

    row('Sampled clearance',interval(lane&&lane.clearance_interval_s));row('Receiver readiness',interval(lane&&lane.receiver_readiness_interval_s));row('Context',readable(d.context_flag));

   }else if(r.layer==='relations'){

    row('Lines','Solid: teammates; dashed: opponents. Proximity candidates, not marking assignments.');

    Object.values(d.edges||{}).flat().slice(0,3).forEach(function(x){row(readable(x.edge_type),number(x.distance_m,'m')+' · separation rate '+number(x.closing_rate_mps,'m/s'));});

   }else if(r.layer==='changes'){

    var h=d.horizons&&d.horizons[e.analysisLookback.value+'s'];

    row('Past window',e.analysisLookback.value+' s · '+e.analysisTeam.value);showChanges(h,e.analysisTeam.value,row);

   }else if(r.layer==='forecast'){

    row('Forecast',readable(d.baseline)+' · '+number(d.horizon_s,'s'));row('Dashed path','Experimental predicted positions; observed player stays solid.');row('Endpoint',d.predicted_xy_m.length?d.predicted_xy_m.at(-1).map(function(x){return number(x,'m');}).join(', '):'Unavailable');row('Validation','No local confidence estimate. Saved benchmark provenance remains unverified.');

   }

  }

  opts.redraw();

 }

 function showChanges(h,team,add){

  if(!h){add('Measurements','Unavailable for this past window.');return;}

  // Fields are selected from the actual F contract, never recomputed in the browser.

  var teams=h.matched_team_geometry||h.team_geometry_deltas||h.team_deltas||{};

  var t=teams[team];

  if(!t){add('Past data',readable(h.lookback_status));add('Details','Exact temporal results are available in method details.');e.analysisMethods.textContent+='\n'+JSON.stringify(h,null,2);return;}

  add('Comparable players',String(t.matched_player_count));

  add('Width change',number(t.delta_lateral_width_m,'m'));add('Area change',number(t.delta_convex_hull_area_m2,'m²'));

 }

 var controller=create({onChange:paint,onConflict:opts.onConflict,debounceMs:120});

 function sync(force){

  var base=opts.context(),layer=e.analysisSelect.value;

  e.analysisPlayerField.hidden=!['passing','relations','forecast'].includes(layer);

  e.analysisTeamField.hidden=!['passing','changes'].includes(layer);

  e.analysisLookbackField.hidden=layer!=='changes';e.analysisHorizonField.hidden=layer!=='forecast';e.analysisBaselineField.hidden=layer!=='forecast';

  var players=base.frame&&base.frame.players||{};

  var signature=JSON.stringify([base.frame&&base.frame.match_id,base.frame&&base.frame.snapshot_id,Object.keys(players).filter(function(id){return players[id].observed;})]);

  if(signature!==playerSignature){playerSignature=signature;e.analysisPlayer.textContent='';var blank=doc.createElement('option');blank.value='';blank.textContent='Choose a player';e.analysisPlayer.appendChild(blank);

   Object.keys(players).filter(function(id){return players[id].observed;}).forEach(function(id){var p=players[id],option=doc.createElement('option');option.value=id;option.textContent=readable(p.team_id)+' #'+(p.shirt_number||p.source_label||id);e.analysisPlayer.appendChild(option);});}

  e.analysisPlayer.value=base.player_id||'';

  var player=players[base.player_id];if(layer==='passing'&&player)e.analysisTeam.value=player.team_id;

  lastContext=Object.assign({},base,{layer:layer,team_id:e.analysisTeam.value,lookback:e.analysisLookback.value,horizon_s:e.analysisHorizon.value,baseline:e.analysisBaseline.value});

  controller.update(lastContext,force);

 }

 ['analysisSelect','analysisLookback','analysisHorizon','analysisBaseline'].forEach(function(id){e[id].addEventListener('change',function(){sync();});});

 e.analysisPlayer.addEventListener('change',function(){opts.selectPlayer(e.analysisPlayer.value||null);sync();});

 e.analysisTeam.addEventListener('change',function(){if(e.analysisSelect.value==='passing'){var ps=opts.context().frame.players;var id=Object.keys(ps).find(function(k){return ps[k].observed&&ps[k].team_id===e.analysisTeam.value;});opts.selectPlayer(id||null);}sync();});

 e.analysisRetry.addEventListener('click',function(){sync(true);});

 return {sync:sync,invalidate:controller.invalidate,result:controller.result,status:controller.status};

}

return {create:create,createUI:createUI,matches:matches};

}));

