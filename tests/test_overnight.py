"""Offline deployment and issue-window checks. No requests or local ledger writes."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from src import operations, tv_health, tv_ml, forward_ui
from src.live import FrozenModel, LiveDataError
from src.tv_data import calendar


class Monitoring(unittest.TestCase):
    def test_display_does_not_round_to_certainty(self):
        from src.tv_signals import pct

        self.assertEqual(
            [pct(v) for v in (None, 0, 1e-7, 0.537375, 1 - 1e-7, 1)],
            ["—", "0.00%", "<0.01%", "53.74%", ">99.99%", "100.00%"],
        )

    def test_close_note_requires_same_endpoint(self):
        from src import tv_terminal

        end = pd.Timestamp("2026-12-31T21:00Z")
        daily = pd.DataFrame({"close": [100.1]}, index=[end])
        with (
            patch.object(tv_terminal, "bars", return_value=daily),
            patch.object(tv_terminal, "st") as ui,
        ):
            tv_terminal.close_note(None, end - pd.Timedelta("5min"), 100.0)
            tv_terminal.close_note(None, end, 100.1)
            ui.caption.assert_not_called()
            tv_terminal.close_note(None, end, 100.0)
            self.assertIn("$100.10", ui.caption.call_args.args[0])

    def test_prior_is_explicit_and_no_substitution(self):
        with TemporaryDirectory() as tmp:
            project = Path(tmp)
            run = project / "runs/spy_optimization_001"
            run.mkdir(parents=True)
            with self.assertRaises(LiveDataError):
                FrozenModel(run, project, require_prior=True)
            (run / "future_model.joblib").write_bytes(b"unexpected")
            with (
                patch("src.live.joblib.load") as loader,
                self.assertRaises(LiveDataError),
            ):
                FrozenModel(run, project, require_prior=True)
            loader.assert_not_called()
        model = FrozenModel(
            tv_ml.ROOT / "runs/spy_optimization_001", require_prior=True
        )
        row = dict(
            scope="Daily",
            model_is_constant_prior=True,
            probability_up=model.bundle["probability_model"]["constant"],
            model_sha256=model.model_sha,
        )
        self.assertEqual(
            tv_ml.reconstruct(None, row)["probability"], row["probability_up"]
        )
        with self.assertRaises(ValueError):
            tv_ml.reconstruct(None, dict(row, model_sha256="wrong"))

    def test_fallback_snapshot_keeps_both_pipelines(self):
        t = pd.Timestamp("2027-01-04T14:35:12Z")
        with (
            patch.object(operations, "now", return_value=t),
            patch.object(operations, "snapshot", side_effect=FileNotFoundError),
            patch.object(
                operations.session_signals, "poll", return_value={"price": 1}
            ) as poll,
            patch("src.forward_archive.observe") as publish,
            self.assertRaises(FileNotFoundError),
        ):
            operations.tick(None, paper=True)
        poll.assert_called_once()
        self.assertTrue(poll.call_args.args[1])
        publish.assert_called_once_with(operations.DATA, {"price": 1})

    def test_retry_is_bounded_and_slow_tick_does_not_skip_next_bar(self):
        start = pd.Timestamp("2027-01-04T14:35:10Z")
        retry = operations.next_attempt
        self.assertEqual(retry(start, start, True), start + pd.Timedelta("45s"))
        self.assertEqual(retry(start, start, False), start + pd.Timedelta("5min"))
        late = start + pd.Timedelta("5min 12s")
        self.assertLessEqual(retry(start, late, False), late)
        self.assertEqual(
            retry(start, start + pd.Timedelta("4min 45s"), True),
            start + pd.Timedelta("5min"),
        )

    def test_counts_on_early_close_and_holiday(self):
        self.assertNotIn(
            "intraday", operations.plan(pd.Timestamp("2027-01-01T15:00Z"))[0]
        )
        for day, expected in [
            ("2026-12-24", [41, 39, 36, 30, 41, 1]),
            ("2027-01-04", [77, 75, 72, 66, 77, 1]),
        ]:
            s = calendar(day, day).iloc[0]
            t = s.market_close - pd.Timedelta("5min")
            r = dict(
                bar_end=t,
                issued_at_utc=t + pd.Timedelta("10s"),
                horizon="5m",
                target_end_utc=s.market_close,
            )
            counts = tv_health.forward_counts([r], s, s.market_open, s.market_close)
            self.assertEqual([a["Due"] for a in counts], expected)
            self.assertEqual(counts[0]["Saved"], 1)
            self.assertEqual(counts[-1]["Missed"], 1)
            before = tv_health.forward_counts([r], s, t - pd.Timedelta("1s"), t)
            self.assertEqual(before[0]["Saved"], 0)
            self.assertEqual(before[-1]["Pending"], 1)
            self.assertEqual(before[-1]["Missed"], 0)
            with self.assertRaises(ValueError):
                tv_health.forward_counts([r, r], s, s.market_open, s.market_close)

    def test_missing_prior_does_not_drop_intraday_or_freeze_paper(self):
        from src import session_signals, shadow
        from src.providers.base_provider import observation

        s = calendar("2027-01-04", "2027-01-04").iloc[0]
        clock = s.market_open + pd.Timedelta("5min 10s")
        bar = observation(
            "robinhood",
            "equity",
            "SPY",
            s.market_open,
            clock,
            "split adjusted",
            "regular",
            dict(open=100, high=101, low=99, close=100, volume=10),
            precision="5minute start",
        )
        with (
            TemporaryDirectory() as td,
            patch.object(session_signals, "Gateway"),
            patch.object(session_signals, "RobinhoodProvider"),
            patch.object(session_signals, "ProviderManager") as manager,
            patch.object(session_signals, "now", return_value=clock),
            patch.object(shadow, "prior_probability", side_effect=LiveDataError),
            patch("src.paper.PaperBook") as book,
        ):
            manager.return_value.get.return_value = [bar]
            first = session_signals.poll(s, True, Path(td))
            self.assertIn("omitted", first["paper_warning"])
            self.assertEqual(first, session_signals.poll(s, True, Path(td)))
            book.return_value.step.assert_called_once()
            self.assertNotIn("prior", book.return_value.step.call_args.args[3])

    def test_matrix_uses_outcome_availability(self):
        t = pd.Timestamp("2027-01-04T14:40Z")
        row = dict(
            horizon="5m",
            bar_end=t - pd.Timedelta("5min"),
            issued_at_utc=t - pd.Timedelta("4min"),
            probability_up=0.6,
            baseline_probability=0.5,
            target_end_utc=t,
            training_cutoff_utc=t - pd.Timedelta("5d"),
            regime="test",
            model_version="fixture",
            outcome_available=t + pd.Timedelta("1min"),
        )
        with patch.object(forward_ui, "st") as ui:
            for offset, status in [(0, "Awaiting outcome"), (1, "Settled")]:
                forward_ui.matrix([row], t + pd.Timedelta(minutes=offset))
                self.assertEqual(ui.dataframe.call_args.args[0][0]["Status"], status)

    def test_legacy_prior_without_quality_renders(self):
        model = FrozenModel(
            tv_ml.ROOT / "runs/spy_optimization_001", require_prior=True
        )
        r = dict(
            scope="Daily",
            model_is_constant_prior=True,
            probability_up=model.bundle["probability_model"]["constant"],
            model_sha256=model.model_sha,
            model="prior",
            model_version=model.model_sha,
            issued_at_utc="2026-12-31T21:33Z",
            input_session_close_utc="2026-12-31T21:00Z",
            horizon="Daily",
            forecast_id="test",
            eligible=True,
            provider="nexustrade",
        )
        with patch.object(tv_ml, "st") as ui:
            tv_ml.explain(None, r)
            self.assertIn("Quality not recorded", ui.caption.call_args.args[0])
            ui.info.assert_called_once()

    def test_invalid_forward_record_rejected(self):
        with (
            patch.object(
                forward_ui, "records", return_value=[dict(probability_up=float("nan"))]
            ),
            self.assertRaises(ValueError),
        ):
            forward_ui.context(None, None, "5m")
