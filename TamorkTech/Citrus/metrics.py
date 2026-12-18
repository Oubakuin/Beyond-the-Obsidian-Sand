"""Read local usage events only. No prompts or replies are sent to the view."""
import datetime as dt,json,os,pathlib,sqlite3
HOME=pathlib.Path(os.environ.get("CODEX_HOME",str(pathlib.Path.home() / ".codex")))
ROOT=HOME/'sessions'

def parse(path):
    rows=[];limits=[];marks=[]
    model='未知';turn=None;total=None;start=0;window=None;tools=False;answer=None
    with path.open('rb') as f:
        for line in f:
            if not line.endswith(b'\n'):continue
            if not any(x in line[:100] for x in (b'"event_msg"',b'"turn_context"',b'"compacted"')):continue
            try:
                e=json.loads(line); v=e['payload']
                t=int(dt.datetime.fromisoformat(e['timestamp']).timestamp()*1000)
                k=v.get('type',e['type'])
                if k=='task_started':
                    turn=v.get('turn_id');start=len(rows);tools=False;answer=None
                    window=v.get('model_context_window');model='未知'
                elif k=='turn_context':
                    model=v.get('model') or '未知'
                    turn=v.get('turn_id') or turn
                elif k=='compacted':marks.append(t)
                elif k=='item_completed':
                    item=v.get('item') or {}
                    if item.get('type')=='AgentMessage' and item.get('phase')=='final_answer':
                        answer=(v.get('completed_at_ms') or 0)-(v.get('started_at_ms') or 0)
                    elif item.get('type') not in ('UserMessage','Reasoning'):tools=True
                elif k=='token_count':
                    q=v.get('rate_limits') or {}
                    if q.get('limit_id') in (None,'codex'):
                        for key in ('primary','secondary'):
                            x=q.get(key) or {};m=x.get('window_minutes')
                            if m in (300,10080) and x.get('resets_at') and x.get('used_percent') is not None:
                                limits.append([t,m,100-x['used_percent'],x['resets_at']*1000])
                    info=v.get('info') or {};u=info.get('last_token_usage') or {}
                    n=(info.get('total_token_usage') or {}).get('total_tokens')
                    if not u or n is not None and n==total:continue
                    a=u['input_tokens'];o=u['output_tokens'];c=u.get('cached_input_tokens')
                    if not a+o:continue
                    total=n
                    w=info.get('model_context_window') or window
                    # A final message duration only measures visible generation.
                    visible=o-(u.get('reasoning_output_tokens') or 0)
                    speed=round(visible*1000/answer,2) if answer and answer>=2000 and visible>=80 else None
                    rows.append(dict(t=t,m=model,i=a,c=c,o=o,r=u.get('reasoning_output_tokens'),w=w,
                                     u=u.get('total_tokens',a+o),s=speed,l=None,
                                     key=(turn or t,n if n is not None else t,a,c,o)))
                    answer=None
                elif k=='task_complete' and len(rows)>start:
                    wait=v.get('time_to_first_token_ms');duration=v.get('duration_ms')
                    rows[start]['l']=wait
                    if len(rows)==start+1 and not tools and wait is not None and duration and duration-wait>=2000 and rows[start]['o']>=80:
                        rows[start]['s']=round(rows[start]['o']*1000/(duration-wait),2)
                    start=len(rows);answer=None
                elif k=='turn_aborted':start=len(rows);answer=None
            except (ValueError,KeyError,TypeError,AttributeError,OverflowError):continue
    return rows,limits,marks

class Reader:
    def __init__(self):self.cache={}
    def read(self):
        titles={};seen=set();rows=[];limits=set();marks=set();names={};skipped=0
        try:
            db=sqlite3.connect((HOME/'state_5.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.1)
            try:titles=dict(db.execute("select id,coalesce(name,title) from threads"))
            finally:db.close()
        except sqlite3.Error:pass
        paths=sorted(ROOT.glob('*/*/*/rollout-*.jsonl'),key=lambda p:p.name)
        for p in paths:
            try:
                if not p.resolve().is_relative_to(ROOT.resolve()):continue
                stat=p.stat();sig=(stat.st_mtime_ns,stat.st_size)
                if self.cache.get(p,(None,))[0]!=sig:self.cache[p]=(sig,parse(p))
                data,q,comp=self.cache[p][1]
            except OSError:
                skipped+=1;continue
            tid=p.stem[-36:];idx=tid[-12:]
            for row in data:
                if row['key'] in seen:continue
                seen.add(row['key'])
                names[idx]=(titles.get(tid) or '会话 '+tid[-8:])[:48]
                out=dict(row,id=idx);del out['key'];rows.append(out)
            limits.update(map(tuple,q))
            for t in comp:marks.add((t,idx))
        return dict(rows=sorted(rows,key=lambda x:x['t']),limits=sorted(limits),marks=sorted(marks),names=names,skipped=skipped)
