"""Annotate raw UCSD enrollment CSVs with curated UIUC course analogs."""
import argparse
import csv
import os
import tempfile
from collections import Counter
from pathlib import Path

ADDED = (
    "source_institution", "source_term", "uiuc_course_analog",
    "mapping_status", "mapping_note", "course_display_label",
)
REQUIRED = {"time", "subj_course_id", "sec_id", "available", "total", "waitlist", "enrolled_ct"}
DEFAULT_MAP = Path(__file__).resolve().parents[1] / "mappings" / "ucsd_uiuc.csv"


def course_key(value):
    return " ".join(value.upper().split())


def load_mapping(path):
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"ucsd_course", "uiuc_course", "match_type", "note"} <= set(reader.fieldnames or []):
            raise ValueError("Mapping CSV must contain ucsd_course,uiuc_course,match_type,note.")
        for row in reader:
            key, analog = course_key(row["ucsd_course"]), course_key(row["uiuc_course"])
            if not key or not analog or key in result:
                raise ValueError(f"Missing or duplicate mapping for {key!r}.")
            if row["match_type"] not in {"topic_analog", "partial_overlap"}:
                raise ValueError(f"Invalid match_type for {key}.")
            result[key] = (analog, row["match_type"], row["note"])
    return result


def annotate(inputs, output, mapping, term):
    if output.resolve() in {p.resolve() for p in inputs}:
        raise ValueError("Output must be separate from the input files.")
    output.parent.mkdir(parents=True, exist_ok=True)
    counts, unmatched = Counter(), Counter()
    scratch = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=output.parent, delete=False
        ) as dest:
            scratch = Path(dest.name)
            original_fields = None
            for path in inputs:
                with path.open(encoding="utf-8-sig", newline="") as src:
                    reader = csv.DictReader(src)
                    fields = reader.fieldnames or []
                    if not REQUIRED <= set(fields) or set(fields).intersection(ADDED):
                        raise ValueError(f"{path}: unexpected input headers; expected raw UCSD CSVs.")
                    if original_fields is None:
                        original_fields = fields
                        writer = csv.DictWriter(dest, fieldnames=fields + list(ADDED))
                        writer.writeheader()
                    elif fields != original_fields:
                        raise ValueError(f"{path}: columns differ from the first file.")
                    for row in reader:
                        if None in row or any(row[k] is None for k in fields):
                            raise ValueError(f"{path}:{reader.line_num}: malformed row.")
                        course = course_key(row["subj_course_id"])
                        analog, status, note = mapping.get(course, ("", "unmapped", ""))
                        label = f"{course} (UCSD; UIUC analog: {analog})" if analog else f"{course} (UCSD)"
                        writer.writerow(dict(row, source_institution="UCSD", source_term=term,
                                             uiuc_course_analog=analog, mapping_status=status,
                                             mapping_note=note, course_display_label=label))
                        counts[status] += 1
                        if not analog:
                            unmatched[course] += 1
        os.replace(scratch, output)
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)
    return counts, unmatched


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Raw UCSD CSV or directory of raw CSVs from one term")
    parser.add_argument("output", type=Path, help="Path for a new annotated CSV")
    parser.add_argument("--term", required=True, help="Source term, e.g. WI23G")
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAP)
    args = parser.parse_args()
    inputs = sorted(args.input.glob("*.csv")) if args.input.is_dir() else [args.input]
    if not inputs or not all(p.is_file() for p in inputs):
        parser.error("No input CSV files found.")
    try:
        counts, unmatched = annotate(inputs, args.output, load_mapping(args.mapping), args.term)
    except (OSError, ValueError, csv.Error) as err:
        parser.exit(1, f"Error: {err}\n")
    print(f"{len(inputs)} input files; {sum(counts.values()):,} rows -> {args.output}")
    for kind, count in sorted(counts.items()):
        print(f"{kind}: {count:,} rows")
    if unmatched:
        print(f"{len(unmatched)} unmapped courses. Most frequent: " +
              ", ".join(f"{k} ({v:,})" for k, v in unmatched.most_common(10)))


if __name__ == "__main__":
    main()
