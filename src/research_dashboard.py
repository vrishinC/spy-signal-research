import json
import os

import pandas as pd
import streamlit as st

from .providers.base_provider import fresh, now, stamp
from .research_forecast import DATA, history

from . import monitor_dashboard as views

RESEARCH = {
    "Overview": lambda root, report: views.overview(root, report),
    "Forecast Monitor": lambda root, report: views.predictions(root),
    "Price & Patterns": lambda root, report: views.market_chart(report),
    "Model Comparison": lambda root, report: views.candidates(),
    "Cross-market Correlations": lambda root, report: views.correlations(),
    "Paper Risk": lambda root, report: views.paper(root),
    "Research Library": lambda root, report: views.library(root),
    "System & Alerts": lambda root, report: views.health(root, report),
}
PAGES = [
    *RESEARCH,
    "Experiments",
    "Market Monitor",
    "Options Market",
    "Research Forecasts",
    "Prediction History",
    "Simulated Portfolio",
    "Data Quality",
]


def navigation(experiment=False):
    if not experiment:
        terminal = bool(os.getenv("OPTIONSSIGNAL_MANAGED") or (DATA/"bar_receipts").is_dir() or st.query_params.get("terminal")=="1")
        if st.sidebar.toggle("Chart workspace", value=terminal, key="chart_workspace"):
            from .tv_terminal import navigation as terminal_navigation

            return terminal_navigation(DATA)
    page = st.sidebar.radio(
        "OptionsSignal", PAGES, index=PAGES.index("Experiments") if experiment else 0
    )
    st.sidebar.caption("SPY • Research and local simulation")
    if page == "Experiments":
        return False
    st.title(page)
    st.caption("SPY • Research only • Local snapshots • All timestamps UTC")
    if page in RESEARCH:
        try:
            report = (
                views.load(DATA / "latest.json")
                if page in ("Overview", "Price & Patterns", "System & Alerts")
                else {}
            )
            RESEARCH[page](DATA, report)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            st.warning(
                "Incomplete or unreadable local research records. Review the latest saved files."
            )
        return True
    if os.environ.get("OPTIONSSIGNAL_MANAGED"):
        st.sidebar.button("Reload saved data")
    elif st.sidebar.button("Refresh market data"):
        from .market_monitor import run

        try:
            with st.spinner("Checking both providers and the forecast window…"):
                run()
        except Exception:
            st.error(
                "Refresh failed. Any saved data below is from an earlier snapshot."
            )
    path = DATA / "latest.json"
    if not path.exists():
        st.info("No snapshot available. Refresh market data to start.")
        return True
    try:
        report = views.load(path)
        if (
            not {
                "retrieved",
                "market",
                "expected",
                "rows",
                "providers",
                "quality",
                "requests",
                "simulation",
                "performance",
                "attempts",
            }
            <= report.keys()
        ):
            raise ValueError()
    except (OSError, ValueError, AttributeError):
        st.warning("Incomplete or unreadable market snapshot.")
        return True
    t = now()
    st.caption(
        f"Collected {report['retrieved']} • {report['market']} at collection • Expected close date {report['expected']}"
    )
    if (t - stamp(report["retrieved"])).total_seconds() > 120:
        st.warning("Saved snapshot • refresh to check current conditions.")

    def table(data):
        if data:
            st.dataframe(pd.DataFrame(data), width="stretch", hide_index=True)
        else:
            st.info("No eligible observations yet.")

    def select(kinds):
        return [
            dict(
                provider=x["provider"],
                symbol=x["symbol"],
                kind=x["kind"],
                status=("eligible" if fresh(x, t) else "stale or unverified"),
                observed=x["observed"],
                **x["values"],
                session=x["session"],
                basis=x["basis"],
                available=x["available"],
                retrieved=x["retrieved"],
                validation=x["validation"],
                precision=x["precision"],
            )
            for x in report["rows"]
            if x["kind"] in kinds
        ]

    if page == "Market Monitor":
        table(select(["quote", "book", "index_quote", "fundamentals"]))
        st.subheader("Provider access at collection")
        st.json(report["providers"])
    elif page == "Options Market":
        st.caption(
            "Filtered expirations and strikes. Volume and open interest cover the sample only. Fresh spreads and IV estimates require recent, time-aligned spot and option quotes."
        )
        from .market_monitor import options

        summaries = options(report["rows"], t)
        table(summaries)
        if summaries:
            st.bar_chart(
                pd.DataFrame(
                    [dict(strike=x["strike"], contracts=1) for x in select(["chain"])]
                )
                .groupby("strike")
                .sum()
            )
        for provider in ("robinhood", "nexustrade"):
            iv = pd.DataFrame(
                [x for x in summaries if x["provider"] == provider and x["fresh_books"]]
            )
            if not iv.empty:
                cols = [
                    k
                    for k in ("atm_put_iv", "atm_call_iv", "wing_put_minus_call_iv")
                    if k in iv
                ]
                if cols:
                    st.line_chart(iv.set_index("expiration")[cols])
        if not any(x["fresh_books"] for x in summaries):
            st.warning(
                "Current skew and term structure unavailable. Contract rows below are archived observations."
            )
        data = select(["chain"])
        if data:
            dates = st.multiselect(
                "Expiration", sorted({x["expiration"] for x in data})
            )
            table([x for x in data if not dates or x["expiration"] in dates])
        else:
            st.info("No chain retrieved.")
    elif page == "Research Forecasts":
        latest = (
            report["attempts"][-1]
            if report["attempts"]
            else {"status": "unavailable_data"}
        )
        if latest["status"] != "research_only" or stamp(latest["target_open_utc"]) <= t:
            st.warning("Unavailable data or forecast window closed")
            st.json(report["attempts"])
        else:
            views.forecast_card(latest)
            st.write(latest["explanation"])
    elif page == "Prediction History":
        table(
            [
                {
                    k: f[k]
                    for k in [
                        "issued_at_utc",
                        "target_date",
                        "probability_up",
                        "model",
                        "provider",
                    ]
                }
                for f in history()
            ]
        )
        stats = report["performance"]
        if stats["n"]:
            st.write(
                f"Scored {stats['n']} • Accuracy {stats['accuracy']:.1%} • Brier {stats['brier']:.4f}"
            )
            st.line_chart(
                pd.DataFrame(stats["series"]).set_index("date")[
                    ["accuracy", "rolling20"]
                ]
            )
            table(stats["series"])
            st.subheader("Calibration")
            table(stats["calibration"])
        else:
            st.info("No post-issuance outcomes yet.")
    elif page == "Simulated Portfolio":
        s = report["simulation"]
        st.warning(
            "SIMULATED • Local one-share long/cash model • completed sessions only"
        )
        st.caption(
            "Up probability above 50% buys at the regular open and sells at close. Each side costs 1 bp plus $0.005. Benchmark holds one share intraday every scored day before costs."
        )
        st.json({k: v for k, v in s.items() if k not in ("orders", "curve")})
        if s["curve"]:
            df = pd.DataFrame(s["curve"]).set_index("date")
            st.line_chart(df[["value", "benchmark"]])
            st.line_chart(df.drawdown)
        table(s["orders"])
    else:
        q = report["quality"]
        st.metric("Comparable provider pairs", q["matched"])
        st.caption(
            f"Unmatched or incompatible groups {q['unmatched_groups']} • Missing values and mismatches are preserved."
        )
        st.json(q["coverage"])
        st.write("Shared contract identifiers", len(q["common_contracts"]))
        table(report["requests"])
        table(q["issues"])
        st.json(report["providers"])
        st.download_button(
            "Download quality report",
            json.dumps(
                {
                    k: report[k]
                    for k in ["quality", "providers", "requests", "retrieved"]
                },
                indent=2,
            ),
            "quality.json",
        )
    return True
