import asyncio,json,subprocess,tempfile,time,urllib.request,base64
from pathlib import Path
import websockets
OUT=Path('docs/audit_screenshots/replay_launch_check');OUT.mkdir(parents=True,exist_ok=True)
proc=subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe','--headless=new','--remote-debugging-port=9338','--user-data-dir='+tempfile.mkdtemp(prefix='tempo_replay_'),'--disable-background-networking','--disable-background-timer-throttling','--disable-renderer-backgrounding','--no-first-run','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
time.sleep(2)
async def main():
 tabs=json.load(urllib.request.urlopen('http://127.0.0.1:9338/json')); seq=0; events=[]
 async with websockets.connect(tabs[0]['webSocketDebuggerUrl'],max_size=20000000) as ws:
  async def call(method,params={}):
   nonlocal seq
   seq+=1; key=seq;await ws.send(json.dumps(dict(id=key,method=method,params=params)))
   while True:
    r=json.loads(await ws.recv())
    if r.get('id')==key:return r.get('result',r)
    events.append(r)
  async def ev(s):return await call('Runtime.evaluate',dict(expression=s,returnByValue=True,awaitPromise=True))
  await call('Network.enable');await call('Network.setCacheDisabled',{'cacheDisabled':True});await call('Runtime.enable');await call('Emulation.setDeviceMetricsOverride',dict(width=1440,height=900,deviceScaleFactor=1,mobile=False))
  for route,name in [('matches','before'),('replay?episode=ep_07_goal_player10&frame=143','after')]:
   await call('Page.navigate',{'url':'http://127.0.0.1:8002/'+route});await asyncio.sleep(5)
   print(name,await ev('document.body.innerText.slice(-1600)'))
   shot=await call('Page.captureScreenshot',{'format':'png'});(OUT/(name+'.png')).write_bytes(base64.b64decode(shot['data']))
  print('STATE',await ev('JSON.stringify({pos:__viewer.state.pos,frame:__viewer.state.frames[__viewer.state.pos],fps:__viewer.state.fps})'))
  results=[]
  for speed in [.5,1,2]:
   await ev(f'__viewer.state.pos=143;__viewer.state.speed={speed};document.getElementById("playBtn").click()');start=time.monotonic();await asyncio.sleep(2);await ev('document.getElementById("playBtn").click()');results.append({'speed':speed,'elapsed':time.monotonic()-start,'state':await ev('__viewer.state.pos')})
  await ev('__viewer.state.pos=143;__viewer.state.speed=1;document.getElementById("playBtn").click()')
  for i in range(8):
   await asyncio.sleep(.25);shot=await call('Page.captureScreenshot',{'format':'png'});(OUT/f'motion-{i}.png').write_bytes(base64.b64decode(shot['data']))
  await ev('document.getElementById("playBtn").click()')
  report={'clocks':results,'requests':[e['params']['request']['url'] for e in events if e.get('method')=='Network.requestWillBeSent'],'errors':[e for e in events if e.get('method')=='Runtime.exceptionThrown']};(OUT/'audit.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
asyncio.run(main());proc.terminate()


