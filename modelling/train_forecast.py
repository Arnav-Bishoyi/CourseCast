"""Evaluate historical seat-at-ticket forecasts and export supported replay selections."""

import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import pandas as pd

from evaluation.forecast_eval import brier_score

HOUR_MS = 60 * 60 * 1000
TOLERANCE_MS = HOUR_MS
PREDICTION_FIELDS = [
    "source_term", "section_id", "source_course", "section_code",
    "origin_at", "ticket_at", "probability", "model_version",
]
ORIGIN_FEATURES = ["available", "enrolled_ct", "waitlist", "capacity"]


def read_observations(path):
    observations = pd.read_csv(
        path,
        dtype={field: "string" for field in PREDICTION_FIELDS[:4]},
        keep_default_na=False,
        na_values={field: [""] for field in ORIGIN_FEATURES},
    )
    times = pd.to_datetime(observations.pop("observed_at"), format="ISO8601", utc=True)
    observations["observed_ms"] = times.dt.as_unit("ms").astype("int64")
    key = ["source_term", "section_id", "observed_ms"]
    if observations["source_term"].nunique() != 1 or observations.duplicated(key).any():
        raise ValueError("Expected one prepared term with unique section observations")
    return observations.sort_values(key).reset_index(drop=True)


def build_examples(observations, hours):
    """Match each origin to the closest usable observation within an hour of its ticket."""
    parts = []
    for _, section in observations.groupby(["source_term", "section_id"], sort=False):
        observed = section["observed_ms"].to_numpy()
        tickets = observed + hours * HOUR_MS
        insertion = np.searchsorted(observed, tickets)
        earlier = np.maximum(insertion - 1, 0)
        later = np.minimum(insertion, len(observed) - 1)
        nearest = np.where(
            np.abs(tickets - observed[earlier]) <= np.abs(tickets - observed[later]),
            earlier, later,
        )
        chosen_times = observed[nearest]
        supported = np.abs(chosen_times - tickets) <= TOLERANCE_MS
        availability = section["available"].to_numpy()
        parts.append(pd.DataFrame({
            "origin_index": section.index.to_numpy()[supported],
            "ticket_ms": tickets[supported],
            "label_ms": chosen_times[supported],
            "label": availability[nearest[supported]] > 0,
        }))
    return pd.concat(parts, ignore_index=True)


def parse_cutoff(value):
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        raise ValueError("Test cutoff must include a UTC offset")
    return int(timestamp.as_unit("ms").asm8.astype("int64"))


def as_utc(values):
    return pd.to_datetime(values, unit="ms", utc=True)


def iso_utc(values):
    return as_utc(values).dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ").str.replace(
        r"0{3}Z$", "Z", regex=True
    )


def training_mask(examples, origin_ms, cutoff):
    # The requested ticket and its label observation must precede evaluation.
    return (
        (origin_ms < cutoff)
        & (examples["ticket_ms"] < cutoff)
        & (examples["label_ms"] < cutoff)
    )


def status_baseline(train_labels, train_open, test_open):
    rates = train_labels.groupby(np.asarray(train_open)).mean()
    return test_open.map(rates).fillna(train_labels.mean()).to_numpy()


def evaluate(observations, examples, cutoff, hours, baseline_only):
    origin_ms = observations["observed_ms"].to_numpy()[examples["origin_index"]]
    before_cutoff = origin_ms < cutoff
    in_training = training_mask(examples, origin_ms, cutoff)
    train = examples.loc[in_training]
    test = examples.loc[~before_cutoff]
    missing = len(observations) - len(examples)
    print(f"\n{hours}h | candidates={len(observations):,}, labelled={len(examples):,}, "
          f"missing ticket observations={missing:,}, coverage={len(examples)/len(observations):.2%}")
    print(f"Excluded across split cutoff: {(before_cutoff & ~in_training).sum():,}")
    if train.empty or test.empty:
        raise ValueError(f"{hours}h horizon has an empty chronological split")
    for name, split in (("Train", train), ("Test", test)):
        print(f"{name}: {len(split):,} examples, open rate={split['label'].mean():.4%}")

    current_open = observations["available"].gt(0)
    baseline = status_baseline(
        train["label"], current_open.iloc[train["origin_index"]], current_open.iloc[test["origin_index"]]
    )
    y_test = test["label"].to_numpy()
    baseline_score = brier_score(y_test, baseline)
    print(f"Status-conditioned baseline Brier: {baseline_score:.8f}")
    probability, version = baseline, "status-baseline-v1"

    if not baseline_only:
        if train["label"].nunique() < 2:
            print("Logistic regression skipped because training contains only one class.")
        else:
            probability, version = compare_logistic(
                observations, current_open, train, test, baseline, baseline_score
            )
    print(f"Export model for {hours}h: {version}")
    return test[["origin_index", "ticket_ms"]].assign(probability=probability, model_version=version)


def compare_logistic(observations, current_open, train, test, baseline, baseline_score):
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from threadpoolctl import threadpool_limits

    def features(split):
        origins = observations.iloc[split["origin_index"]]
        local = as_utc(origins["observed_ms"]).dt.tz_convert("America/Los_Angeles")
        return origins[ORIGIN_FEATURES].astype(float).assign(
            is_open=current_open.loc[origins.index].astype(float),
            local_hour=local.dt.hour,
            local_weekday=local.dt.dayofweek,
        )

    model = make_pipeline(
        SimpleImputer(strategy="median", add_indicator=True),
        StandardScaler(),
        LogisticRegression(max_iter=500),
    )
    with threadpool_limits(limits=2):
        model.fit(features(train), train["label"])
        probability = model.predict_proba(features(test))[:, 1]
    score = brier_score(test["label"], probability)
    print(f"Logistic regression Brier: {score:.8f}")
    return (probability, "logistic-v1") if score < baseline_score else (baseline, "status-baseline-v1")


def export_replay(observations, predictions, output, max_sections, preferred_courses):
    primary = predictions[24][["origin_index"]].copy()
    primary["supported_horizons"] = np.sum(
        [primary["origin_index"].isin(horizon["origin_index"]) for horizon in predictions.values()],
        axis=0,
    )
    primary = primary.join(
        observations[["section_id", "source_course", "observed_ms"]], on="origin_index"
    )
    # Start from the 24-hour replay candidates, then prefer origins with more
    # supported horizons. Choose among ties by earliest origin and section ID.
    primary = primary.sort_values(
        ["supported_horizons", "observed_ms", "section_id"],
        ascending=[False, True, True],
    ).drop_duplicates("section_id")
    # Include different courses first so the course picker has useful choices.
    first_for_course = ~primary["source_course"].duplicated()
    selected = pd.concat([primary[first_for_course], primary[~first_for_course]])
    if preferred_courses:
        preferred = selected["source_course"].isin(preferred_courses)
        selected = pd.concat([selected[preferred], selected[~preferred]])
    selected = selected.head(max_sections)
    rows = pd.concat([
        frame.loc[frame["origin_index"].isin(selected["origin_index"])]
        for frame in predictions.values()
    ], ignore_index=True)
    rows = rows.join(observations, on="origin_index")
    rows["origin_at"] = iso_utc(rows["observed_ms"])
    rows["ticket_at"] = iso_utc(rows["ticket_ms"])
    rows = rows[PREDICTION_FIELDS].sort_values(["source_term", "section_id", "ticket_at"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="", dir=output.parent, delete=False
    ) as handle:
        temporary = Path(handle.name)
        try:
            rows.to_csv(handle, index=False)
            handle.close()
            temporary.replace(output)
        finally:
            handle.close()
            temporary.unlink(missing_ok=True)
    print(f"\nExported {len(rows):,} predictions across {len(selected):,} replay sections to {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observations", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/live/forecast_predictions.csv"))
    parser.add_argument("--cutoff", help="Explicit timezone-aware ISO 8601 test cutoff")
    parser.add_argument("--horizons", nargs="+", type=int, choices=[6, 24, 48], default=[24])
    parser.add_argument("--max-sections", type=int, default=12)
    parser.add_argument("--baseline-only", action="store_true")
    parser.add_argument(
        "--prefer-course", action="append", default=[],
        help="Prioritize one original course code for the replay picker. May be repeated.",
    )
    args = parser.parse_args()
    if 24 not in args.horizons or args.max_sections < 1:
        parser.error("Include the 24h horizon and choose a positive --max-sections")
    if args.observations.resolve() == args.output.resolve():
        parser.error("Use a different path for the replay CSV than for its input")

    try:
        observations = read_observations(args.observations)
        if args.cutoff:
            cutoff = parse_cutoff(args.cutoff)
        else:
            times = observations["observed_ms"].to_numpy()
            index = int(len(times) * 0.8)
            cutoff = np.partition(times, index)[index]
        print(f"Test origins from {as_utc(cutoff).isoformat()} onward", flush=True)
        predictions = {}
        for hours in sorted(set(args.horizons)):
            examples = build_examples(observations, hours)
            predictions[hours] = evaluate(observations, examples, cutoff, hours, args.baseline_only)
            del examples
        export_replay(observations, predictions, args.output, args.max_sections, args.prefer_course)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
