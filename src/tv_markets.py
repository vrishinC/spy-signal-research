"""Read-only options and cross-market studies on archived, identifiable observations."""

import json
from functools import lru_cache
from math import ceil, sqrt
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from . import tv_chart
from .correlation_study import WINDOWS, bootstrap_means
from .market_regimes import regimes
from .providers.base_provider import now, stamp
from .tv_analysis import build_payload
from .tv_data import ET, calendar, normalize

TENORS = ["0DTE", "1–7 DTE", "8–30 DTE", "31+ DTE"]
COLORS = ["#66cfff", "#f8b25f", "#bc98f9", "#71e1bc", "#fa8aa3"]


def _read(path):
    return json.loads(path.read_text())


def _et(t):
    return stamp(t).tz_convert(ET).strftime("%b %d, %Y · %H:%M:%S %Z")


def _plot(fig, title, height=320):
    fig.update_layout(
        title_text=title,
        height=height,
        margin=dict(t=52, l=8, r=12, b=12),
        legend=dict(orientation="h", title=None),
        hovermode="x unified",
    )
    st.plotly_chart(fig, width="stretch", config={"displaylogo": False})


def _export(frame, filename):
    st.download_button(
        "Export CSV",
        frame.to_csv(index=False),
        filename + ".csv",
        "text/csv",
        key=filename,
    )


def _fmt(value, spec=".2f"):
    return format(value, spec) if pd.notna(value) and np.isfinite(value) else "—"


def chain_frame(rows, provider, cutoff):
    """Use snapshots only at or after ingestion. Archive stale books for descriptive use."""
    cutoff = stamp(cutoff)
    out = []
    for r in rows:
        if (
            r.get("kind") != "chain"
            or r.get("provider") != provider
            or r.get("validation") not in {"valid", "unverified book"}
        ):
            continue
        try:
            at = stamp(r["observed"])
            published = stamp(r.get("published") or at)
            ingested = stamp(r.get("ingested") or r["retrieved"])
            available = stamp(r["available"])
            if (
                not at
                <= published
                <= ingested
                <= available
                <= stamp(r["retrieved"])
                <= cutoff
            ):
                continue
            v = r["values"]
            expiry = pd.Timestamp(v["expiration"]).date()
            dte = (expiry - cutoff.tz_convert(ET).date()).days
            strike = float(v["strike"])
            side = v["side"]
            spot = float(v["spot"])
            if (
                dte < 0
                or side not in {"call", "put"}
                or not np.isfinite([strike, spot]).all()
                or min(spot, strike) <= 0
                or v.get("adjusted")
                or v.get("multiplier", 100) != 100
                or not np.isclose(
                    round(strike * 1000), strike * 1000, rtol=0, atol=1e-7
                )
            ):
                continue
            occ = f"SPY{expiry:%y%m%d}{side[0].upper()}{round(strike * 1000):08d}"
            if r["symbol"] != occ:
                continue
            observed = {
                k: float(v[k]) if v.get(k) is not None else np.nan
                for k in ("oi", "volume", "delta", "gamma", "bid", "ask", "iv")
            }
            if any(np.isinf(x) for x in observed.values()) or any(
                observed[k] < 0 for k in ("oi", "volume", "gamma")
            ):
                continue
            if not 0 < observed["iv"] <= 5:
                observed["iv"] = np.nan
            if (
                abs(observed["delta"]) > 1
                or (side == "put" and observed["delta"] > 0)
                or (side == "call" and observed["delta"] < 0)
            ):
                observed["delta"] = np.nan
            bid, ask = observed["bid"], observed["ask"]
            if bid < 0 or ask < bid:
                continue
            spread = (
                ask - bid if 0 < bid <= ask and r["validation"] == "valid" else np.nan
            )
            spot_time = stamp(v["spot_time"]) if v.get("spot_time") else None
            if spot_time is not None and spot_time > cutoff:
                continue
            aligned = (
                spot_time is not None
                and pd.notna(spread)
                and cutoff - at <= pd.Timedelta(seconds=min(120, r.get("ttl") or 120))
                and cutoff - spot_time <= pd.Timedelta(seconds=120)
            )
            out.append(
                dict(
                    contract=occ,
                    expiration=str(expiry),
                    dte=dte,
                    strike=strike,
                    side=side,
                    spot=spot,
                    quote_utc=at.isoformat(),
                    available_utc=available.isoformat(),
                    spot_utc=spot_time.isoformat() if spot_time is not None else None,
                    aligned=aligned,
                    spread=spread,
                    **observed,
                )
            )
        except (ValueError, TypeError, OverflowError, KeyError):
            continue
    d = pd.DataFrame(out)
    if d.empty:
        return d
    d = d[~d.contract.duplicated(keep=False)].copy()
    d["tenor"] = pd.cut(d.dte, [-1, 0, 7, 30, np.inf], labels=TENORS)
    d["delta_shares"] = 100 * d.oi * d.delta
    d["gamma_shares_per_dollar"] = 100 * d.oi * d.gamma
    return d.sort_values(["expiration", "strike", "side"])


def ratio(d, key):
    total = d.groupby("side")[key].sum(min_count=1)
    if d[key].isna().any() or not total.get("call", 0) > 0:
        return np.nan
    return total.get("put", np.nan) / total.call


def expiration_stats(d, cutoff):
    rows = []
    for expiry, x in d.groupby("expiration"):
        spot = x.spot.iloc[0]
        dte = int(x.dte.iloc[0])
        atm = (x.strike - spot).abs().idxmin()
        strike = x.loc[atm, "strike"]
        near = x[x.strike == strike]
        aligned = (
            near.aligned.all()
            and x.spot.nunique() == 1
            and set(near.side) == {"call", "put"}
            and near.iv.notna().all()
        )
        iv = near.iv.mean() if aligned else np.nan
        wing = x[x.aligned]
        skew = (
            wing.loc[(wing.side == "put") & (wing.strike < strike), "iv"].median()
            - wing.loc[(wing.side == "call") & (wing.strike > strike), "iv"].median()
        )
        sched = calendar(expiry, expiry)
        years = (
            0
            if sched.empty
            else (sched.iloc[0].market_close - stamp(cutoff)).total_seconds()
            / (365 * 86400)
        )
        move = spot * iv * sqrt(years) if years > 0 else np.nan
        rows.append(
            dict(
                expiration=expiry,
                dte=dte,
                contracts=len(x),
                oi=x.oi.sum(min_count=len(x)),
                volume=x.volume.sum(min_count=len(x)),
                atm_iv=iv,
                wing_skew=skew if aligned else np.nan,
                move=move,
                spread=x.spread.median(),
            )
        )
    return pd.DataFrame(rows)


def price_basis_verified(frame, rows, cutoff):
    """Require a contemporaneous raw spot check before comparing strikes with chart prices."""
    values = [
        float(r["values"]["unadjusted_close"])
        for r in rows
        if r.get("symbol") == "SPY"
        and r.get("kind") == "equity"
        and r.get("precision") == "session"
        and r.get("session") == "regular"
        and r.get("validation") == "valid"
        and r["values"].get("unadjusted_close") is not None
        and stamp(r["observed"]) == frame.index[-1]
        and stamp(r["observed"])
        <= stamp(r["available"])
        <= stamp(r["retrieved"])
        <= cutoff
    ]
    return bool(values) and np.allclose(values, frame.close.iloc[-1], rtol=0, atol=1e-8)


def options_payload(frame, chain, cutoff, move, show_oi=True):
    """References begin at receipt, even for a chain previously observed before the close."""
    cutoff = stamp(cutoff)
    prefix = frame.loc[(frame.index <= cutoff) & (frame.available <= cutoff)].tail(55)
    payload = build_payload(
        prefix,
        "1D",
        overlays=(),
        panels=("Volume",),
        identity="options-SPY",
        height=390,
        values={},
    )
    start = ceil(cutoff.timestamp())
    expiry = chain.expiration.iloc[0]
    sched = calendar(expiry, expiry)
    if sched.empty:
        return payload
    end = min(stamp(cutoff) + pd.Timedelta(days=1), sched.market_close.iloc[0])
    if int(end.timestamp()) <= start:
        return payload
    levels = []
    if show_oi and chain.oi.notna().all():
        for side, group in chain.groupby("side"):
            if group.oi.max() > 0:
                levels.append(
                    (f"Peak {side} OI", group.loc[group.oi.idxmax(), "strike"])
                )
    if pd.notna(move):
        levels.extend(
            [
                ("Expected high", chain.spot.iloc[0] + move),
                ("Expected low", chain.spot.iloc[0] - move),
            ]
        )
    for i, (label, level) in enumerate(levels):
        payload["lines"].append(
            dict(
                name=label,
                pane="price",
                kind="line",
                color=COLORS[i],
                data=[
                    dict(time=t, value=float(level))
                    for t in (start, int(end.timestamp()))
                ],
            )
        )
    return payload


@lru_cache(maxsize=8)
def _history(path, version):
    f = pd.read_parquet(
        path,
        columns=[
            "options_atm_iv_30",
            "options_put_call_skew_25d",
            "options_iv_term_10_60",
            "options_iv_minus_realized",
        ],
    )
    f.columns = ["ATM IV", "Skew", "Term spread", "IV less realized"]
    return f.reindex(
        calendar(str(f.index.min().date()), str(f.index.max().date())).index
    )


def historical_iv(root, cutoff):
    for p in sorted(
        (root.parents[1] / "runs").glob("spy_optimization_*/features.parquet"),
        reverse=True,
    ):
        spec = p.parent / "frozen_future_specification.json"
        plan = p.parent / "study_plan.json"
        if not spec.is_file() or not plan.is_file():
            continue
        if (
            stamp(_read(spec)["frozen_at_utc"]) <= cutoff
            and _read(plan)["config"]["option_lag_sessions"] == 1
        ):
            data = _history(p, p.stat().st_mtime_ns)
            return data.loc[
                data.index <= cutoff.tz_convert(ET).tz_localize(None).normalize()
            ].copy()
    return pd.DataFrame()


def _iv_panel(history):
    if history.empty:
        st.info(
            "A dated, frozen options history is required to estimate a trailing IV rank."
        )
        return
    iv = history["ATM IV"]
    w = iv.rolling(252)
    rank = (iv - w.min()) / (w.max() - w.min()).replace(0, np.nan)
    pct = w.rank(pct=True)
    st.caption(
        f"Frozen historical features through {iv.index[-1].date()} · One-session lag · 252 consecutive sessions for IV rank and percentile. Vendor publication times are unavailable."
    )
    cols = st.columns(3)
    for c, name, s in zip(
        cols, ["30-day ATM IV", "IV rank", "IV percentile"], [iv, rank, pct]
    ):
        c.metric(name, _fmt(s.iloc[-1], ".1%"))
    levels = pd.DataFrame(
        {"ATM implied": iv, "20-day realized": iv - history["IV less realized"]}
    )
    _plot(
        px.line(
            levels.tail(252),
            color_discrete_sequence=COLORS,
            labels={"value": "Annual volatility", "date": "Feature session"},
        ).update_yaxes(tickformat=".0%"),
        "Implied and realized volatility",
    )
    _plot(
        px.line(
            history[["Skew", "Term spread"]].tail(252),
            color_discrete_sequence=COLORS,
            labels={"value": "IV difference"},
        ).update_yaxes(tickformat=".1%"),
        "25-delta put minus call · Short minus long IV",
    )


def render_options(root):
    root = Path(root)
    archive = sorted((root / "snapshots").glob("*.json"), reverse=True)
    if (root / "latest.json").is_file():
        archive.insert(0, root / "latest.json")
    if not archive:
        st.info(
            "No local options receipts. Collect a market snapshot before inspecting a chain."
        )
        _iv_panel(historical_iv(root, now()))
        return
    files = {p.stem: p for p in archive}

    def label(name):
        if name == "latest":
            return "Latest saved snapshot"
        try:
            return _et(pd.to_datetime(name, format="%Y%m%dT%H%M%S%fZ", utc=True))
        except ValueError:
            return name

    c1, c2 = st.columns([2, 1])
    selected = c1.selectbox(
        "Snapshot · New York", list(files), format_func=label, key="options_snapshot"
    )
    try:
        data = _read(files[selected])
        cutoff = stamp(data["retrieved"])
        if cutoff > now():
            raise ValueError()
        providers = sorted(
            {x["provider"] for x in data["rows"] if x["kind"] == "chain"}, reverse=True
        )
        if not providers:
            st.info("No chain was received in this snapshot. Select another receipt.")
            _iv_panel(historical_iv(root, cutoff))
            return
        provider = c2.selectbox("Source", providers, key="options_source")
        d = chain_frame(data["rows"], provider, cutoff)
    except (OSError, ValueError, KeyError, TypeError):
        st.warning("The chain snapshot is unreadable or has an invalid timestamp.")
        return
    st.caption(
        f"Received {_et(cutoff)} · {cutoff.isoformat()} · Partial SPY chain · Archived market observations only"
    )
    if d.empty:
        st.warning(
            "No unique, unexpired SPY contracts passed timing, strike and quote checks."
        )
        return
    counts = d.tenor.value_counts()
    a, b = st.columns([2, 1])
    tenor = a.radio(
        "Calendar days to expiry",
        TENORS,
        index=next(i for i, x in enumerate(TENORS) if counts[x]),
        format_func=lambda x: f"{x} ({counts[x]})",
        horizontal=True,
    )
    dates = d.loc[d.tenor == tenor, "expiration"].unique()
    st.caption(
        f"{int(d.aligned.sum())} of {len(d)} contracts have positive books and spot timestamps aligned within 120 seconds of receipt."
    )
    if not len(dates):
        st.info(
            "No eligible contracts in this expiry range. Missing contracts are excluded from ratios."
        )
        return
    expiry = b.selectbox("Expiration", dates)
    x = d[d.expiration == expiry]
    stats = expiration_stats(d, cutoff)
    summary = stats.loc[stats.expiration == expiry].iloc[0]
    m = st.columns(4)
    m[0].metric("Put / call volume", _fmt(ratio(x, "volume")))
    m[1].metric("Put / call open interest", _fmt(ratio(x, "oi")))
    m[2].metric("Aligned ATM IV", _fmt(summary.atm_iv, ".2%"))
    m[3].metric(
        "Expected move", f"± ${summary.move:.2f}" if pd.notna(summary.move) else "—"
    )
    if not x.aligned.all():
        st.warning(
            "Stale or unverified quotes are shown for historical context. Only aligned, two-sided ATM quotes qualify for the expected move."
        )
    try:
        bars = normalize(data["rows"], 0, as_of=cutoff, provider=provider)
        if bars.empty:
            st.info("No same-provider SPY daily history was saved with this receipt.")
        else:
            verified = price_basis_verified(bars, data["rows"], cutoff)
            if not verified:
                st.warning(
                    "Strike overlays withheld. The last SPY close could not be matched to an as-traded close."
                )
            show = st.checkbox(
                "Mark peak call and put open interest", True, disabled=not verified
            )
            chart = options_payload(
                bars, x, cutoff, summary.move if verified else np.nan, show and verified
            )
            tv_chart.render(chart, key="tv_option_receipt")
            st.caption(
                "SPY daily candles · Reference lines begin at receipt and extend for display only. Open interest reflects the sampled strikes. It cannot establish dealer positions or support and resistance."
            )
    except (ValueError, TypeError, KeyError):
        st.warning(
            "Price basis or candle validation failed. No strike levels displayed."
        )
    st.caption(
        "Modeled move = quoted spot × mean paired ATM IV × square root of years to the expiry session close. Model estimates are excluded when inputs are incomplete."
    )
    tabs = st.tabs(["Strikes", "Expiry profile", "IV history", "Contract audit"])
    with tabs[0]:
        for key, title in [
            ("oi", "Open interest by strike"),
            ("volume", "Volume by strike"),
        ]:
            chart = x.dropna(subset=[key])
            if not chart.empty:
                _plot(
                    px.bar(
                        chart,
                        x="strike",
                        y=key,
                        color="side",
                        color_discrete_sequence=COLORS,
                        barmode="group",
                        labels={"strike": "Strike ($)", key: "Contracts"},
                    ),
                    title,
                )
        if x.iv.notna().any():
            _plot(
                px.scatter(
                    x,
                    x="strike",
                    y="iv",
                    color="side",
                    color_discrete_sequence=COLORS,
                    hover_data=["quote_utc", "aligned"],
                ).update_yaxes(tickformat=".1%"),
                "Volatility smile · Observed strike samples",
            )
        if x.spread.notna().any():
            _plot(
                px.bar(
                    x,
                    x="strike",
                    y="spread",
                    color="side",
                    color_discrete_sequence=COLORS,
                    barmode="group",
                ),
                "Quoted spread ($) · Archived liquidity",
            )
        else:
            st.info("Verified bid and ask pairs are unavailable.")
        st.caption(
            "Modeled long-holder equivalents assume 100 shares per contract. Gamma is the change in delta shares for a $1 increase in SPY. Missing Greeks or open interest withhold the corresponding total."
        )
        totals = x.groupby("side")[
            ["oi", "volume", "delta_shares", "gamma_shares_per_dollar"]
        ].agg(lambda s: s.sum(min_count=len(s)))
        st.dataframe(totals, width="stretch")
    with tabs[1]:
        _plot(
            px.bar(
                stats,
                x="expiration",
                y="oi",
                color_discrete_sequence=COLORS,
                hover_data=["volume", "contracts"],
            ),
            "Open interest by expiry · All sampled tenors",
        )
        if stats.atm_iv.notna().any():
            _plot(
                px.line(
                    stats,
                    x="expiration",
                    y=["atm_iv", "wing_skew"],
                    markers=True,
                    color_discrete_sequence=COLORS,
                ).update_yaxes(tickformat=".1%"),
                "Aligned term structure · ATM IV and wing put minus call IV",
            )
        else:
            st.info(
                "Term structure withheld because synchronized two-sided ATM inputs are unavailable."
            )
        st.dataframe(stats, hide_index=True, width="stretch")
    with tabs[2]:
        _iv_panel(historical_iv(root, cutoff))
    with tabs[3]:
        st.caption(
            "All timestamps in UTC. Delta and gamma are provider estimates. Bid and ask fields represent saved quotes only."
        )
        st.dataframe(x.dropna(axis=1, how="all"), hide_index=True, width="stretch")
        _export(x, "spy_contracts")


def _manifest_time(path):
    return max(stamp(v["available"]) for v in _read(path)["versions"])


@lru_cache(maxsize=6)
def _prices(files):
    series = {}
    for path, _ in files:
        raw = (
            pd.read_csv(path, usecols=["date", "close"], parse_dates=["date"])
            .set_index("date")
            .close
        )
        if (
            not raw.index.is_unique
            or not raw.index.is_monotonic_increasing
            or not (np.isfinite(raw) & raw.gt(0)).all()
        ):
            raise ValueError("Invalid daily history")
        series[path.stem] = raw
    return pd.DataFrame(series)


def panel(root, cutoff, retrospective=False):
    """Require a received archive by cutoff unless the user requests a retrospective study."""
    cutoff = stamp(cutoff)
    versions = [
        (_manifest_time(p), p)
        for p in (root.parent / "research_context").glob("*/manifest.json")
    ]
    end = now() if retrospective else min(cutoff, now())
    versions = [v for v in versions if v[0] <= end]
    if not versions:
        return pd.DataFrame(), pd.DataFrame(), None
    available, path = max(versions)
    files = tuple((p, p.stat().st_mtime_ns) for p in sorted(path.parent.glob("*.csv")))
    data = _prices(files)
    if "SPY" not in data:
        raise ValueError("Missing reference")
    grid = calendar(str(data.index.min().date()), str(data.index.max().date()))
    data = data.reindex(grid.index[grid.market_close <= cutoff])
    if data.empty:
        return data, data, available
    from .providers.index_history import extract

    for source in sorted(
        (root.parent / "research_indexes").glob("*.json"), reverse=True
    ):
        receipt = _read(source)
        if stamp(receipt["retrieved"]) <= end:
            data["VIX"] = extract(receipt).reindex(data.index)
            break
    changes = data.pct_change(fill_method=None)
    iv = historical_iv(root, end)
    if not iv.empty:
        changes = changes.join(
            iv[["ATM IV", "Skew", "Term spread"]].reindex(changes.index).diff()
        )
    return data, changes, available


def lead_lag(changes, feature, lag):
    """Positive lag pairs feature on t with SPY on t+lag. Clip first, shift second."""
    pair = pd.concat([changes[feature], changes.SPY.shift(-lag)], axis=1).dropna()
    n = len(pair)
    result = dict(lag=lag, pairs=n, correlation=np.nan, low=np.nan, high=np.nan)
    if n < 5 or pair.nunique().min() < 2:
        return result
    x, y = pair.to_numpy().T
    result["correlation"] = float(np.corrcoef(x, y)[0, 1])
    if n >= 84:
        a, b, c, d, e = bootstrap_means(
            np.column_stack([x, y, x * y, x * x, y * y]), block=21, draws=1500
        ).T
        valid = (d > a * a) & (e > b * b)
        if valid.mean() > 0.95:
            samples = (c - a * b)[valid] / np.sqrt(((d - a * a) * (e - b * b))[valid])
            result["low"], result["high"] = np.quantile(samples, [0.025, 0.975])
    return result


def render_correlations(root):
    root = Path(root)
    a, b, c = st.columns([1.5, 1, 1])
    mode = a.radio(
        "Data vintage", ["Received by date", "Retrospective"], horizontal=True
    )
    current = now()
    date = b.date_input(
        "Through · ET",
        value=current.tz_convert(ET).date(),
        max_value=current.tz_convert(ET).date(),
        key="tv_corr_cutoff",
    )
    window = c.selectbox("Rolling sessions", WINDOWS, index=3)
    cutoff = min(
        current,
        pd.Timestamp(date, tz=ET) + pd.DateOffset(days=1) - pd.Timedelta(1, "ns"),
    )
    try:
        data, changes, received = panel(root, cutoff, mode == "Retrospective")
    except (OSError, ValueError, KeyError, TypeError):
        st.warning(
            "A local history failed validation. Review the ETF, VIX and options manifests."
        )
        return
    if data.empty:
        st.info(
            "No matching ETF archive was received by this cutoff. Retrospective mode can examine later imports for historical dates."
        )
        return
    st.caption(
        f"Robinhood ETF archive received {_et(received)} · Last ETF bar {data.index[-1].date()} · {len(data):,} sessions · Missing sessions stay blank."
    )
    if mode == "Retrospective":
        st.warning(
            "Later archive versions may be included. This view cannot establish what was available on the historical date."
        )
    st.caption(
        "Daily split-adjusted price returns and VIX percentage changes. Options use first differences of frozen, one-session-lagged features. VVIX, Treasury yields, dollar index and futures are unavailable in this archive."
    )
    choices = [s for s in changes if s != "SPY" and changes[s].notna().sum() >= 5]
    if not choices:
        st.info("At least five paired returns are needed.")
        return
    selected = st.multiselect(
        "Compare with SPY",
        choices,
        default=[
            x for x in ["QQQ", "IWM", "DIA", "TLT", "VIX", "ATM IV"] if x in choices
        ],
        max_selections=12,
    )
    if not selected:
        st.info("Choose a market series.")
        return
    focus = st.selectbox("Focus series", selected)
    lagged = pd.DataFrame(
        [lead_lag(changes, focus, i) for i in range(-5, 6)]
    ).set_index("lag")
    pair = lagged.loc[0]
    cols = st.columns(4)
    cols[0].metric("Same session", _fmt(pair.correlation, "+.3f"))
    cols[1].metric("Paired sessions", f"{int(pair.pairs):,}")
    cols[2].metric("Next session", _fmt(lagged.loc[1, "correlation"], "+.3f"))
    cols[3].metric(
        "95% interval · next",
        f"{lagged.loc[1, 'low']:+.3f} to {lagged.loc[1, 'high']:+.3f}"
        if pd.notna(lagged.loc[1, "low"])
        else "—",
    )
    rolling = changes[selected].rolling(window).corr(changes.SPY)
    if rolling.notna().any().any():
        _plot(
            px.line(
                rolling,
                color_discrete_sequence=COLORS,
                labels={"value": "Pearson r", "date": "Session"},
            ).update_yaxes(range=[-1, 1]),
            f"{window}-session correlation with SPY · Same session",
            365,
        )
    else:
        st.info("No complete rolling windows at this setting.")
    tabs = st.tabs(
        ["Pairwise map", "Lead and lag", "Relative performance", "Regimes & stability"]
    )
    with tabs[0]:
        subset = changes[["SPY", *selected]]
        heat = subset.corr(min_periods=5)
        counts = subset.notna().astype(int)
        fig = px.imshow(
            heat,
            zmin=-1,
            zmax=1,
            text_auto=".2f",
            color_continuous_scale=["#ec8d57", "#172334", "#36bcd2"],
            aspect="auto",
        )
        fig.update_traces(
            customdata=(counts.T @ counts).to_numpy(),
            hovertemplate="%{x} × %{y}<br>r %{z:.3f} · n %{customdata}<extra></extra>",
        )
        fig.update_layout(
            height=max(390, 40 * len(heat)), margin=dict(l=8, r=8, t=12, b=12)
        )
        st.plotly_chart(fig, width="stretch")
        st.caption(
            "Contemporaneous correlations over all paired dates through the cutoff. Hover for pair counts."
        )
    with tabs[1]:
        graph = lagged.reset_index()
        graph["upper"] = (graph.high - graph.correlation).clip(lower=0)
        graph["lower"] = (graph.correlation - graph.low).clip(lower=0)
        fig = px.bar(
            graph,
            x="lag",
            y="correlation",
            error_y="upper",
            error_y_minus="lower",
            hover_data=["pairs"],
            color_discrete_sequence=COLORS,
        )
        _plot(fig, f"{focus} today versus SPY return at offset (sessions)")
        st.caption(
            "Positive offsets put SPY later. These exploratory relationships do not demonstrate forecast value. Pointwise 95% intervals use 1,500 circular block resamples of 21 matched pairs when n ≥ 84. Pairwise deletion can compress gaps. No multiple-comparison adjustment."
        )
        st.dataframe(lagged, width="stretch")
        _export(lagged.reset_index(), "spy_lag_comparison")
    with tabs[2]:
        assets = [s for s in selected if s in data]
        levels = data[["SPY", *assets]]
        common = levels.dropna()
        if assets and not common.empty:
            normalized = 100 * levels.loc[common.index[0] :] / common.iloc[0]
            _plot(
                px.line(normalized, color_discrete_sequence=COLORS),
                "Indexed prices · 100 at first common close",
            )
            _plot(
                px.line(
                    normalized[assets].div(normalized.SPY, axis=0),
                    color_discrete_sequence=COLORS,
                ),
                "Relative strength versus SPY · 1 at start",
            )
            st.caption(
                "Price change only. VIX tracks an index level and has no assumed investment return."
            )
        else:
            st.info(
                "Choose at least one price or index series with overlapping closes."
            )
    with tabs[3]:
        state = regimes(data.SPY.to_frame("close"))
        groups = {name: changes.loc[state[name] == 1] for name in state}
        splits = {str(year): part for year, part in changes.groupby(changes.index.year)}
        for title, collection in [
            ("Regime on observation day", groups),
            ("Stability by calendar year", splits),
        ]:
            result = pd.DataFrame(
                [
                    dict(
                        group=k,
                        n=int(df[["SPY", focus]].dropna().shape[0]),
                        correlation=df[focus].corr(df.SPY, min_periods=5),
                    )
                    for k, df in collection.items()
                ]
            )
            _plot(
                px.bar(
                    result,
                    x="group",
                    y="correlation",
                    hover_data=["n"],
                    color_discrete_sequence=COLORS,
                ).update_xaxes(type="category"),
                f"{title} · {focus} vs SPY",
            )
        st.caption(
            "Regimes use the trailing 50-session average slope and realized volatility versus its lagged median. Trend and volatility groups overlap."
        )
    _export(rolling.rename_axis("session").reset_index(), "spy_rolling_correlations")
