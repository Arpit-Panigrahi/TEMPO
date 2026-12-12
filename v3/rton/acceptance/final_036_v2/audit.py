import pathlib,json,hashlib,time,subprocess,os
R=pathlib.Path.cwd(); E=R/'v3/rton/acceptance/final_036_v2'
def save(n,x): (E/n).write_text(json.dumps(x,indent=2),encoding='utf8')
def read(s): return json.loads((R/s).read_text())
def norm(s): return s.replace('\\','/')
def digest(h): return h.get('sha256') if isinstance(h,dict) else h
head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip();assert head=='45337adf42b6a40a453b9628059c8e3caf78fc55'
a='v2/experiments/reports/v2_003p/preflight_20261203T060921064512Z.json'; b='v2/experiments/reports/v2_003p_r1/run1/'
hist={norm(k):digest(v) for k,v in read(a)['hashes'].items()}; counts={'preflight':len(hist)}; overrides=[]
for group,v in read(b+'preservation_post_600s.json').items():
 if isinstance(v,dict):
  for p,h in v.get('changed',{}).items():
   p=norm(p);overrides.append(dict(path=p,group=group,previous=hist.get(p),before=h['before'],after=h['after']));hist[p]=h['after']
freeze=read(b+'final_freeze.json')['hashes']; prior=read(b+'prior_backend_inventory_check.json');counts.update(freeze=len(freeze),prior=len(prior))
conflicts=[]
for p,h in prior.items():
 p=norm(p);h=h['expected']
 if p in hist and hist[p]!=h:conflicts.append(dict(path=p,left=hist[p],right=h))
 else:hist[p]=h
for p,h in freeze.items():hist[norm(p)]=h
base=read('v3/rton/acceptance/preflight_baseline_hashes.json'); groups={'historical':hist,'oracle':{norm(k):digest(v) for k,v in base['oracle_hashes'].items()},'protected':{norm(k):digest(v) for k,v in base['protected_hashes'].items()},'latest':{norm(x['path']):x['expected'] for x in read('v3/rton/acceptance/final_035_engineering/manifest-comparison-normalized.json')}}
# Prior normalized evidence is explicit; its originating manifests are also frozen by this check.
for p in ['integration/evidence_034/final-manifest.json','baselines/MANIFEST_034.json','quality_gate/MANIFEST_033.json','kinematics/MANIFEST_033.json','acceptance/MANIFEST_034.json']:read('v3/rton/'+p)
paths=set().union(*(set(g) for g in groups.values())); start=time.monotonic();used=0
large={norm(x['path']) for x in base['v2_003p_r1_manifest_check']['skipped_large']}
def snap():
 global used
 result={};skips=[]
 for s in sorted(paths):
  p=R/s
  if '.env' in p.name.lower() or 'secret' in s.lower():skips.append(dict(path=s,reason='secret exclusion'));continue
  if not p.exists():skips.append(dict(path=s,reason='missing'));continue
  size=p.stat().st_size
  if not p.resolve().is_relative_to(R) or any(q.is_symlink() or q.is_junction() for q in [p,*p.parents]):skips.append(dict(path=s,size=size,reason='link escape risk'));continue
  if used+size>2*1024**3 or time.monotonic()-start>300:skips.append(dict(path=s,size=size,reason='total 2GiB / 5 minute budget'));continue
  h=hashlib.sha256()
  with p.open('rb') as f:
   for chunk in iter(lambda:f.read(1024**2),b''):h.update(chunk);used+=len(chunk)
  result[s]=h.hexdigest()
 return result,skips
pre,skips=snap();save('pre.json',dict(hashes=pre,skipped=skips));save('inventory.json',dict(counts=counts,unique=len(hist),overrides=overrides,conflicts=conflicts,expected=groups))
target=R/'v2/experiments/reports/v2_001b/rton_final_036_v2_regression'; safe=not target.exists() and target.resolve().is_relative_to((R/'v2/experiments/reports/v2_001b').resolve()) and not any(q.is_symlink() or q.is_junction() for q in target.parents)
save('regression.json',dict(status='BLOCKED',reason='Full suite explicitly creates new synthetic disk caches (test_web_v2.py:797, test_api_v2.py:155); no new caches instruction forbids execution without scope clarification.',command=['python','-B','-m','pytest','v2/tests','-q','-p','no:cacheprovider','--basetemp='+str(target)],exit=None,output_path_safe_and_absent=safe,target=str(target),previous_failed_tests=['test_idsse_oracle_detects_corruptions_and_cli_exits','test_cli_integrity_failure_nonzero'],collected=False))
post,postskips=snap();save('post.json',dict(hashes=post,skipped=postskips));results={name:dict(entries=len(g),matched=sum(pre.get(p)==h for p,h in g.items()),mismatch=[p for p,h in g.items() if p in pre and pre[p]!=h],skipped=[p for p in g if p not in pre]) for name,g in groups.items()}
save('summary.json',dict(head_before=head,head_after=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),results=results,post_verified=len(post),post_skipped=postskips,drift=[p for p in post if post[p]!=pre.get(p)],bytes_read=used,seconds=time.monotonic()-start,large_files={p:dict(pre_verified=p in pre,post_verified=p in post) for p in large}))
print(json.dumps(results));print('post',len(post),'skips',len(postskips),'bytes',used)
