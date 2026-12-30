"""Independent archive checks. No production model, metric or simulator imports."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def losses(y, p):
    require(
        np.isin(y, [0, 1]).all() and np.all((p >= 0) & (p <= 1)),
        "Invalid probability or label",
    )
    eps = np.finfo(float).eps
    p = np.clip(p, eps, 1 - eps)
    return -np.log(np.where(y, p, 1 - p))


def interval(values, block):
    """Circular moving-block resampling of session means, never individual bars."""
    x = np.asarray(values, dtype=float)
    n = len(x)
    require(
        x.ndim == 1 and np.isfinite(x).all() and n >= block > 0, "Invalid block series"
    )
    rng = np.random.default_rng(42)
    draws = np.empty(10000)
    for i in range(0, len(draws), 500):
        starts = rng.integers(n, size=(500, (n + block - 1) // block))
        idx = (starts[:, :, None] + np.arange(block)).reshape(500, -1)[:, :n] % n
        draws[i : i + 500] = x[idx].mean(axis=1)
    p = (1 + np.sum(abs(draws - x.mean()) >= abs(x.mean()))) / (len(draws) + 1)
    return dict(
        mean=x.mean(), ci=np.quantile(draws, [0.025, 0.975]).tolist(), p=float(p)
    )


def adjust(family):
    corrected = 0
    for i, rec in enumerate(sorted(family.values(), key=lambda x: x["p"])):
        corrected = max(corrected, (len(family) - i) * rec["p"])
        rec["holm"] = min(1.0, corrected)


def metrics(y, p, day):
    y, p = np.asarray(y), np.asarray(p)
    loss = losses(y, p)
    weights = 1 / pd.Series(day).groupby(day).transform("size").to_numpy()
    weights /= weights.sum()
    sign = p >= 0.5
    tn, fp, fn, tp = np.bincount(2 * y.astype(int) + sign, weights=weights, minlength=4)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn)
    bins = np.minimum((p * 10).astype(int), 9)
    reliability = []
    for group in np.unique(bins):
        mask = bins == group
        reliability.append(
            dict(
                n=int(mask.sum()),
                mean=np.average(p[mask], weights=weights[mask]),
                frequency=np.average(y[mask], weights=weights[mask]),
            )
        )
    return dict(
        log_loss=weights @ loss,
        brier=weights @ (y - p) ** 2,
        accuracy=tp + tn,
        balanced_accuracy=(recall + tn / (tn + fp)) / 2,
        precision=precision,
        recall=recall,
        f1=2 * tp / (2 * tp + fp + fn),
        roc_auc=float(roc_auc_score(y, p, sample_weight=weights)),
        tn_fp_fn_tp=np.bincount(2 * y.astype(int) + sign, minlength=4).tolist(),
        reliability=reliability,
    )


def intraday(history, daily):
    files = sorted(history.glob("*.json"))
    schedule = mcal.get_calendar("NYSE").schedule(files[0].stem, files[-1].stem)
    require(
        [p.stem for p in files] == list(schedule.index.strftime("%Y-%m-%d")),
        "Missing session",
    )
    rows = []
    for path, session in zip(files, schedule.itertuples()):
        raw = json.loads(path.read_text())
        require(
            not raw["includeExtendedHours"] and raw["seriesInterval"] == "5min",
            "Incorrect session",
        )
        (spy,) = [item for item in raw["instruments"] if item["symbol"] == "SPY"]
        data = pd.DataFrame(spy["series"])
        expected = pd.date_range(
            session.market_open, session.market_close, freq="5min", inclusive="left"
        )
        times = pd.DatetimeIndex([pd.Timestamp(v).tz_convert("UTC") for v in data.time])
        require(
            times.equals(expected)
            and (data.close > 0).all()
            and np.isfinite(data.close).all(),
            "Invalid intraday data",
        )
        d = daily.loc[path.stem]
        require(d.close == d.unadjusted_close, "Price basis mismatch")
        price = data.close.to_numpy()[:-1]
        left = 5 * np.arange(len(price), 0, -1)
        # 09:35–10:55, 11:00–13:55, 14:00 to penultimate completed bar ET.
        bucket = np.digitize(np.arange(1, len(price) + 1) * 5, [90, 270])
        rows.append(
            pd.DataFrame(
                dict(
                    day=path.stem,
                    bucket=bucket,
                    sign=(price > d.open).astype(int),
                    final=int(d.close > d.open),
                    remaining=(d.close > price).astype(int),
                    x=100 * np.log(price / price[0]) * np.sqrt(390 / left),
                )
            )
        )
    all_rows = pd.concat(rows, ignore_index=True)
    days = all_rows.day.unique()
    samples = []
    for i in range(len(days) * 3 // 4, len(days), 5):
        train = all_rows.loc[all_rows.day < days[i]]
        test = all_rows.loc[all_rows.day.isin(days[i : i + 5])].copy()
        weights = 1 / train.groupby("day").day.transform("size").to_numpy()
        weights /= weights.mean()
        center = np.average(train.x, weights=weights)
        scale = np.sqrt(np.average((train.x - center) ** 2, weights=weights))
        z = (train.x.to_numpy()[:, None] - center) / scale
        test_z = (test.x.to_numpy()[:, None] - center) / scale
        test["prior"] = train.groupby("day").final.first().mean()
        for target in ["final", "remaining"]:
            reg = LogisticRegression().fit(z, train[target], sample_weight=weights)
            test[target + "_p"] = reg.predict_proba(test_z)[:, 1]
            by = ["bucket", "sign"] if target == "final" else ["bucket"]
            counts = train.groupby(by)[target].agg(["sum", "size"])
            prob = (counts["sum"] + 1) / (counts["size"] + 2)
            test[target + "_base"] = test.join(prob.rename("base"), on=by).base
        samples.append(test)
    f = pd.concat(samples, ignore_index=True)
    result = dict(
        sessions=int(f.day.nunique()),
        rows=len(f),
        start=f.day.min(),
        end=f.day.max(),
        coverage=1.0,
    )
    for label in ("final", "remaining"):
        for col in [label + "_p", label + "_base"] + (
            ["prior"] if label == "final" else []
        ):
            result[col] = metrics(f[label], f[col], f.day)

    def accuracies(part):
        columns = {
            "model": (part.final_p >= 0.5) == part.final,
            "observed": part.sign == part.final,
            "remaining": (part.remaining_p >= 0.5) == part.remaining,
            "continue": part.sign == part.remaining,
        }
        return pd.DataFrame(columns).groupby(part.day).mean()

    a = accuracies(f)
    result["accuracy"] = a.mean().to_dict()
    result["accuracy_ci"] = interval(a.model, 5)["ci"]
    result["accuracy_minus_observed_ci"] = interval(a.model - a.observed, 5)["ci"]
    result["by_time"] = {
        str(k): dict(days=int(part.day.nunique()), **accuracies(part).mean().to_dict())
        for k, part in f.groupby("bucket")
    }
    family = {}
    for label, base in [
        ("final", "prior"),
        ("final", "final_base"),
        ("remaining", "remaining_base"),
    ]:
        diff = losses(f[label], f[label + "_p"]) - losses(f[label], f[base])
        family[base] = interval(pd.Series(diff).groupby(f.day).mean(), 5)
    adjust(family)
    result["paired_loss"] = family
    return result


def check_labels(table, prices, target):
    require(target in ("open_to_close", "close_to_close"), "Unknown horizon")
    require(
        prices.index.is_unique and prices.index.is_monotonic_increasing, "Bad calendar"
    )
    pos = prices.index.get_indexer(table.date)
    require((pos >= 0).all() and (pos + 1 < len(prices)).all(), "Missing price")
    require((prices.index[pos + 1] == table.target_date).all(), "Wrong target date")
    future = prices.iloc[pos + 1]
    start = future.open if target == "open_to_close" else prices.iloc[pos].close
    label = future.close.to_numpy() > start.to_numpy()
    require((label == table.actual).all(), "Incorrect realized direction")


def archive(run, prices):
    fits = pd.read_csv(run / "fit_audit.csv").dropna(subset=["predict_start"])
    require(
        (fits.fit_target_end < fits.predict_start).all(), "Overlapping archived labels"
    )
    frame = pd.read_csv(run / "outer_predictions.csv").rename(
        columns={"feature_date": "date", "target": "actual"}
    )
    require(
        frame.date.is_unique and frame.date.is_monotonic_increasing,
        "Duplicate archived prediction",
    )
    check_labels(frame, prices, "open_to_close")
    feat = pd.read_parquet(run / "features.parquet")
    for r in fits.query(
        "stage=='outer_prediction' and role=='historical_prior'"
    ).itertuples():
        train = feat.loc[r.fit_start : r.fit_end].dropna(subset=["target"])
        prob = frame.loc[
            frame.date.between(r.predict_start[:10], r.predict_end[:10]), "prior"
        ]
        require(
            len(train) == r.fit_rows
            and len(prob) == r.predict_rows
            and np.allclose(prob, train.target.mean()),
            "Prior mismatch",
        )
    scores = {
        name: losses(frame.actual, frame[name]).mean() for name in frame.columns[5:]
    }
    diff = losses(frame.actual, frame.nested_selector) - losses(
        frame.actual, frame.prior
    )
    return dict(
        fit_windows=len(fits), n=len(frame), loss=scores, selector=interval(diff, 21)
    )


def candidates(run, prices):
    folds = pd.read_csv(run / "audit.csv")
    require((folds.last_label < folds.test_start).all(), "Train overlap")
    pred = pd.read_csv(run / "predictions.csv")
    reported = pd.read_csv(run / "metrics.csv").set_index(["target", "model"])
    require(
        not pred.duplicated(["date", "target", "model"]).any(), "Duplicate forecast"
    )
    result = {}
    family = {}
    for target, f in pred.groupby("target"):
        check_labels(f, prices, target)
        for row in folds[folds.target == target].itertuples():
            test = f[(f.fold == row.fold) & (f.model == row.model)]
            require(
                len(test) == 126
                and test.date.min() == row.test_start
                and test.date.max() == row.test_end,
                "Fold mismatch",
            )
        p = f.pivot(index="date", columns="model", values="probability")
        require(
            p.notna().all().all() and len(p) == 630 and len(p.columns) == 19,
            "Unmatched sessions",
        )
        y = f.groupby("date").actual.first()
        dates = f.target_date.unique()
        result[target] = dict(
            n=len(y), expected=len(prices.loc[min(dates) : max(dates)]), scores={}
        )
        prior = losses(y, p.A_prior)
        for name in p.columns:
            if name in ("always_up", "momentum5", "previous"):
                continue
            scores = metrics(y, p[name], p.index)
            result[target]["scores"][name] = scores
            for metric in (
                "log_loss",
                "accuracy",
                "brier",
                "balanced_accuracy",
                "roc_auc",
            ):
                require(
                    np.isclose(
                        scores[metric], reported.loc[(target, name), metric], atol=1e-7
                    ),
                    f"{metric} mismatch {name}",
                )
            if name != "A_prior":
                family[target + " " + name] = interval(losses(y, p[name]) - prior, 21)
    adjust(family)
    result["comparisons"] = family
    return result


def ledger(path):
    """Reconstruct each cash and inventory balance from independent fill arithmetic."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        limits = json.loads(
            db.execute("SELECT value FROM settings WHERE id=1").fetchone()[0]
        )
        rows = db.execute(
            "SELECT at,quote,states,events FROM ticks ORDER BY at"
        ).fetchall()
    require(rows, "No quotes")
    names = ("cash", "prior", "technical", "buy_hold", "combined", "options")
    balances = {
        name: dict(
            cash=10000.0, position=0, basis=0.0, realized=0.0, costs=0.0, turnover=0.0
        )
        for name in names
    }
    pending = {}
    fills = 0
    for at, quote, states, events in rows:
        q, s = json.loads(quote), json.loads(states)
        require(
            q["at"] == at and q["bid"] > 0 and q["ask"] >= q["bid"], "Quote mismatch"
        )
        for event in json.loads(events):
            name = event["strategy"]
            status = event["status"]
            if status == "queued":
                require(
                    name not in pending and event["submitted"] == q["available"],
                    "Duplicate submission",
                )
                pending[name] = event
            if status in ("cancelled", "rejected"):
                pending.pop(name)
            if status != "filled":
                continue
            order = pending.pop(name)
            require(
                all(order[k] == event[k] for k in ("shares", "side", "submitted")),
                "Fill mismatch",
            )
            require(
                pd.Timestamp(at) > pd.Timestamp(order["submitted"])
                and pd.Timestamp(at) < pd.Timestamp(q["close"]),
                "Invalid execution timing",
            )
            b = balances[name]
            buy = event["side"] == "BUY"
            n = event["shares"]
            require(
                0 < n <= q["size"]
                and (b["position"] == 0 if buy else b["position"] == n),
                "Invalid size",
            )
            side = 1 if buy else -1
            price = q["ask" if buy else "bid"] * (
                1 + side * limits["slippage_bps"] / 10000
            )
            fee = n * limits["fee"]
            require(
                np.isclose(event["price"], price, rtol=0)
                and np.isclose(event["fee"], fee, rtol=0),
                "Wrong fee or fill",
            )
            b["cash"] -= n * side * price + fee
            b["turnover"] += n * price
            b["position"] += n * side
            b["costs"] += fee + n * abs(price - (q["bid"] + q["ask"]) / 2)
            if buy:
                b["basis"] = n * price + fee
            else:
                b["realized"] += n * price - fee - b["basis"]
                b["basis"] = 0.0
            fills += 1
        for name, b in balances.items():
            value = b["position"] * q["bid"]
            b.update(unrealized=value - b["basis"], equity=b["cash"] + value)
            require(
                all(np.isclose(v, s[name][k], rtol=0, atol=1e-7) for k, v in b.items()),
                "Accounting mismatch",
            )
    return dict(ticks=len(rows), fills=fills, balances=balances)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in (
        "prices",
        "daily",
        "history",
        "archive",
        "candidates",
        "ledger",
        "output",
    ):
        parser.add_argument("--" + key, required=True, type=Path)
    args = parser.parse_args()
    prices = pd.read_csv(args.prices, index_col="date")
    daily = pd.read_csv(args.daily, index_col="date")
    for source in [prices, daily]:
        calendar = (
            mcal.get_calendar("NYSE").schedule(source.index[0], source.index[-1]).index
        )
        require(
            source.index.equals(calendar.strftime("%Y-%m-%d")),
            "Missing session in source",
        )
    shared = prices.index.intersection(daily.index)
    revisions = prices.loc[shared].ne(daily.loc[shared])
    result = dict(
        overlap=len(shared),
        revisions=revisions.sum().to_dict(),
        intraday=intraday(args.history, daily),
        historical=archive(args.archive, prices),
        candidates=candidates(args.candidates, prices),
        ledger=ledger(args.ledger),
    )
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()
