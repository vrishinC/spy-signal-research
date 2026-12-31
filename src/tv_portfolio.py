"""Read-only, receipt-time views of the simulated SPY portfolios."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from .paper import INITIAL, PaperBook, stamp, metrics
from .tv_data import ET, bars
from .tv_analysis import build_payload
from .tv_chart import render

LABELS = {
    "prior": "Historical prior",
    "technical": "Technical",
    "options": "Options-informed",
    "combined": "Combined",
    "buy_hold": "Buy and hold",
    "cash": "Cash",
}
COLORS = ["#43dfc9", "#85b8ff", "#ffc671"]


def ledger(root, as_of=None):
    """Return the same committed prefix for the journal, positions and curves."""
    path = Path(root) / "paper.sqlite"
    if not path.is_file():
        return []
    cutoff = stamp(as_of) if as_of is not None else pd.Timestamp.now(tz="UTC")
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = []
        for raw, states, changes in db.execute(
            "SELECT quote,states,events FROM ticks ORDER BY rowid"
        ):
            tick = json.loads(raw)
            when = stamp(tick["available"])
            if when > cutoff:
                break
            if stamp(tick["at"]) > when or (
                rows and when < stamp(rows[-1][0]["available"])
            ):
                raise ValueError("Invalid paper receipt chronology")
            rows.append((tick, json.loads(states), json.loads(changes)))
        return rows


def journal_rows(ticks, strategy=None):
    for tick, _, changes in ticks:
        for i, event in enumerate(changes):
            if strategy is not None and event["strategy"] != strategy:
                continue
            yield dict(
                event,
                available=tick["available"],
                at=tick["at"],
                source=tick["source"],
                sequence=i,
            )


def markers(ticks, strategy):
    result = []
    for row in journal_rows(ticks, strategy):
        status = row["status"]
        side = row.get("side", "")
        kind = "decision" if status == "queued" else "abstain"
        name = f"{status.title()} {side.lower()}".strip()
        detail = f"{row['available']} · {row['source']} · {LABELS[strategy]}"
        if status == "filled":
            kind = "buy" if side == "BUY" else "sell"
            name = "Entry" if kind == "buy" else "Position closed"
            detail += f" · {row['shares']} SPY @ ${row['price']:.4f} · cost ${row['cost']:.4f}"
            if row["pnl"] is not None:
                detail += f" · net ${row['pnl']:+.4f}"
        elif row.get("reason"):
            detail += " · " + row["reason"]
        else:
            detail += f" · {row['shares']} SPY"
        result.append(
            dict(
                id=f"paper:{strategy}:{row['at']}:{row['sequence']}",
                time=stamp(row["available"]).timestamp(),
                kind=kind,
                name="Sim · " + name,
                detail=detail,
            )
        )
    return result


def trade_events(root, as_of=None, strategy="prior"):
    return markers(ledger(root, as_of), strategy)


def summarize(ticks, strategy):
    """Compute only from the supplied prefix, including the last available mark."""
    if not ticks:
        return {}
    s = ticks[-1][1][strategy]
    days = {}
    exposures = []
    for tick, states, _ in ticks:
        days[stamp(tick["at"]).tz_convert(ET).date()] = states[strategy]["equity"]
        exposures.append(states[strategy]["exposure"])
    profits = [
        e["pnl"] for e in journal_rows(ticks, strategy) if e.get("pnl") is not None
    ]
    summary = metrics(s, profits, days, exposures)
    summary.update(
        s,
        daily=s["equity"] - ([INITIAL, *days.values()][-2]),
        pnl=s["equity"] - INITIAL,
        average_cost=s["basis"] / s["position"] if s["position"] else None,
    )
    return summary


def _money(x):
    return "—" if x is None else f"${x:,.2f}"


def _figure(fig, key, percent=False):
    fig.update_layout(
        height=285,
        margin=dict(l=0, r=8, t=12, b=8),
        legend=dict(orientation="h", title="", y=1.12),
        hovermode="x unified",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_yaxes(title="", tickformat=".2%" if percent else "$,.2f")
    fig.update_xaxes(title="")
    st.plotly_chart(fig, key=key, width="stretch")


def _load(root):
    try:
        ticks = ledger(root)
        if not ticks:
            st.info(
                "No saved paper marks. The portfolio remains unobserved until the simulator logs an eligible tick."
            )
            return []
        book = PaperBook(Path(root) / "paper.sqlite", readonly=True)
        book.reconcile()
        cfg = book.limits
        q = ticks[-1][0]
        source = (
            "Assumed 1¢ spread" if q["source"] == "candle_proxy" else "Quote replay"
        )
        st.caption(
            f"SIMULATED  ·  {source}  ·  Last mark {stamp(q['available']).tz_convert(ET):%b %d, %Y %H:%M:%S %Z}  ·  Ledger reconciled"
        )
        with st.expander("Execution and risk limits"):
            st.write(
                f"Each sleeve starts with {_money(INITIAL)}. Orders wait for the next eligible tick "
                f"with a minimum lag of {cfg.delay_seconds}s. Adverse slippage is {cfg.slippage_bps:g} bp "
                f"and fees are ${cfg.fee:g} per share per side. Positions mark to bid. "
                f"Exposure cap {cfg.exposure:.1%} · Drawdown halt {cfg.drawdown:.1%} · Loss halt {_money(cfg.loss)}. "
                "The book has no per-position stops or profit targets. Risk exits still need a later eligible tick."
            )
        return ticks
    except (sqlite3.Error, KeyError, ValueError, ArithmeticError, OSError, TypeError):
        st.error(
            "Paper history could not be reconciled. Check the ledger before using these results."
        )
        return []


def render_portfolio(root):
    ticks = _load(root)
    if not ticks:
        return
    strategy = st.selectbox(
        "Paper strategy",
        list(LABELS),
        format_func=LABELS.get,
        key="tv_portfolio_strategy",
    )
    s = summarize(ticks, strategy)
    if strategy in ("prior", "technical", "options", "combined") and not s["signals"]:
        st.info(
            "No signals were supplied to this sleeve. An idle balance gives no evidence of strategy performance."
        )
    if s["halted"] or s["outstanding_exit"]:
        st.warning(
            "The sleeve is halted or awaiting an exit. Open exposure remains subject to market movement."
        )
    cols = st.columns(4)
    cols[0].metric("Portfolio equity", _money(s["equity"]), f"{s['total_return']:+.2%}")
    cols[1].metric("Available cash", _money(s["cash"]))
    cols[2].metric("Daily P&L", _money(s["daily"]))
    cols[3].metric("Maximum drawdown", f"{s['max_drawdown']:.3%}")
    st.caption(
        f"Start {_money(INITIAL)}  ·  Cumulative P&L {_money(s['pnl'])}  ·  Net realized {_money(s['realized'])}  ·  Unrealized {_money(s['unrealized'])}  ·  Costs ${s['costs']:.4f}"
    )
    st.caption(
        f"Position {s['position']} SPY  ·  Average cost incl. fees {_money(s['average_cost'])}  ·  Exposure {s['exposure']:.2%}  ·  Pending {s['pending']['side'] if s['pending'] else 'none'}"
    )
    names = list(dict.fromkeys([strategy, "buy_hold", "prior"]))
    series = pd.DataFrame(
        [
            dict(
                Time=stamp(q["available"]).tz_convert(ET).tz_localize(None),
                Strategy=LABELS[k],
                Equity=states[k]["equity"],
                Drawdown=states[k]["drawdown"],
                Costs=states[k]["costs"],
            )
            for q, states, _ in ticks
            for k in names
        ]
    )
    tab, trade, performance = st.tabs(
        ["Equity & risk", "Execution chart", "Trade statistics"]
    )
    with tab:
        st.caption(
            "All times Eastern · Each curve uses the same recorded ticks. Buy and hold uses one configured lot."
        )
        for section in [("Equity", "Drawdown"), ("Daily P&L", "Costs")]:
            for col, value in zip(st.columns(2), section):
                with col:
                    st.markdown(
                        "**"
                        + (
                            "Cumulative transaction costs"
                            if value == "Costs"
                            else value
                        )
                        + "**"
                    )
                    if value == "Daily P&L":
                        d = (
                            series.assign(Date=series.Time.dt.date)
                            .groupby(["Strategy", "Date"], as_index=False)
                            .last()
                        )
                        d[value] = d.Equity - d.groupby("Strategy").Equity.shift(
                            fill_value=INITIAL
                        )
                        fig = px.bar(
                            d,
                            x="Date",
                            y=value,
                            color="Strategy",
                            barmode="group",
                            color_discrete_sequence=COLORS,
                        )
                    else:
                        fig = px.line(
                            series,
                            x="Time",
                            y=value,
                            color="Strategy",
                            markers=len(ticks) < 3,
                            color_discrete_sequence=COLORS,
                        )
                    _figure(fig, "tv_book_" + value, value == "Drawdown")
    with trade:
        f = bars(Path(root))
        first = stamp(ticks[0][0]["at"])
        last = stamp(ticks[-1][0]["available"])
        f = f.loc[first:last]
        if not f.empty:
            payload = build_payload(
                f, identity="portfolio-" + strategy, overlays=(), panels=("Volume",)
            )
            payload["events"] += markers(ticks, strategy)
            render(payload, key="paper_execution")
            st.caption(
                "Historical SPY context includes later data receipts. Decisions and fills are anchored at their recorded availability. Use Recorded replay for point-in-time views."
            )
        else:
            st.info("No archived five-minute bars overlap the ledger.")
    with performance:
        data = []
        for k in LABELS:
            v = summarize(ticks, k)
            data.append(
                dict(
                    Strategy=LABELS[k],
                    Equity=_money(v["equity"]),
                    Trades=v["trades"],
                    **{
                        "Win rate": "—"
                        if v["win_rate"] is None
                        else f"{v['win_rate']:.1%}",
                        "Avg win": _money(v["average_win"]),
                        "Avg loss": _money(v["average_loss"]),
                        "Profit factor": v["profit_factor"],
                        "Sharpe": v["sharpe"],
                    },
                )
            )
        st.dataframe(data, hide_index=True, width="stretch")
        st.caption(
            "Empty metrics lack qualifying observations. Sharpe requires at least 252 marked sessions."
        )
        pnl = [
            e["pnl"] for e in journal_rows(ticks, strategy) if e.get("pnl") is not None
        ]
        if pnl:
            st.markdown("**Closed trades by net P&L**")
            fig = px.histogram(
                x=pnl, labels={"x": "Net P&L ($)"}, color_discrete_sequence=COLORS
            )
            fig.update_layout(height=245, yaxis_title="Trades", margin=dict(t=8, b=4))
            st.plotly_chart(fig, key="tv_pnl_distribution", width="stretch")
        else:
            st.info("No closed trades in the selected sleeve.")


def render_journal(root):
    ticks = _load(root)
    if not ticks:
        return
    events = list(journal_rows(ticks))
    if not events:
        st.info("No recorded paper decisions or fills.")
        return
    left, right = st.columns(2)
    strategies = left.multiselect(
        "Strategy",
        list(LABELS),
        format_func=LABELS.get,
        placeholder="All strategies",
        key="tv_trades_strategy",
    )
    statuses = right.multiselect(
        "Event",
        sorted({e["status"] for e in events}),
        placeholder="All events",
        key="tv_trades_event",
    )
    records = []
    for row in reversed(events):
        if (strategies and row["strategy"] not in strategies) or (
            statuses and row["status"] not in statuses
        ):
            continue
        records.append(
            {
                "Available ET": stamp(row["available"])
                .tz_convert(ET)
                .strftime("%Y-%m-%d %H:%M:%S %Z"),
                "Strategy": LABELS[row["strategy"]],
                "Event": row["status"],
                "Side": row.get("side"),
                "Shares": row.get("shares"),
                "Fill ($)": row.get("price"),
                "Net P&L ($)": row.get("pnl"),
                "Costs ($)": row.get("cost"),
                "Cash ($)": row.get("cash"),
                "Reason": row.get("reason"),
                "Available UTC": row["available"],
                "Bar UTC": row["at"],
                "Submitted UTC": row.get("submitted"),
                "Source": row["source"],
            }
        )
    if not records:
        st.info("No matching events.")
        return
    frame = pd.DataFrame(records)
    st.dataframe(
        frame,
        hide_index=True,
        width="stretch",
        column_config={
            k: st.column_config.NumberColumn(format="$%.4f")
            for k in ["Fill ($)", "Net P&L ($)", "Costs ($)"]
        },
    )
    st.download_button(
        "Download filtered journal",
        frame.to_csv(index=False),
        "simulated-spy-journal.csv",
        "text/csv",
    )
