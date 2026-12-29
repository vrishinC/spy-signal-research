"""Export one bounded historical SPY dataset via Codex-managed NexusTrade OAuth.
No credentials are read, copied or logged. No model turn is started.
"""
import csv
import hashlib
import io
import json
import re
import select
import subprocess
import time
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'data/nexustrade/spy_options_prices_2021_2026'
START='2021-01-01';END='2026-12-23'
p=subprocess.Popen(['codex','app-server'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                   stderr=subprocess.DEVNULL,text=True,bufsize=1)
def rpc(number,method,params,timeout=55):
    p.stdin.write(json.dumps({'id':number,'method':method,'params':params})+'\n');p.stdin.flush()
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if not select.select([p.stdout],[],[],max(0,deadline-time.monotonic()))[0]:break
        line=p.stdout.readline()
        if not line:break
        msg=json.loads(line)
        if msg.get('id')==number:
            if 'error' in msg:raise RuntimeError(msg['error'])
            return msg['result']
        if 'id' in msg and 'method' in msg:
            raise RuntimeError('Interactive approval required; stopped without answering')
    raise TimeoutError('NexusTrade export request timed out')
try:
    if OUT.exists():raise FileExistsError('Choose a fresh raw export directory')
    rpc(1,'initialize',{'clientInfo':{'name':'spy-research-data-reader','version':'1.0'},
                        'capabilities':{'experimentalApi':True}})
    p.stdin.write(json.dumps({'method':'initialized','params':{}})+'\n');p.stdin.flush()
    thread=rpc(2,'thread/start',{'cwd':str(ROOT),'ephemeral':True})['thread']['id']
    rows=[];total_pages=None
    OUT.mkdir(parents=True)
    for page in range(1,21):
        args={'symbols':['SPY'],'start_date':START,'end_date':END,'page':page,'page_size':5000}
        result=rpc(10+page,'mcpServer/tool/call',{'threadId':thread,'server':'nexustrade',
                    'tool':'get_price_history','arguments':args})
        (OUT/f'page_{page:03d}.json').write_text(json.dumps(result,indent=2)+'\n')
        if result.get('isError'):raise RuntimeError('Historical-price tool returned an error; inspect raw receipt')
        text='\n'.join(c.get('text','') for c in result.get('content',[]) if c.get('type')=='text')
        match=re.search(r'page\s+(\d+)/(\d+)',text)
        if not match or int(match[1])!=page:raise ValueError('Unverified pagination format')
        if total_pages is None:total_pages=int(match[2])
        if total_pages!=int(match[2]):raise ValueError('Pagination changed during export')
        if '## SPY (stock/ETF)' not in text:raise ValueError('Expected one SPY equity section')
        lines=text.splitlines(); header='date,open,high,low,close,volume,unadjusted_close'
        if lines.count(header)!=1:raise ValueError('Expected one documented stock OHLCV header')
        body=[]
        for line in lines[lines.index(header)+1:]:
            if not line.strip() or line.startswith('#'):break
            body.append(line)
        batch=list(csv.DictReader(io.StringIO(header+'\n'+'\n'.join(body))))
        if not batch:raise ValueError('Empty price page')
        rows.extend(batch)
        if page==total_pages:break
    else:raise ValueError('Export exceeded bounded 20-page limit')
    path=OUT/'prices.csv'
    with path.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=header.split(','));writer.writeheader();writer.writerows(rows)
    from src.data_loader import load_prices
    data=load_prices(path,calendar='NYSE',start=START,end=END)
    if data.index.min().strftime('%Y-%m-%d')!=rows[0]['date'] or not data.index.is_monotonic_increasing:
        raise ValueError('Unexpected data ordering')
    manifest={'symbol':'SPY','source':'NexusTrade MCP get_price_history',
       'authentication':'Codex-managed OAuth; no extracted credentials',
       'retrieved_at_utc':datetime.now(timezone.utc).isoformat(),
       'requested_start':START,'requested_end':END,'rows':len(data),'pages':total_pages,
       'source_price_basis':'Tool documents split-adjusted OHLCV; unadjusted_close is as-traded close',
       'distributions':'Not dividend-total-return adjusted; benchmark excludes cash distributions',
       'source_revisions':'Historical vendor revisions are not vintage-controlled; not a point-in-time data archive',
       'underlying_vendor':'Not identified in tool response',
       'calendar_audit':data.attrs['calendar_audit'],
       'csv_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
       'receipts':{r.name:hashlib.sha256(r.read_bytes()).hexdigest() for r in OUT.glob('page_*.json')},
       'tool_arguments':{'symbols':['SPY'],'start_date':START,'end_date':END,'page_size':5000},
       'job_policy':'Only zero-LLM-cost get_price_history read; no screen/portfolio/order/optimization calls'}
    (OUT/'provenance.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({'status':'validated','rows':len(data),'start':str(data.index.min().date()),
                     'end':str(data.index.max().date()),'pages':total_pages,'prices':str(path)},indent=2))
finally:
    p.terminate()
    try:p.wait(timeout=5)
    except subprocess.TimeoutExpired:p.kill()
