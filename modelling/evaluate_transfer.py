"""Evaluate the fitted replay baseline on a later UIUC term."""

import argparse
from pathlib import Path

import pandas as pd

from evaluation.forecast_eval import brier_score
from modelling.train_forecast import (
    as_utc,
    build_examples,
    read_observations,
    status_baseline,
    training_mask,
)


def evaluate_transfer(train_observations, test_observations, cutoff, horizons):
    train_term = train_observations["source_term"].iloc[0]
    test_term = test_observations["source_term"].iloc[0]
    if train_term == test_term:
        raise ValueError("Training and evaluation must use different source terms")
    if test_observations["observed_ms"].min() < cutoff:
        raise ValueError("The holdout term contains observations before the training cutoff")

    print(f"Train: {train_term} before {as_utc(cutoff).isoformat()}")
    print(f"Holdout: {test_term}, {test_observations['section_id'].nunique():,} sections")
    train_open = train_observations["available"].gt(0)
    test_open = test_observations["available"].gt(0)
    for hours in sorted(set(horizons)):
        examples = build_examples(train_observations, hours)
        origin_ms = train_observations["observed_ms"].to_numpy()[examples["origin_index"]]
        train = examples.loc[training_mask(examples, origin_ms, cutoff)]
        test = build_examples(test_observations, hours)
        if train.empty or test.empty:
            raise ValueError(f"{hours}h horizon has no eligible training or holdout labels")

        open_at_origin = test_open.iloc[test["origin_index"]]
        probability = status_baseline(
            train["label"], train_open.iloc[train["origin_index"]], open_at_origin
        )
        outcome = test["label"].to_numpy()
        missing = len(test_observations) - len(test)
        print(f"\n{hours}h | train={len(train):,}, holdout={len(test):,}, "
              f"open rate={outcome.mean():.4%}, missing tickets={missing:,}, "
              f"coverage={len(test)/len(test_observations):.2%}")
        print(f"Status baseline Brier: {brier_score(outcome, probability):.8f}")
        print(f"Train open-rate Brier: {brier_score(outcome, train['label'].mean()):.8f}")
        print(f"Persistence Brier: {brier_score(outcome, open_at_origin):.8f}")
        for status, label in ((False, "closed"), (True, "open")):
            group = open_at_origin.to_numpy() == status
            if group.any():
                print(f"Origin {label}: n={group.sum():,}, "
                      f"predicted open={probability[group].mean():.4%}, "
                      f"observed open={outcome[group].mean():.4%}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("train", type=Path, help="Prepared observations from the training term")
    parser.add_argument("holdout", type=Path, help="Prepared observations from a later term")
    parser.add_argument("--train-cutoff", required=True, help="Original timezone-aware train cutoff")
    parser.add_argument("--horizons", nargs="+", type=int, choices=[6, 24, 48], default=[24])
    args = parser.parse_args()

    try:
        timestamp = pd.Timestamp(args.train_cutoff)
        if timestamp.tzinfo is None:
            raise ValueError("Training cutoff must include a UTC offset")
        evaluate_transfer(
            read_observations(args.train),
            read_observations(args.holdout),
            timestamp.as_unit("ms").value,
            args.horizons,
        )
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
