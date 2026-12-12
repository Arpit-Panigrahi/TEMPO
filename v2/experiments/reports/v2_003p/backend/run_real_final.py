import json,time
from pathlib import Path
import numpy as np
from fastapi.testclient import TestClient
from v2.api.app import create_app
from v2.data.catalog import MatchStore
out=Path('v2/experiments/reports/v2_003p/backend/final');out.mkdir(exist_ok=False)
store=MatchStore();app=create_app(store);client=TestClient(app);records=[]
for mid in ('metrica_game_1','DFL-MAT-J03WMX'):
 t=time.perf_counter();handle=store.capture(mid);m=handle.match
 print(mid,'loaded',time.perf_counter()-t,flush=True)
 indices={250,next(i for i,k in enumerate(m.keys) if k[0]==2)+250}
 missing=np.flatnonzero(~m.valid[:,-1]);indices.add(int(missing[0]) if len(missing) else 0)
 if m.ball_in_play is not None:
  ix=np.flatnonzero(m.ball_in_play==0)
  if len(ix):indices.add(int(ix[0]))
 if m.ball_z_m is not None:
  ix=np.flatnonzero(m.ball_z_valid & (m.ball_z_m>1))
  if len(ix):indices.add(int(ix[0]))
 speeds=np.linalg.norm(m.velocity[:,:-1],axis=2);bad=np.argwhere(m.velocity_valid[:,:-1] & (speeds>15))
 if len(bad):indices.add(int(bad[0,0]))
 for i in sorted(indices):
  players=[p.player_id for j,p in enumerate(m.players) if m.valid[i,j] and m.velocity_valid[i,j]]
  for layer in ('shape','space','passing','relations','changes','forecast','candidates','benchmark'):
   params={'snapshot_id':handle.snapshot_id,'frame_index':i}
   if players and layer != 'passing':params['player_id']=players[0]
   url=f'/api/v2/matches/{mid}/science/{layer}'
   start=time.perf_counter();r=client.get(url,params=params);cold=(time.perf_counter()-start)*1000
   start=time.perf_counter();warm=client.get(url,params=params);warm_ms=(time.perf_counter()-start)*1000
   record={'match_id':mid,'index':i,'layer':layer,'status':r.status_code,'cold_ms':cold,'warm_ms':warm_ms,'bytes':len(r.content),'response':r.json()}
   records.append(record)
   if layer == 'passing' and r.status_code == 200 and r.json().get('available'):
    candidate=next(c for c in r.json()['data']['candidates'] if c['valid'])
    selected=client.get(url,params={**params,'player_id':candidate['receiver_player_id'],'team_id':candidate['hypothetical_receiving_team']})
    records.append({'match_id':mid,'index':i,'layer':'passing_selected','status':selected.status_code,'response':selected.json()})
   print(mid,i,layer,r.status_code,r.json().get('available'),round(cold,1),flush=True)
 with (out/(mid+'_smoke.json')).open('x') as f:json.dump([x for x in records if x['match_id']==mid],f,allow_nan=False)
with (out/'cache_smoke.json').open('x') as f:json.dump({'entries':len(app.state.science_cache),'bytes':sum(map(len,app.state.science_cache.values()))},f)
