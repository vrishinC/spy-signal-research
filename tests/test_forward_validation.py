"""Independent boundary, replay and signal checks on synthetic fixtures only."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from src import forward_archive as archive, forward_models as models
from src import forward_signals as sig, forward_options as opt
from src.tv_chart import prepare
from src.tv_data import calendar


class ForwardValidation(unittest.TestCase):
    def test_holiday_next_target_and_rth_boundary(self):
        t = pd.Timestamp("2026-12-24 17:55Z")
        schedule = calendar("2026-12-24", "2026-12-28")
        self.assertEqual(archive.expected(t, "next"), pd.Timestamp("2026-12-28 21:00Z"))
        for h in models.HORIZONS:
            span = models.boundaries(t, schedule, h)
            self.assertEqual(span[1] if span else None, archive.expected(t, h))
            if span:
                self.assertGreater(span[0], t)
        self.assertIsNone(archive.expected(t, "15m"))
        self.assertEqual(archive.expected(t, "remaining"), t + pd.Timedelta("5min"))

    def test_no_trade_at_maturity_or_from_benchmark(self):
        r = dict(
            horizon="remaining",
            trend_sign=1,
            rsi=70,
            macd=0.01,
            vwap_gap=0.01,
            volume_ratio=2,
            price=100,
            expected_return=0.02,
            probability_up=0.8,
            entry_utc="2026-12-24T18:00Z",
            target_end_utc="2026-12-24T18:00Z",
        )
        self.assertEqual(sig.equity(r)["signal"], "ABSTAIN")
        self.assertFalse(
            sig.equity(dict(r, horizon="benchmark", entry_utc="2026-12-24T17:55Z"))[
                "generated"
            ]
        )
        self.assertEqual(
            sig.equity(dict(r, entry_utc="2026-12-24T17:55Z"))["signal"], "BUY_SPY"
        )

    def test_transitions_keep_prior_results_and_no_early_anchor(self):
        t = pd.Timestamp("2026-12-22 15:00:00.9Z")
        rows = [
            dict(
                issued_at_utc=(t + pd.Timedelta(minutes=5 * i)).isoformat(),
                forecast_id=str(i),
                probability_up=p,
                horizon="30m",
            )
            for i, p in enumerate([0.6, 0.7, 0.52, 0.4, 0.4, 0.7, 0.7])
        ]
        cfg = sig.Config(persistence=2)
        self.assertEqual(sig.transitions(rows[:5], cfg), {"1": "bull", "4": "bear"})
        self.assertEqual(
            sig.transitions(rows, cfg), {"1": "bull", "4": "bear", "6": "bull"}
        )
        event = sig.event(rows[0], dict(signal="BUY_CALL", reason="fixture"))
        bars = [
            dict(open=10, high=10, low=10, close=10, time=int(t.timestamp()) + dt)
            for dt in [0, 300]
        ]
        out = prepare({"events": [event], "candles": bars})
        self.assertEqual(out["events"][0]["anchor"], bars[-1]["time"])

    def test_next_session_uses_future_open_only_as_label_after_receipt(self):
        t = pd.Timestamp("2026-12-24 17:55Z")
        end = pd.Timestamp("2026-12-28 21:00Z")
        release = end + pd.Timedelta("25s")
        f = pd.DataFrame(
            dict(open=[110.0, 105.0], close=[108.0, 106.0], available=[end, release]),
            index=pd.DatetimeIndex(["2026-12-28 14:35Z", end]),
        )
        issue = dict(
            frozen_at_utc="2026-12-23T21:00Z",
            horizon="next",
            bar_end=t.isoformat(),
            input_available=t.isoformat(),
            cutoff=t.isoformat(),
            issued_at_utc=(t + pd.Timedelta("12s")).isoformat(),
            price=100,
            forecast_id="test",
            target_end_utc=end.isoformat(),
        )
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(
                archive,
                "bars",
                side_effect=lambda root, n, as_of: f.loc[f.available <= as_of],
            ),
        ):
            root = Path(d)
            folder = root / "forward_issues" / "2026-12-24"
            folder.mkdir(parents=True)
            path = folder / "1755.json"
            path.write_text(json.dumps(dict(rows=[issue])))
            self.assertEqual(archive.records(root, t), [])
            self.assertIsNone(archive.records(root, end)[0]["outcome"])
            r = archive.records(root, release)[0]
            self.assertEqual(r["outcome"], 0)
            self.assertAlmostEqual(r["realized_return"], 106 / 110 - 1)
            path.write_text(json.dumps(dict(rows=[issue, issue])))
            with self.assertRaises(ValueError):
                archive.records(root, release)

    def test_unknown_contract_cannot_be_used_with_unlimited_cash(self):
        with tempfile.TemporaryDirectory() as d:
            rows = opt.evaluate(
                Path(d),
                dict(
                    issued_at_utc="2026-12-31T14:45Z",
                    target_end_utc="2026-12-31T15:45Z",
                    horizon="60m",
                    price=700,
                    probability_up=0.8,
                    expected_return=0.05,
                    model_version="fixture",
                ),
                cash=1000000,
                shares=1000,
            )
            self.assertEqual({r["signal"] for r in rows}, set(opt.PLANS))
            self.assertFalse(any(r["generated"] for r in rows))


def replicate_development_review(root):
    """Optional read-only review on the private frozen sample. Excluded from CI."""
    from pathlib import Path
    from src.tv_data import bars, calendar
    from scipy.special import expit
    from scipy.optimize import minimize
    import numpy as np, pandas as pd
    from src.forward_signals import evaluate_equity

    root = Path(root)
    f = bars(root).loc[:"2026-12-30"]
    schedule = calendar("2026-12-01", "2026-12-30")
    full = pd.read_csv(
        "runs/forward/oos.csv",
        parse_dates=["bar_end", "target_end_utc", "entry_utc", "training_cutoff_utc"],
    )
    if len(f) != 1602 or len(full) != 3499:
        raise ValueError("Frozen December 2026 archive required")
    metrics = pd.read_csv("runs/forward/metrics.csv").set_index("horizon")
    x = pd.DataFrame(
        {f"ret_{n}": f.close / f.close.shift(n) - 1 for n in (1, 3, 6, 12)}
    )
    for h, d in full.groupby("horizon"):
        starts = []
        targets = []
        entries = []
        reference = []
        for j, s in enumerate(schedule.itertuples()):
            for b in pd.date_range(
                s.market_open, s.market_close, freq="5min", inclusive="neither"
            ):
                if h == "next":
                    if (
                        b + pd.Timedelta("5min") != s.market_close
                        or j == len(schedule) - 1
                    ):
                        continue
                    end = schedule.market_close.iloc[j + 1]
                    entry = schedule.market_open.iloc[j + 1]
                    base = f.at[entry + pd.Timedelta("5min"), "open"]
                else:
                    end = s.market_close if h == "remaining" else b + pd.Timedelta(h)
                    if end > s.market_close:
                        continue
                    entry = b + pd.Timedelta("5min")
                    base = f.at[b, "close"]
                starts.append(b)
                targets.append(end)
                entries.append(entry)
                reference.append(base)
        allrows = (
            x.loc[starts]
            .assign(
                maturity=targets,
                entry=entries,
                returns=f.close.loc[targets].to_numpy() / np.array(reference) - 1,
            )
            .dropna()
        )
        validation = allrows.loc["2026-12-16":]
        assert (
            (validation.index == d.bar_end).all()
            and (d.entry_utc == validation.entry.to_numpy()).all()
            and (d.target_end_utc == validation.maturity.to_numpy()).all()
        )
        assert np.array_equal(d.outcome, validation.returns > 0)
        err = 0
        for session, v in d.groupby("session"):
            train = allrows[
                allrows.maturity < pd.Timestamp(session, tz="America/New_York")
            ]
            assert (v.training_cutoff_utc == train.maturity.max()).all()
            w = 1 / train.groupby(train.index.date).returns.transform("size").to_numpy()
            raw = train[x.columns].values
            mean = np.average(raw, weights=w, axis=0)
            sd = np.average((raw - mean) ** 2, axis=0, weights=w) ** 0.5
            X = np.column_stack([np.ones(len(raw)), (raw - mean) / sd])
            y = (train.returns > 0).astype(float).to_numpy()
            assert np.allclose((w @ y + 1) / (w.sum() + 2), v.baseline_probability)

            def fun(b):
                z = X @ b
                return w @ (np.logaddexp(0, z) - y * z) + 2 * (b[1:] @ b[1:]), X.T @ (
                    w * (expit(z) - y)
                ) + np.r_[0, 4 * b[1:]]

            fit = minimize(fun, np.zeros(5), jac=True, method="BFGS", tol=1e-10)
            z = (x.loc[v.bar_end].values - mean) / sd
            p = expit(fit.x[0] + z @ fit.x[1:])
            err = max(err, np.abs(p - v.probability_up).max())
            beta = np.linalg.solve(
                X.T @ (w[:, None] * X) + np.diag([0, 10, 10, 10, 10]),
                X.T @ (w * train.returns),
            )
            assert np.allclose(beta[0] + z @ beta[1:], v.expected_return, atol=1e-10)
        loss = -np.log(np.where(d.outcome, d.probability_up, 1 - d.probability_up))
        assert np.isclose(
            pd.Series(loss, index=d.index).groupby(d.session).mean().mean(),
            metrics.loc[h, "log_loss"],
        )
        p = d.probability_up
        intercept, slope = minimize(
            lambda b: np.mean(
                np.logaddexp(0, b[0] + b[1] * np.log(p / (1 - p)))
                - d.outcome * (b[0] + b[1] * np.log(p / (1 - p)))
            ),
            [0.0, 1.0],
        ).x
        assert err < 1.0e-6
        print(
            h,
            len(d),
            "max prob error",
            err,
            "cal intercept and slope",
            intercept,
            slope,
            "trades",
            len(evaluate_equity(d.to_dict("records"))),
        )
