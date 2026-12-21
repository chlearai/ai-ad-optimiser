import hashlib,json
from pathlib import Path
import os
BASE=Path(os.environ['DSU_WORK'])
BOOK=BASE/'dsu-audio-decisions.json'
def signature(r):
    fields={k:r.get(k) for k in ('ref','stage','created','program','source','callStatus','events','submitted')}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,ensure_ascii=True).encode()).hexdigest()

def assess(leads,review,folder):
    decisions=json.loads(BOOK.read_text(encoding='utf8')) if BOOK.exists() else {}
    flagged={x['index'] for x in review}
    junk={i for i,r in enumerate(leads) if r['stage'].strip().lower()=='junk'}
    pending=[]
    verified={}
    for i in sorted(flagged|junk):
        r=leads[i]
        key=signature(r)
        v=decisions.get(key,[])
        valid=['Confirmed','Clarification','Exclude'] if i in flagged else ['Junk only']
        if (len(v)<4 or v[0] not in valid or any(not isinstance(s,str) or not s.strip() for s in v)
            or (i in junk and (len(v)!=6 or v[4] not in ['Supported','Partial','Unverified']))):
            pending.append(dict(ref=r['ref'],key=key,flagged=i in flagged,junk=i in junk))
        else: verified[i]=v
    (folder/'review-queue.json').write_text(json.dumps(pending,indent=2),encoding='utf8')
    print('Audio review queue',len(pending),'of',len(flagged|junk),'unique records')
    if pending: raise RuntimeError('Review required before publishing')
    return verified,junk
