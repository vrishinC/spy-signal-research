"""Read-only MCP capability discovery. No portfolio, order or billable tool calls.

OAuth held by Codex is not copied into this program. NEXUSTRADE_API_KEY is an
optional separately authorized credential. Never serialize headers or tokens.
"""
import argparse
import importlib.metadata
import inspect
import json
import os
from pathlib import Path
import requests

URL='https://nexustrade.io/api/mcp'


def sdk_capabilities():
    import nexustrade as nt
    client=nt.NexusTradeClient
    names=[n for n in dir(client) if not n.startswith('_')]
    return {'sdk_version':importlib.metadata.version('nexustrade'),
            'lake_interface_present':hasattr(nt,'lake'),
            'client_methods':{n:str(inspect.signature(getattr(client,n))) for n in names if callable(getattr(client,n)) and any(term in n for term in ['backtest','portfolio','indicator','screen','market','auth'])},
            'api_key_present':bool(os.getenv('NEXUSTRADE_API_KEY')),
            'session_mcp_tools':'Not exposed to this Codex conversation',
            'account_permissions':'Not verified; saved OAuth login does not prove dataset entitlement'}


def decode(response):
    if 'text/event-stream' in response.headers.get('Content-Type',''):
        for line in response.text.splitlines():
            if line.startswith('data: '):
                value=json.loads(line[6:])
                if 'result' in value or 'error' in value: return value
        raise ValueError('No MCP response event')
    return response.json()


def discover_remote():
    headers={'Accept':'application/json, text/event-stream','Content-Type':'application/json'}
    key=os.getenv('NEXUSTRADE_API_KEY')
    if key: headers['Authorization']='Bearer '+key
    def rpc(method,params,number):
        r=requests.post(URL,headers=headers,json={'jsonrpc':'2.0','id':number,'method':method,'params':params},timeout=25)
        if r.status_code!=200: return {'http_status':r.status_code,'status':'not_verified'}
        session=r.headers.get('Mcp-Session-Id')
        if session: headers['Mcp-Session-Id']=session
        return decode(r)
    initialized=rpc('initialize',{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'quant-research-discovery','version':'1'}},1)
    if 'result' not in initialized: return {'initialize':initialized}
    requests.post(URL,headers=headers,json={'jsonrpc':'2.0','method':'notifications/initialized'},timeout=25)
    tools=[]; cursor=None
    for number in range(2,22):
        listing=rpc('tools/list',{'cursor':cursor} if cursor else {},number)
        if 'result' not in listing: return {'initialize':initialized,'listing_error':listing}
        tools.extend(listing['result'].get('tools',[]))
        cursor=listing['result'].get('nextCursor')
        if not cursor: break
    return {'initialize':initialized,'tools':tools,'pagination_complete':not bool(cursor),
            'note':'Schemas only; no tool calls submitted. Costs, entitlements, dataset coverage and signal import require verification.'}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--out',default='reports/nexus_capabilities.json'); p.add_argument('--remote',action='store_true'); a=p.parse_args()
    result=sdk_capabilities()
    if a.remote:
        try: result['remote']=discover_remote()
        except Exception as exc: result['remote']={'status':'blocked','exception_type':type(exc).__name__}
    path=Path(a.out); path.parent.mkdir(parents=True,exist_ok=True); path.write_text(json.dumps(result,indent=2)+'\n')
    print(f'Wrote capability report to {path}; no portfolio or trading operations performed.')

if __name__=='__main__': main()
