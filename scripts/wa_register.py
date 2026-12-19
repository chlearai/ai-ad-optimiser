"""Publish an approved local report set to InsightDesk. No report data leaves the PC."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import time

from wa_delivery import validate, require


def register(path,account_name):
    import psycopg2
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from backend.routes.whatsapp_scheduler import Delivery
    from sqlalchemy.schema import CreateTable
    from sqlalchemy.dialects import postgresql
    job=json.loads(path.read_text(encoding='utf-8-sig'))
    files=validate(job)
    domain=os.environ['RAILWAY_PUBLIC_DOMAIN']
    require(domain.endswith('.up.railway.app') and '/' not in domain,'Invalid host')
    identity=[job['account'],job['jid'],sorted(f['sha256'] for f in job['files'])]
    ident=hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    key_hash=hashlib.sha256(job['key'].encode()).hexdigest()
    fixed=bool(job.get('fixed'))
    ddl=str(CreateTable(Delivery.__table__,if_not_exists=True).compile(dialect=postgresql.dialect()))
    with psycopg2.connect(os.environ['DATABASE_URL'],sslmode='require',connect_timeout=15) as db:
        with db.cursor() as cur:
            cur.execute('SELECT name FROM accounts WHERE id=%s',(job['account'],))
            require(cur.fetchone()==(account_name,), 'Account mismatch')
            cur.execute(ddl)
            cur.execute('ALTER TABLE insightdesk_wa_delivery ENABLE ROW LEVEL SECURITY')
            cur.execute("""INSERT INTO insightdesk_wa_delivery
                (id,account_id,destination,attachments,key_hash,fixed,state,due,sent,updated)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,0,%s) ON CONFLICT(id) DO NOTHING""",
                (ident,job['account'],job['group'],json.dumps([p.name for p in files]),
                 key_hash,fixed,'scheduled' if fixed else 'ready',job.get('fixed'),int(time.time())))
            cur.execute('SELECT key_hash,state FROM insightdesk_wa_delivery WHERE id=%s',(ident,))
            saved,state=cur.fetchone()
            require(saved==key_hash,'Already registered under another key')
    job['endpoint']=f'https://{domain}/api/wa-scheduler/{ident}/sender'
    tmp=path.with_suffix('.new')
    tmp.write_text(json.dumps(job,indent=2),encoding='utf8')
    tmp.replace(path)
    print('Registered',account_name,state,len(files),'attachments')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('manifest',type=Path)
    parser.add_argument('account_name')
    parser.add_argument('--account',type=int)
    parser.add_argument('--jid')
    parser.add_argument('--group')
    parser.add_argument('--files',nargs='+',type=Path)
    args=parser.parse_args()
    path=args.manifest.resolve()
    if args.files:
        require(args.group and args.jid and args.account,'Missing recipient or account')
        require(not path.with_suffix('.log').exists(),'Use a new manifest name')
        job=dict(account=args.account,group=args.group,jid=args.jid,key=secrets.token_urlsafe(32),
                 files=[dict(path=p.resolve().as_posix(),sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                        for p in args.files])
        validate(job)
        with path.open('x',encoding='utf8') as f:
            json.dump(job,f,indent=2)
    register(path,args.account_name)
