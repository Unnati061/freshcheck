"""Recompute the release tables from preserved responses without making network requests."""
import csv, json, statistics
from pathlib import Path
root=Path(__file__).resolve().parent
def load(name):
    return json.loads((root/(name+'.json')).read_bytes())
def pct(a,b):
    return round(100*a/b,2) if b else None
def stats(rows):
    labeled=[r for r in rows if r['expected']!='Unknown']
    resolved=[r for r in rows if r['observed'] in ('Active','Expired')]
    graded=[r for r in resolved if r['expected']!='Unknown']
    correct=[r for r in graded if r['expected']==r['observed']]
    def count(group,status,key='expected'):
        return sum(r[key]==status for r in group)
    times=[r['duration_ms'] for r in rows if r['duration_ms'] is not None]
    return dict(n=len(rows),known=len(labeled),resolved=len(resolved),correct=len(correct),
        unverified=len(rows)-len(resolved),resolution=pct(len(resolved),len(rows)),
        expired_precision=pct(count(correct,'Expired'),count(graded,'Expired','observed')),
        expired_recall=pct(count(correct,'Expired'),count(labeled,'Expired')),
        active_recall=pct(count(correct,'Active'),count(labeled,'Active')),
        resolved_accuracy=pct(len(correct),len(graded)),end_to_end=pct(len(correct),len(labeled)),
        confirmed_yield=pct(len(correct),len(rows)),
        mean_server_ms=round(statistics.mean(times)) if times else None,
        mean_client_ms=round(statistics.mean(r['client_ms'] for r in rows)),
        median_client_ms=round(statistics.median(r['client_ms'] for r in rows)))
cases=load('labels')
assert len({a['url'] for a in cases})==len(cases)
assert all(sum(a['expected']==s and a['group']=='supported' for a in cases)==15 for s in ['Active','Expired'])
allrows=[]
metrics={}
for target in ['public','local']:
    for phase in ['first','retest','blind']+(['blind-release'] if target=='public' and (root/'public-blind-release.json').exists() else []):
        cases=load('blind' if phase.startswith('blind') else 'labels')
        if phase.startswith('blind'):
            assert not ({a['url'] for a in cases[:30]} & {a['url'] for a in load('labels')})
            assert all(sum(a['expected']==s and a['group']=='supported' for a in cases)==15 for s in ['Active','Expired'])
        name=target+'-'+phase
        results=load(name)
        rows=[]
        for a,b in zip(cases,results,strict=True):
            assert a['url']==b['url']
            rows.append(dict(environment=target,phase=phase,**a,observed=b['status'],method=b['method'],
                reason=b['reason'],observed_evidence=' | '.join(b['evidence']),sent_at=b['sent_at'],
                duration_ms=b['duration_ms'],client_ms=b['client_ms'],final_url=b.get('final_url')))
        allrows.extend(rows)
        metrics[name]={}
        for s in ['supported','restricted','all']+sorted({r['source'] for r in rows}):
            group=[r for r in rows if s in ('all',r['source'],r['group'])]
            metrics[name][s]=stats(group)
        print(name,metrics[name]['supported'])
(root/'metrics.json').write_text(json.dumps(metrics,indent=2))
with (root/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in allrows for k in row)))
    w.writeheader()
    w.writerows(allrows)
