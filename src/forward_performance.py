"""Development-only strategy diagnostics, isolated from prospective issues."""

from dataclasses import replace
import numpy as np
import pandas as pd
import streamlit as st

from .forward_archive import artifacts
from .forward_models import boundaries, weights
from .tv_data import calendar
from .forward_signals import (
    Config,
    HORIZONS,
    Rule,
    equity,
    evaluate_equity,
    transitions,
)
from .forward_options import PLANS
from .tv_ml import records

INITIAL = 10000.0


def validate(data):
    """Reject ambiguous chronology and unknown target definitions."""
    data = data.copy()
    for key in ("bar_end", "entry_utc", "target_end_utc", "training_cutoff_utc"):
        data[key] = pd.to_datetime(data[key], utc=True, format="mixed")
    if (
        data.empty
        or not data.horizon.isin(HORIZONS).all()
        or data.duplicated(["bar_end", "horizon"]).any()
        or not (
            (data.training_cutoff_utc < data.bar_end)
            & (data.bar_end < data.entry_utc)
            & (data.entry_utc <= data.target_end_utc)
        ).all()
        or not (data.bar_end.dt.strftime("%Y-%m-%d") == data.session).all()
        or not data.probability_up.between(0, 1).all()
        or not np.isfinite(
            data[["entry_price", "exit_price", "price", "expected_return"]]
        )
        .all()
        .all()
        or not (data[["entry_price", "exit_price", "price"]] > 0).all().all()
    ):
        raise ValueError("Invalid chronological strategy inputs")
    schedule = calendar(
        str(data.bar_end.min().date()),
        str((data.bar_end.max() + pd.Timedelta(days=14)).date()),
    )
    for row in data.itertuples():
        try:
            window = boundaries(row.bar_end, schedule, row.horizon)
        except KeyError:
            raise ValueError("Origin outside the exchange calendar") from None
        if window != (row.entry_utc, row.target_end_utc):
            raise ValueError("Mismatched target or execution timing")
    return data.sort_values("bar_end")


def classification(d):
    """Equal session weights, 50% threshold, ten fixed probability bins."""
    from sklearn.metrics import average_precision_score

    y = d.outcome.to_numpy()
    p = d.probability_up.to_numpy()
    if not d.outcome.isin([0, 1]).all() or not d.probability_up.between(0, 1).all():
        raise ValueError("Invalid development outcome or probability")
    w = weights(d)
    w = w / w.sum()
    predicted = p >= 0.5
    tp = w[predicted & (y == 1)].sum()
    positives = w[y == 1].sum()
    flagged = w[predicted].sum()
    bins = np.minimum((10 * p).astype(int), 9)
    return dict(
        Horizon=d.horizon.iloc[0],
        Always_up_accuracy=positives,
        Precision=tp / flagged if flagged else None,
        Recall=tp / positives if positives else None,
        F1=2 * tp / (flagged + positives) if flagged + positives else None,
        Average_precision=average_precision_score(y, p, sample_weight=w)
        if d.outcome.nunique() == 2
        else None,
        Calibration_error=np.abs(np.bincount(bins, weights=w * (p - y))).sum(),
    )


def control_return(rows, rule):
    control = 0.0
    next_free = None
    for r in rows:
        if next_free is not None and r["bar_end"] < next_free:
            continue
        if r["entry_utc"] >= r["target_end_utc"]:
            continue
        cap = min(INITIAL * rule.allocation, INITIAL + control)
        qty = min(int(cap / (r[k] * (1 + rule.cost))) for k in ("price", "entry_price"))
        if qty <= 0:
            continue
        control += qty * (
            r["exit_price"] * (1 - rule.cost) - r["entry_price"] * (1 + rule.cost)
        )
        next_free = r["target_end_utc"]
    return 100 * control / INITIAL


def assess(df, rule=Rule()):
    """Single-horizon panel. Each screen is flat. Execution enforces non-overlap."""
    if df.horizon.nunique() != 1:
        raise ValueError("Expected one horizon")
    rows = df.sort_values("bar_end").to_dict("records")
    decisions = [equity(r, rule=rule) for r in rows]
    signals = sum(d["generated"] for d in decisions)
    eligible = sum(
        d["generated"] and r["entry_utc"] < r["target_end_utc"]
        for r, d in zip(rows, decisions)
    )
    trades = evaluate_equity(rows, rule)
    pnl = np.array([x["pnl"] for x in trades])
    gross = np.r_[INITIAL, INITIAL + pnl.cumsum()]
    peaks = np.maximum.accumulate(gross)
    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    sessions = sorted(df.session.unique())
    daily = pd.Series(0.0, index=sessions)
    for x in trades:
        daily.loc[x["session"]] += x["pnl"]
    mean = daily.mean()
    std = daily.std()
    controls = {"Always long %": rows}
    if "ret_1" in df and np.isfinite(df.ret_1).all():
        controls.update(
            {
                "Momentum %": [r for r in rows if r["ret_1"] > 0],
                "Reversal %": [r for r in rows if r["ret_1"] < 0],
            }
        )
    executable = (df.entry_utc < df.target_end_utc).any()
    by_regime = []
    for regime, part in df.groupby("trend_regime", dropna=False):
        entries = set(part.entry_utc)
        filled = [t for t in trades if t["entry"] in entries]
        by_regime.append(
            {
                "Horizon": rows[0]["horizon"],
                "Regime": regime,
                "Sessions": part.session.nunique(),
                "Screens": len(part),
                "Trades": len(filled),
                "Net $": sum(t["pnl"] for t in filled),
            }
        )
    loo = (daily.sum() - daily) / (len(daily) - 1) if len(daily) > 1 else None
    summary = {
        "Horizon": rows[0]["horizon"],
        "Sessions": len(sessions),
        "Screens": len(rows),
        "Signals": signals,
        "Eligible": eligible,
        "Round trips": len(trades),
        "Rejected screens": len(rows) - len(trades),
        "Unfilled signals": signals - len(trades),
        "Wins": len(wins),
        "Losses": len(losses),
        "Win %": 100 * len(wins) / len(trades) if trades else None,
        "Mean win $": wins.mean() if len(wins) else None,
        "Mean loss $": losses.mean() if len(losses) else None,
        "Mean trade $": pnl.mean() if trades else None,
        "Profit factor": wins.sum() / -losses.sum() if len(losses) else None,
        "Closed drawdown %": 100 * (gross / peaks - 1).min(),
        "Net %": 100 * pnl.sum() / INITIAL,
        **{
            key: control_return(panel, rule) if executable else None
            for key, panel in controls.items()
        },
        "Costs $": sum(t["cost"] for t in trades),
        "Peak allocation %": 100
        * max((t["qty"] * t["price"] for t in trades), default=0)
        / INITIAL,
        "Mean daily $": mean,
        "Omit-one low $": loo.min() if loo is not None else None,
        "Omit-one high $": loo.max() if loo is not None else None,
        "Daily mean / SD": mean / std if len(daily) >= 20 and std > 0 else None,
    }
    return summary, by_regime, trades


def transition_summary(rows):
    rows = [r for r in rows if r["scope"] == "Intraday"]
    return {
        "Recorded": len(rows),
        "Defaults": len(transitions(rows)),
        "Two consecutive": len(transitions(rows, Config(persistence=2))),
        "15 min cooldown": len(transitions(rows, Config(cooldown=15))),
        "No hysteresis": len(transitions(rows, Config(hysteresis=0))),
        "60% minimum": len(transitions(rows, Config(confidence=0.6))),
        "30 min expiry": len(transitions(rows, Config(expiration=30))),
    }


@st.cache_data(show_spinner=False, max_entries=4)
def study(path, mtime):
    df = validate(pd.read_csv(path))
    overview, regimes, trades, sensitivity = [], [], [], []
    for h, d in df.groupby("horizon"):
        summary, groups, fills = assess(d)
        overview.append(summary)
        regimes.extend(groups)
        trades.extend([dict(horizon=h, **t) for t in fills])
        for label, rule in [
            ("Base", Rule()),
            ("Double costs", replace(Rule(), cost=0.0006)),
            ("Without trend gate", replace(Rule(), require_trend=False)),
        ]:
            s = summary if label == "Base" else assess(d, rule)[0]
            sensitivity.append(
                {
                    "Horizon": h,
                    "Scenario": label,
                    **{
                        k: s[k]
                        for k in (
                            "Signals",
                            "Round trips",
                            "Costs $",
                            "Net %",
                            "Always long %",
                        )
                    },
                }
            )
    return overview, regimes, trades, sensitivity


def render(root):
    st.subheader("Strategy evaluation · reconstructed research")
    st.caption(
        "Equity only · chronological out-of-sample forecasts · $10,000 per horizon · 20% maximum entry budget. Prospective and paper ledger records stay separate."
    )
    path = artifacts(root) / "oos.csv"
    if path.is_file():
        overview, regimes, trades, sensitivity = study(path, path.stat().st_mtime_ns)
        st.dataframe(pd.DataFrame(overview).round(5), hide_index=True, width="stretch")
        st.caption(
            "Signals count independent flat BUY_SPY screens. Eligible requires a later, pre-maturity entry. Rejections include abstentions, no trade and overlaps. Each executed trade has two simulated fills. Five-minute positions have no executable window."
        )
        st.caption(
            "One-way modeled cost 3 bp. Enter on the following bar close or next session open, exit at maturity. Always long repeats the same non-overlap rules at every available opportunity. Momentum and reversal enter long after positive and negative one-bar returns respectively, including overnight gaps. Cash earns 0%. Drawdown uses closed equity only. Omit-one ranges show mean daily P&L after dropping each origin session, not confidence intervals. Daily mean / SD requires 20 sessions."
        )
        with st.expander("Trade details, regimes and rule sensitivity"):
            st.dataframe(regimes, hide_index=True, width="stretch")
            st.dataframe(sensitivity, hide_index=True, width="stretch")
            if trades:
                st.dataframe(trades, hide_index=True, width="stretch")
            st.caption(
                "All variations are exploratory. Doubling cost also raises the expected-return gate. Session samples overlap across regimes."
            )
    else:
        st.info("No historical forward evaluation bundle installed.")
    with st.expander("Options coverage and recorded marker density"):
        st.dataframe(
            [
                {
                    "Strategy": n,
                    "Status": "No matched point-in-time contract series",
                    "Assignment frequency": "Unavailable",
                }
                for n in PLANS
            ],
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "Original intraday forecasts · number of visible markers under one change at a time. This measures display density only."
        )
        st.dataframe(
            [transition_summary(records(root))], hide_index=True, width="stretch"
        )
