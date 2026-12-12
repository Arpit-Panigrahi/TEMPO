import os,sys,json,hashlib,pathlib,subprocess,time,importlib.util
R=pathlib.Path.cwd(); E=R/'v3/rton/acceptance/final_035_engineering'
os.environ.update(PYTHONDONTWRITEBYTECODE='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',RTON_RUN_CANDIDATE_PARITY='0',GIT_OPTIONAL_LOCKS='0')
def save(n,d): (E/n).write_text(json.dumps(d,indent=2),encoding='utf8')
def run(n,args):
 t=time.monotonic(); p=subprocess.run(args,capture_output=True,text=True); save(n+'.json',dict(command=args,exit=p.returncode,seconds=time.monotonic()-t,stdout=p.stdout,stderr=p.stderr)); return p
run('head-pre',['git','rev-parse','HEAD']);run('status-pre',['git','status','--porcelain=v1','--untracked-files=all'])
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
 return h.hexdigest()
base=json.loads((R/'v3/rton/acceptance/preflight_baseline_hashes.json').read_text())
expected=dict(base['protected_hashes']); expected.update(base['oracle_hashes'])
reports={}
for rel in ['integration/evidence_034/final-manifest.json','baselines/MANIFEST_034.json','quality_gate/MANIFEST_033.json','kinematics/MANIFEST_033.json','acceptance/MANIFEST_034.json']:
 p=R/'v3/rton'/rel; d=json.loads(p.read_text()); reports[rel]=d
 def walk(x):
  if isinstance(x,list):
   for y in x:walk(y)
  if isinstance(x,dict):
   if 'path' in x and ('post' in x or 'post_sha256' in x):expected[x['path']]=x.get('post_sha256',x.get('post'))
   for k,v in x.items():
    if isinstance(v,str) and len(v)==64 and ('/' in k or '\\' in k): expected[k]=v
    elif isinstance(v,(dict,list)):walk(v)
 walk(d)
save('latest-manifests-read.json',reports)
paths=set(expected)
for top in ['v2','v3/rton']:
 for p in (R/top).rglob('*'):
  s=p.relative_to(R).as_posix()
  if p.is_file() and '/final_035_' not in s and '__pycache__' not in s and p.suffix in ['.py','.json','.md','.ini','.js','.html','.css']:paths.add(s)
paths={s for s in paths if '.env' not in pathlib.Path(s).name.lower() and 'secret' not in s.lower()}
def snapshot():
 hashes={}; skipped=[]
 for s in sorted(paths):
  p=R/s
  if not p.exists():continue
  if p.stat().st_size>20*1024*1024:skipped.append(dict(path=s,size=p.stat().st_size,reason='bounded 20MiB per-file policy; no large content processing'));continue
  hashes[s]=sha(p)
 return hashes,skipped
pre,skips=snapshot();save('pre-hashes.json',pre);save('large-skips.json',skips+base['v2_003p_r1_manifest_check']['skipped_large'])
save('manifest-comparison.json',[dict(path=s,expected=h,actual=pre.get(s),match=pre.get(s)==h) for s,h in expected.items()])
save('coverage.json',{n:importlib.util.find_spec(n) is not None for n in ['coverage','pytest_cov']})
files=[str(p.relative_to(R)) for name in ['physics','engine','integration','quality_gate','kinematics','baselines','oracle','acceptance'] for p in sorted((R/'v3/rton'/name).glob('test*.py'))]
run('v3-combined',[sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider','--noconftest','-o','addopts=','--basetemp='+str(E/'tmp-v3')]+files)
run('v2-regression',[sys.executable,'-B','-m','pytest','v2/tests','-q','-p','no:cacheprovider','--basetemp='+str(E/'tmp-v2')])
run('preservation-gate',[sys.executable,'-B','-m','v3.rton.acceptance.run_acceptance','--check-preservation','--oracle-only'])
post,_=snapshot();save('post-hashes.json',post);save('drift.json',[s for s,h in pre.items() if post.get(s)!=h]);run('head-post',['git','rev-parse','HEAD']);run('status-post',['git','status','--porcelain=v1','--untracked-files=all'])
print('finished')
