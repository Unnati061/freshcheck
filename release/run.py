"""Run a live comparison using one listing per request. No submissions or raw page storage."""
from pathlib import Path
from datetime import datetime, timezone
import json, sys, time, httpx

root=Path(__file__).resolve().parent
targets={'local':'http://127.0.0.1:8000','public':'https://freshcheck-jobs.lucenteucalyptus128.chatgpt.site'}
def run(env,name):
    cases=json.loads((root/('blind.json' if name.startswith('blind') else 'labels.json')).read_bytes())
    path=root/f'{env}-{name}.json'
    if path.exists():
        raise SystemExit('Choose a new run name. Existing results are preserved.')
    rows=[]
    with httpx.Client(timeout=70,trust_env=False) as client:
        for item in cases:
            url=item['url']
            t=time.perf_counter()
            stamp=datetime.now(timezone.utc).isoformat()
            try:
                resp=client.post(targets[env]+'/api/validate',json={'urls':[url],'refresh':True})
                resp.raise_for_status()
                row,=resp.json()
                if row['url']!=url or row.get('cached') or row.get('simulated'):
                    raise ValueError('Unexpected cached, simulated or mismatched result')
                row['api_status']=resp.status_code
            except Exception as exc:
                row=dict(url=url,status='Unverified',method='API error',reason=str(exc),duration_ms=None,evidence=[])
            row.update(client_ms=round(1000*(time.perf_counter()-t)),sent_at=stamp)
            rows.append(row)
            path.write_text(json.dumps(rows,indent=2),encoding='utf8')
            print(env,len(rows),row['status'],row['client_ms'],flush=True)
            if item['source']=='Lever':
                time.sleep(1.1)
            else:
                time.sleep(.35)
if __name__=='__main__':
    run(*sys.argv[1:])
