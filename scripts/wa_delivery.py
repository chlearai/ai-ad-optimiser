"""One local WhatsApp bridge, isolated approved bundles. No LLM or cloud file upload."""
import argparse, datetime as dt, hashlib, json, os, pathlib, re, sqlite3, subprocess, sys
import urllib.request, zipfile

Path = pathlib.Path
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
BRIDGE = Path.home()/'Downloads/Clients/Shekhar_AI_Agents/tools/whatsapp-mcp/whatsapp-bridge'
SEND = 'http://127.0.0.1:8080/api/send'

def clock():
    return int(dt.datetime.now(IST).timestamp())

def require(ok, why):
    if not ok:
        raise ValueError(why)

def check_bridge(job):
    db = (BRIDGE/'store/messages.db').as_uri()+'?mode=ro'
    with sqlite3.connect(db, uri=True) as conn:
        rows = conn.execute('SELECT name FROM chats WHERE jid=?', (job['jid'],)).fetchall()
    require(rows == [(job['group'],)], 'Group mismatch')
    cmd = '(Get-Process -Id (Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8080 -State Listen -ErrorAction Stop).OwningProcess).Path'
    exe = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    path = subprocess.check_output([str(exe),'-NoProfile','-NonInteractive','-Command',cmd],text=True,timeout=25).strip()
    require(Path(path)==BRIDGE/'whatsapp-bridge.exe', 'Unexpected bridge')

def validate(job):
    require(re.fullmatch(r'[0-9-]+@g\.us', job['jid']) and job['group'], 'Invalid group')
    paths = []
    for item in job['files']:
        p = Path(item['path'])
        require(p.is_absolute() and p.resolve()==p and p.suffix.lower() in ('.png','.xlsx'), 'Unexpected file')
        require(hashlib.sha256(p.read_bytes()).hexdigest()==item['sha256'], 'File changed')
        if p.suffix.lower()=='.xlsx':
            with zipfile.ZipFile(p) as x:
                require('xl/workbook.xml' in x.namelist() and not x.testzip(), 'Invalid workbook')
        else:
            require(p.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'), 'Invalid image')
        paths.append(p)
    require(paths and len(set(paths))==len(paths), 'Empty or duplicate attachment')
    check_bridge(job)
    return paths

def post(url, data, key=None):
    headers = {'Content-Type':'application/json'}
    if key:
        headers['X-Delivery-Key']=key
    req = urllib.request.Request(url,json.dumps(data).encode(),headers)
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args): return None
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=60 if url==SEND else 10) as res:
        return json.load(res)

def sync(job, state, count):
    require(re.fullmatch(r'https://[A-Za-z0-9-]+\.up\.railway\.app/api/wa-scheduler/[a-f0-9]{64}/sender',job['endpoint']), 'Invalid scheduler host')
    return post(job['endpoint'],{'state':state,'count':count},job['key'])

def run(file,check=False):
    job=json.loads(file.read_text(encoding='utf-8-sig'))
    journal=file.with_suffix('.log')
    ack=file.with_suffix('.ack')
    if check:
        print('Verified',len(validate(job)),'files and group. No sends.')
        return
    state='waiting'
    count=0
    if ack.exists(): return
    if journal.exists():
        last=json.loads(journal.read_text().splitlines()[-1])
        if job.get('endpoint'):
            sync(job,last['state'],last['count'])
            ack.touch()
        return
    if job.get('fixed'):
        due=job['fixed']
    else:
        response=sync(job,'waiting',0)
        if response['state'] in ('cancelled','sent','expired','review'):
            ack.touch()
            return
        if response['state']!='scheduled': return
        due=response['due']
    if clock()<due: return
    def record(status):
        with journal.open('a') as f:
            f.write(json.dumps(dict(at=clock(),state=status,count=count))+'\n')
            f.flush()
            os.fsync(f.fileno())
    if clock()>=due+300:
        state='expired'
    else:
        if not job.get('fixed') and sync(job,'claim',0)['state']!='claimed': return
        state='sending'
    try:
        journal.touch(exist_ok=False)
    except FileExistsError:
        return
    record(state)
    if state=='sending':
        try:
            paths=validate(job)
            require(due<=clock()<due+300,'Outside delivery window')
            for path,item in zip(paths,job['files']):
                require(clock()<due+300,'Window ended')
                require(hashlib.sha256(path.read_bytes()).hexdigest()==item['sha256'],'File changed')
                result=post(SEND,{'recipient':job['jid'],'media_path':path.as_posix()})
                require(result.get('success') is True,'Bridge rejected attachment')
                count+=1
                record('sending' if count<len(paths) else 'sent')
            state='sent'
        except Exception:
            record('review')
            if job.get('endpoint'): sync(job,'review',count)
            raise
    if job.get('endpoint'):
        sync(job,state,count)
        ack.touch()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('manifest',type=Path)
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    run(args.manifest,args.check)
