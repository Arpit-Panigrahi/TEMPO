import os,sys,json,pathlib,hashlib,time,subprocess,stat
R=pathlib.Path.cwd().resolve(); E=R/'v3/rton/acceptance/final_037_v2/run1'
T=R/'v2/experiments/reports/v2_001b/rton_final_037_v2_regression'
os.environ.update(PYTHONDONTWRITEBYTECODE='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',GIT_OPTIONAL_LOCKS='0')
def save(n,d):
 with (E/n).open('x',encoding='utf8') as f:json.dump(d,f,indent=2)
def read(p):return json.loads((R/p).read_text(encoding='utf8'))
def run(n,args):
 t=time.monotonic();p=subprocess.run(args,capture_output=True,text=True,encoding='utf8',errors='replace');save(n,dict(command=args,exit=p.returncode,seconds=time.monotonic()-t,stdout=p.stdout,stderr=p.stderr));return p

def safe(p):
 if not p.resolve().is_relative_to(R):return False
 return all(not q.exists() or not (q.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) for q in [p,*p.parents])
assert safe(E) and safe(T) and not T.exists()
assert T.parent.resolve()==(R/'v2/experiments/reports/v2_001b').resolve()
head=run('head-pre.json',['git','rev-parse','HEAD']).stdout.strip();assert head=='45337adf42b6a40a453b9628059c8e3caf78fc55'
run('status-pre.json',['git','status','--porcelain=v1','--untracked-files=all'])
prior=read('v3/rton/acceptance/final_036_v2/inventory.json');groups=prior['expected'];assert len(groups['historical'])==5451 and not prior['conflicts']
records=[]
manifest_paths=['v3/rton/'+x for x in ['integration/evidence_034/final-manifest.json','baselines/MANIFEST_034.json','quality_gate/MANIFEST_033.json','kinematics/MANIFEST_033.json','acceptance/MANIFEST_034.json']]
for s in manifest_paths:
 d=read(s)
 for row in (d if isinstance(d,list) else d.get('files', [dict(path=k,post_sha256=v) for k,v in d.get('owned_files_post_sha256',{}).items()])):
  records.append(dict(manifest=s,path=row['path'].replace('\\','/'),expected=row.get('post_sha256',row.get('post'))))
normalized=read('v3/rton/acceptance/final_035_engineering/manifest-comparison-normalized.json')
save('latest-manifest-records.json',dict(raw_records=records,prior_normalized_records=normalized,raw_count=len(records),normalized_count=len(normalized),unique_normalized=len(groups['latest'])))
paths=set().union(*(set(g) for g in groups.values()))|set(manifest_paths)
for top in ['v2/api','v2/data','v2/contracts','v2/features','v2/research','v2/tests','v2/web',*[f'v3/rton/{x}' for x in ['physics','engine','integration','kinematics','quality_gate','baselines','oracle']]]:
 for p in (R/top).rglob('*'):
  if p.is_file() and p.suffix in ['.py','.js','.html','.css','.json','.md'] and '__pycache__' not in p.parts:paths.add(p.relative_to(R).as_posix())
paths.update(['v3/rton/acceptance/final_036_v2/inventory.json','v3/rton/acceptance/preflight_baseline_hashes.json','v3/rton/acceptance/final_035_math/candidate_report.json','v2/experiments/reports/v2_003p/preflight_20261203T060921064512Z.json',*['v2/experiments/reports/v2_003p_r1/run1/'+x for x in ['preservation_post_600s.json','final_freeze.json','prior_backend_inventory_check.json']]])
priority={x['path'] for x in read('v3/rton/acceptance/final_036_v2/post.json')['skipped']}
def snapshot(name):
 t=time.monotonic();used=0;hashes={};skips=[]
 for s in sorted(paths,key=lambda s:(not(s in priority or s.startswith('v3/rton/')),s)):
  p=R/s
  if '.env' in p.name.lower() or 'secret' in s.lower():skips.append(dict(path=s,reason='secret excluded'));continue
  if not safe(p):skips.append(dict(path=s,reason='unsafe canonical/reparse path'));continue
  if not p.is_file():skips.append(dict(path=s,reason='missing'));continue
  size=p.stat().st_size
  if used+size>2*1024**3 or time.monotonic()-t>300:skips.append(dict(path=s,size=size,reason='2GiB or 5 minute pass budget'));continue
  h=hashlib.sha256();complete=True
  with p.open('rb') as f:
   while True:
    if time.monotonic()-t>300 or used>=2*1024**3:complete=False;break
    chunk=f.read(min(1024**2,2*1024**3-used))
    if not chunk:break
    h.update(chunk);used+=len(chunk)
  if complete:hashes[s]=h.hexdigest()
  else:skips.append(dict(path=s,size=size,reason='stream budget exhausted'))
 result=dict(hashes=hashes,skipped=skips,bytes_read=used,seconds=time.monotonic()-t)
 save(name,result);print(name,len(hashes),len(skips),used,flush=True);return result

def metadata():
 result={}
 for root,dirs,files in os.walk(R,followlinks=False):
  dirs[:]=[d for d in dirs if d not in ['.git','node_modules'] and not (pathlib.Path(root)/d).is_junction() and not (pathlib.Path(root)/d).is_symlink()]
  for n in files:
   p=pathlib.Path(root)/n;s=p.relative_to(R).as_posix()
   if '.env' in n.lower() or 'secret' in s.lower():continue
   st=p.lstat();result[s]=[st.st_size,st.st_mtime_ns]
 return result
save('path-safety.json',dict(target=str(T),canonical=str(T.resolve()),absent=True,no_reparse_ancestors=True,allowlisted_ticket='v2_001b'))
pre=snapshot('pre.json');meta_pre=metadata();save('metadata-pre.json',meta_pre)
assert not T.exists() and safe(T)
result=run('v2-regression.json',[sys.executable,'-B','-m','pytest','v2/tests','-vv','-p','no:cacheprovider','--basetemp='+str(T),'--junitxml='+str(E/'v2-results.xml')])
print('pytest exit',result.returncode,flush=True)
meta_post=metadata();save('metadata-post.json',meta_post);post=snapshot('post.json')
run('head-post.json',['git','rev-parse','HEAD']);run('status-post.json',['git','status','--porcelain=v1','--untracked-files=all'])
checks={}
for name,g in groups.items():
 checks[name]={phase:dict(entries=len(g),matched=sum(snap['hashes'].get(p)==h for p,h in g.items()),mismatch=[dict(path=p,expected=h,actual=snap['hashes'][p]) for p,h in g.items() if p in snap['hashes'] and snap['hashes'][p]!=h],skipped=[p for p in g if p not in snap['hashes']]) for phase,snap in [('pre',pre),('post',post)]}
delta=dict(added=sorted(set(meta_post)-set(meta_pre)),removed=sorted(set(meta_pre)-set(meta_post)),modified=sorted(p for p in meta_pre.keys()&meta_post.keys() if meta_pre[p]!=meta_post[p]))
save('metadata-delta.json',delta)
save('summary.json',dict(groups=checks,drift=[p for p,h in pre['hashes'].items() if p in post['hashes'] and post['hashes'][p]!=h],post_unverified=[p for p in pre['hashes'] if p not in post['hashes']],pre_count=len(pre['hashes']),post_count=len(post['hashes']),test_exit=result.returncode))
print('DONE',flush=True)
