import pandas as pd

from dqm.score import score


def test_precision_and_recall_per_check():
    labels = pd.DataFrame(
        {
            "error_type": ["status_mismatch", "status_mismatch", "benign_email_case"],
            "is_discrepancy": [True, True, False],
            "record_id": ["C-0001", "C-0002", "C-0003"],
        }
    )
    discrepancies = pd.DataFrame(
        {
            "check": ["status_mismatch", "email_mismatch"],
            "record_id": ["C-0001", "C-0003"],
        }
    )

    result = score(discrepancies, labels).set_index("check")

    # One of the two labelled status mismatches was found, and nothing else was reported.
    assert result.loc["status_mismatch", ["precision", "recall"]].tolist() == [1.0, 0.5]
    # The benign email was reported, so that check's one detection is wrong.
    assert result.loc["email_mismatch", "precision"] == 0.0
    assert pd.isna(result.loc["email_mismatch", "recall"])
