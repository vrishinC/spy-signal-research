"""Read-only NexusTrade market-data bridge using Codex-managed OAuth.

No credential extraction, model turn, paid screen, portfolio or order method.
"""
import atexit
import csv
import io
import json
import queue
import re
import shutil
import subprocess
import threading
import time

import numpy as np
import pandas as pd


class LiveDataError(RuntimeError):
    pass


class MarketDataClient:
    ALLOWED = {'get_intraday_prices', 'get_price_history'}

    def __init__(self, project_root, timeout=45):
        self.root = str(project_root); self.timeout = timeout
        self.lock = threading.RLock(); self.process = None; self.messages = None
        self.next_id = 0; self.thread_id = None
        atexit.register(self.close)

    def close(self):
        with self.lock:
            process = self.process; self.process = None; self.thread_id = None
            if process is not None and process.poll() is None:
                process.terminate()
                try: process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait(timeout=3)

    def _rpc(self, method, params):
        self.next_id += 1; number = self.next_id
        self.process.stdin.write(json.dumps({'id':number,'method':method,'params':params})+'\n')
        self.process.stdin.flush(); deadline = time.monotonic()+self.timeout
        while True:
            remaining = deadline-time.monotonic()
            if remaining <= 0: raise LiveDataError('NexusTrade request timed out; the last cached data is retained.')
            try: message = self.messages.get(timeout=remaining)
            except queue.Empty: raise LiveDataError('NexusTrade request timed out; the last cached data is retained.')
            if message is None: raise LiveDataError('The NexusTrade connection closed. Refresh to reconnect.')
            if message.get('id') == number:
                if 'error' in message:
                    raise LiveDataError('NexusTrade access failed. Check the Codex connection; if needed run codex mcp login nexustrade.')
                return message['result']
            if 'id' in message and 'method' in message:
                raise LiveDataError('NexusTrade requires an interactive approval. Complete it in Codex before refreshing.')

    def _start(self, config=()):
        executable = shutil.which('codex')
        if not executable: raise LiveDataError('Codex CLI is unavailable on the dashboard server PATH.')
        self.messages = queue.Queue()
        self.process = subprocess.Popen([executable,*config,'app-server'],cwd=self.root,stdin=subprocess.PIPE,
             stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,bufsize=1)
        stream = self.process.stdout; messages = self.messages
        def read_output():
            try:
                for line in stream:
                    try: messages.put(json.loads(line))
                    except json.JSONDecodeError: continue
            finally: messages.put(None)
        threading.Thread(target=read_output,daemon=True,name='spy-market-data-reader').start()
        self._rpc('initialize',{'clientInfo':{'name':'spy-live-dashboard','version':'1.0'},
                  'capabilities':{'experimentalApi':True}})
        self.process.stdin.write(json.dumps({'method':'initialized','params':{}})+'\n');self.process.stdin.flush()
        self.thread_id = self._rpc('thread/start',{'cwd':self.root,'ephemeral':True})['thread']['id']

    def call(self, tool, arguments):
        if tool not in self.ALLOWED: raise LiveDataError('Only read-only SPY price tools are enabled.')
        if arguments.get('symbols') != ['SPY']:
            raise LiveDataError('This live feed is restricted to SPY.')
        with self.lock:
            try:
                if self.process is None or self.process.poll() is not None: self._start()
                result = self._rpc('mcpServer/tool/call',{'threadId':self.thread_id,
                                  'server':'nexustrade','tool':tool,'arguments':arguments})
                if result.get('isError'): raise LiveDataError('NexusTrade returned a market-data error. Cached data is retained.')
                return result
            except LiveDataError:
                self.close(); raise
            except (OSError, KeyError, ValueError):
                self.close(); raise LiveDataError('The market-data connection could not be read. Check Codex/NexusTrade authentication.')


def structured_result(result, marker):
    if result.get('isError'): raise LiveDataError('Market-data request failed.')
    structured = result.get('structuredContent')
    if isinstance(structured,dict) and structured.get(marker): return structured
    for block in result.get('content',[]):
        if block.get('type') != 'text': continue
        for match in re.finditer(r'```json\s*(.*?)```',block.get('text',''),re.S):
            try: value = json.loads(match[1])
            except json.JSONDecodeError: continue
            if isinstance(value,dict) and value.get(marker): return value
    raise LiveDataError('NexusTrade response format changed; live parsing is paused.')


def parse_intraday(result, now):
    value = structured_result(result,'getIntradayPrices')
    instruments = [x for x in value.get('instruments',[]) if x.get('symbol')=='SPY' and x.get('kind')=='stock']
    if len(instruments)!=1 or value.get('notFetched'):
        raise LiveDataError('SPY was not returned by the live source.')
    item = instruments[0]; last = item.get('last') or {}
    try:
        last_at = pd.Timestamp(last['at']); price = float(last['price'])
        if last_at.tzinfo is None: raise ValueError()
        bars = pd.DataFrame(item['series'])
        if bars.empty or not {'time','close'}.issubset(bars): raise ValueError()
        times = pd.to_datetime(bars.time,utc=True,errors='raise')
        closes = pd.to_numeric(bars.close,errors='raise')
        if (times.isna().any() or times.duplicated().any() or not times.is_monotonic_increasing
                or not np.isfinite(closes).all() or (closes<=0).any()
                or not np.isfinite(price) or price<=0 or last_at>now+pd.Timedelta(minutes=1)
                or (times>now+pd.Timedelta(minutes=1)).any()): raise ValueError()
    except (ValueError, KeyError, TypeError):
        raise LiveDataError('Invalid or future-dated SPY live bars were rejected.')
    # This endpoint provides sampled closes, not OHLC. Preserve them as a line series.
    return dict(last_price=price,last_at=last_at.tz_convert('UTC').isoformat(),
                last_session=last.get('session'),previous_close=item.get('previousClose'),
                change_pct=item.get('changePct'),interval=value.get('seriesInterval','unknown'),
                requested_interval=value.get('requestedInterval'),
                market_clock=value.get('marketClock',{}),notes=value.get('notes',[]),
                bars=[dict(time=t.isoformat(),close=float(c)) for t,c in zip(times,closes)],
                fetched_at=now.isoformat(),includes_extended_hours=bool(value.get('includeExtendedHours')))


def parse_daily(result):
    if result.get('isError'): raise LiveDataError('Daily market-data request failed.')
    text='\n'.join(c.get('text','') for c in result.get('content',[]) if c.get('type')=='text')
    page=re.search(r'page\s+(\d+)/(\d+)',text)
    if not page or tuple(map(int,page.groups()))!=(1,1):
        raise LiveDataError('Daily price response is incomplete or paginated; refresh the historical base first.')
    header='date,open,high,low,close,volume,unadjusted_close'
    lines=text.splitlines()
    if '## SPY (stock/ETF)' not in text or lines.count(header)!=1:
        raise LiveDataError('Daily SPY source schema changed.')
    rows=[]
    for line in lines[lines.index(header)+1:]:
        if not line.strip() or line.startswith('#'): break
        rows.append(line)
    values=list(csv.DictReader(io.StringIO(header+'\n'+'\n'.join(rows))))
    if not values: raise LiveDataError('No daily SPY observations were returned.')
    return pd.DataFrame(values)
