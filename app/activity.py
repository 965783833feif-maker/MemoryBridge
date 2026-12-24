"""Local aggregates only. No prompts, query strings, paths or record identifiers."""
import os
import json
import stat
from datetime import datetime, timedelta, timezone
from settings import valid_client

READS=('brief','search','registry')
WRITES=('automatic','requested','unspecified','preview')
RESULTS={'active','pending','history','duplicate','support','blocked','failed',
         'skipped_hypothetical','skipped_inference','skipped_advice'}

def summary(root,days=7,*,now=None):
    if type(days)!=int or not 1<=days<=90:
        raise ValueError('统计窗口为 1 至 90 天')
    now=now or datetime.now(timezone.utc)
    start=now-timedelta(days=days)
    report=dict(days=days,since=start.isoformat(),until=now.isoformat(),
                clients={},ignored=0,unscoped=0,automatic_calls=0,log='ok',
                notice='非空仅表示返回结果。无法从调用日志计算漏记率和真实准确率。')
    try:
        flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
        with os.fdopen(os.open(root/'audit-events.jsonl',flags),'rb') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise OSError()
            # Bound latency even on a large or malformed audit file.
            if f.seek(0,2)>8*1024**2:
                f.seek(-8*1024**2,2)
                f.readline()
                report['log']='partial'
            else:f.seek(0)
            for line in f:
                try:
                    entry=json.loads(line)
                    if not isinstance(entry,dict):raise ValueError()
                    at=datetime.fromisoformat(entry['at'])
                    if not start<=at<=now:continue
                    if entry.get('scope','personal')!='personal':continue
                    client=entry['source']
                    op=entry['trigger']
                    if not valid_client(client) or op not in READS+WRITES:continue
                    counts=entry['counts']
                    allowed=RESULTS if op in WRITES else {'hit','empty','failed'}
                    if (not isinstance(counts,dict) or not counts or not set(counts)<=allowed
                            or any(type(x)!=int or not 1<=x<=50 for x in counts.values())):
                        raise ValueError()
                except (ValueError,TypeError,KeyError,RecursionError,OverflowError):
                    report['ignored']+=1
                    continue
                if 'scope' not in entry:report['unscoped']+=1
                group=report['clients'].setdefault(client,{})
                bucket=group.setdefault(op,dict(calls=0))
                bucket['calls']+=1
                if op=='automatic':report['automatic_calls']+=1
                for key,count in counts.items():bucket[key]=bucket.get(key,0)+count
    except FileNotFoundError:report['log']='missing'
    except OSError:report['log']='unavailable'
    if report['log']!='ok' or report['ignored']:
        report['coverage']='incomplete'
    elif not report['clients']:report['coverage']='no_events'
    elif not report['automatic_calls']:report['coverage']='no_automatic_calls'
    else:report['coverage']='automatic_calls_observed'
    return report
