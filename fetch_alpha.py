"""Optional Alpha Vantage premium historical options collector.

Uses a locally supplied API key. One request per explicitly selected price date.
The vendor API was not contacted when this project was created.
"""
import argparse
import csv
import io
import json
import hashlib
from datetime import datetime, timezone
import os
import time
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlencode
import pandas as pd

from direction_model import read_prices

FIELDS=["date","expiration","strike","type","bid","ask","volume","iv","delta"]
def normalize(raw,date):
    reader=csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames:
        raise ValueError("No CSV fields returned")
    rows=[]
    for row in reader:
        row={k.strip().lower():v for k,v in row.items() if k}
        if "implied_volatility" not in row:
            raise ValueError("Expected full chain CSV with implied_volatility; check API subscription/format.")
        row["iv"]=row["implied_volatility"]
        row["date"]=row.get("date") or date
        if row["date"] != date:
            raise ValueError("Unexpected quote date")
        if not set(FIELDS).issubset(row):
            raise ValueError("Unexpected vendor CSV schema")
        rows.append({k:row[k] for k in FIELDS})
    if not rows:
        raise ValueError("No option chain rows returned")
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prices",required=True)
    p.add_argument("--start",required=True)
    p.add_argument("--end",required=True)
    p.add_argument("--symbol",default="SPY",choices=["SPY"])
    p.add_argument("--raw-dir",help="Offline vendor CSV directory with YYYY-MM-DD.csv files")
    p.add_argument("--out",required=True)
    p.add_argument("--max-days",type=int,default=20,help="Explicitly increase for larger subscriptions.")
    p.add_argument("--sleep",type=float,default=2.,help="Set according to your subscription rate limit.")
    a=p.parse_args()
    if a.max_days<1 or a.sleep<0: p.error("invalid limits")
    key=os.getenv("ALPHAVANTAGE_API_KEY")
    if not key and not a.raw_dir: p.error("Set ALPHAVANTAGE_API_KEY in your environment; never commit keys.")
    prices=read_prices(a.prices)
    days=prices.loc[a.start:a.end].index
    if not len(days): p.error("no sessions in date range")
    if len(days)>a.max_days: p.error(f"{len(days)} requests exceed --max-days {a.max_days}; confirm your data plan before increasing.")
    out=Path(a.out)
    manifest_path=out.with_suffix(out.suffix+".manifest.json")
    if manifest_path.exists(): p.error("manifest already exists; choose a new filename")
    if out.exists(): p.error("output already exists; choose a new filename")
    out.parent.mkdir(parents=True,exist_ok=True)
    rows=[]
    for i,d in enumerate(days):
        date=d.strftime("%Y-%m-%d")
        if a.raw_dir:
            raw=(Path(a.raw_dir)/f"{date}.csv").read_text(encoding="utf-8-sig")
        else:
            query=urlencode(dict(function="HISTORICAL_OPTIONS",symbol=a.symbol,date=date,datatype="csv",apikey=key))
            # Never emit request URLs, response bodies or secrets in errors.
            try:
                with urlopen("https://www.alphavantage.co/query?"+query,timeout=60) as response:
                    raw=response.read().decode("utf-8-sig")
            except Exception as e:
                raise RuntimeError(f"Vendor request failed for {date}: {type(e).__name__}") from None
        rows.extend(normalize(raw,date))
        if not a.raw_dir and i+1<len(days): time.sleep(a.sleep)
    pd.DataFrame(rows,columns=FIELDS).to_csv(out,index=False)
    manifest={"vendor":"Alpha Vantage", "symbol":a.symbol,
              "mode":"offline_csv" if a.raw_dir else "api",
              "processed_at_utc":datetime.now(timezone.utc).isoformat(),
              "sessions":[d.strftime("%Y-%m-%d") for d in days], "rows":len(rows),
              "sha256":hashlib.sha256(out.read_bytes()).hexdigest(),
              "snapshot_time":"unverified", "licensing":"user must verify",
              "price_calendar_sha256":hashlib.sha256(Path(a.prices).read_bytes()).hexdigest()}
    manifest_path.write_text(json.dumps(manifest,indent=2)+"\n")
    print(f"Wrote {len(rows)} rows for {len(days)} dates to {out}")


if __name__=="__main__":
    main()
