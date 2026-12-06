"""Evaluate the fitted replay baseline on a later benchmark term."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation.forecast_eval import brier_score
from modelling.train_forecast import (
    as_utc,
    build_examples,
    parse_cutoff,
    read_observations,
    status_baseline,
    training_mask,
)


def section_bootstrap_interval(row_improvement, section_ids, draws, seed):
    """Return a paired 95% interval for the row-weighted Brier improvement."""
    sections = pd.DataFrame({"section": section_ids, "improvement": row_improvement})
    totals = sections.groupby("section")["improvement"].agg(["sum", "size"])
    if len(totals) < 2:
        return None

    # Each draw repeats or omits entire sections. Aggregating first avoids
    # materializing millions of repeated rows for every replicate.
    rng = np.random.default_rng(seed)
    sampled = rng.integers(len(totals), size=(draws, len(totals)))
    improvements = totals["sum"].to_numpy()[sampled].sum(axis=1)
    rows = totals["size"].to_numpy()[sampled].sum(axis=1)
    return tuple(np.quantile(improvements / rows, [0.025, 0.975]))


def evaluate_transfer(train_observations, test_observations, cutoff, horizons, bootstrap_draws=2000):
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
        persistence = open_at_origin.to_numpy(dtype=float)
        print(f"Persistence Brier: {brier_score(outcome, persistence):.8f}")
        improvement = np.square(outcome - persistence) - np.square(outcome - probability)
        sections = test_observations.iloc[test["origin_index"]]["section_id"].to_numpy()
        interval = section_bootstrap_interval(improvement, sections, bootstrap_draws, seed=0)
        print(f"Brier improvement over persistence: {improvement.mean():+.8f}")
        if interval is None:
            print("Section bootstrap interval unavailable with fewer than two labelled sections.")
        else:
            print(f"95% section bootstrap interval: [{interval[0]:+.8f}, {interval[1]:+.8f}] "
                  f"({len(pd.unique(sections)):,} sections, {bootstrap_draws:,} draws)")
        for status, label in ((False, "closed"), (True, "open")):
            group = persistence == status
            if group.any():
                print(f"Origin {label}: n={group.sum():,}, "
                      f"predicted open={probability[group].mean():.4%}, "
                      f"observed open={outcome[group].mean():.4%}, "
                      f"Brier improvement={improvement[group].mean():+.8f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("train", type=Path, help="Prepared observations from the training term")
    parser.add_argument("holdout", type=Path, help="Prepared observations from a later term")
    parser.add_argument("--train-cutoff", required=True, help="Original timezone-aware train cutoff")
    parser.add_argument("--horizons", nargs="+", type=int, choices=[6, 24, 48], default=[24])
    parser.add_argument("--bootstrap-draws", type=int, default=2000)
    args = parser.parse_args()
    if args.bootstrap_draws < 2:
        parser.error("--bootstrap-draws must be at least 2")

    try:
        evaluate_transfer(
            read_observations(args.train),
            read_observations(args.holdout),
            parse_cutoff(args.train_cutoff),
            args.horizons,
            args.bootstrap_draws,
        )
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
