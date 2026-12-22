"""Score the discrepancies that were found against the labels the generator wrote.

    python -m dqm.score

Precision is the share of reported discrepancies that are real. Recall is the share of
real discrepancies that were reported.
"""

from pathlib import Path

import pandas as pd

from dqm import lake

LABELS = Path("data/generated/labels.csv")


def score(discrepancies, labels):
    """Return one row per check, comparing the record IDs found with the ones labelled."""
    real = labels[labels["is_discrepancy"]]
    rows = []
    for check in sorted(set(real["error_type"]) | set(discrepancies["check"])):
        labelled = set(real.loc[real["error_type"] == check, "record_id"])
        detected = set(discrepancies.loc[discrepancies["check"] == check, "record_id"])
        correct = len(labelled & detected)
        rows.append(
            {
                "check": check,
                "labelled": len(labelled),
                "detected": len(detected),
                "correct": correct,
                "precision": correct / len(detected) if detected else None,
                "recall": correct / len(labelled) if labelled else None,
            }
        )
    # A check with nothing detected has no precision; store that as a null, not NaN.
    return pd.DataFrame(rows).astype({"precision": "Float64", "recall": "Float64"})


def main():
    accuracy = score(lake.read_parquet(lake.DISCREPANCIES), pd.read_csv(LABELS))
    lake.write_parquet(accuracy, lake.ACCURACY)
    print(accuracy.to_string(index=False))
    print(f"\nwritten to {lake.ACCURACY}")


if __name__ == "__main__":
    main()
