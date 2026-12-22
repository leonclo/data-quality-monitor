from datetime import date

import pandas as pd
import pytest

from dqm.generate import generate
from dqm.reconcile import reconcile

NO_SERVICES = pd.DataFrame(columns=["service_id", "client_id", "service_type", "service_date"])


def contact(client_id, **changes):
    """One Salesforce contact, shaped as the extract returns it (dates as text).

    The email carries the client number, so two client IDs are two different people.
    """
    fields = {
        "Client_ID__c": client_id,
        "FirstName": "Ana",
        "LastName": "Reyes",
        "Email": f"ana.reyes{client_id[2:]}@example.com",
        "Birthdate": "1980-05-17",
        "Status__c": "Active",
    }
    return fields | changes


def client(client_id, **changes):
    """One Azure SQL client, shaped as the Synapse copy writes it (real dates)."""
    fields = {
        "client_id": client_id,
        "full_name": "Ana Reyes",
        "email": f"ana.reyes{client_id[2:]}@example.com",
        "date_of_birth": date(1980, 5, 17),
        "status": "Active",
    }
    return fields | changes


def service(service_id, client_id, service_date):
    return {
        "service_id": service_id,
        "client_id": client_id,
        "service_type": "Case Management",
        "service_date": service_date,
    }


def found(contacts, clients, services=None):
    """Run the reconciliation and return the (check, record_id) pairs it reports."""
    services = pd.DataFrame(services) if services else NO_SERVICES
    result = reconcile(pd.DataFrame(contacts), pd.DataFrame(clients), services)
    return set(zip(result["check"], result["record_id"], strict=True))


def test_identical_systems_give_no_discrepancies():
    assert found([contact("C-0001")], [client("C-0001")]) == set()


def test_status_mismatch_is_reported_with_both_values():
    result = reconcile(
        pd.DataFrame([contact("C-0001"), contact("C-0002")]),
        pd.DataFrame([client("C-0001"), client("C-0002", status="Closed")]),
        NO_SERVICES,
    )
    assert result.to_dict("records") == [
        {
            "check": "status_mismatch",
            "record_type": "client",
            "record_id": "C-0002",
            "field": "status",
            "salesforce_value": "Active",
            "azure_sql_value": "Closed",
        }
    ]


def test_each_differing_field_is_reported_under_its_own_check():
    contacts = [contact("C-0001"), contact("C-0002"), contact("C-0003")]
    clients = [
        client("C-0001", date_of_birth=date(1980, 5, 18)),
        client("C-0002", full_name="Ana Ruiz"),
        client("C-0003", email="someone.else@example.com"),
    ]
    assert found(contacts, clients) == {
        ("dob_mismatch", "C-0001"),
        ("name_mismatch", "C-0002"),
        ("email_mismatch", "C-0003"),
    }


def test_formatting_differences_are_not_discrepancies():
    clients = [client("C-0001", email="ANA.REYES0001@EXAMPLE.COM", full_name="Ana Reyes ")]
    assert found([contact("C-0001")], clients) == set()


def test_blank_email_is_missing_email_not_a_mismatch():
    contacts = [contact("C-0001", Email=None), contact("C-0002")]
    clients = [client("C-0001"), client("C-0002", email="")]
    assert found(contacts, clients) == {("missing_email", "C-0001"), ("missing_email", "C-0002")}


def test_email_blank_in_both_systems_is_not_reported():
    assert found([contact("C-0001", Email=None)], [client("C-0001", email=None)]) == set()


def test_client_in_one_system_only_is_a_missing_record():
    contacts = [contact("C-0001"), contact("C-0002")]
    clients = [client("C-0001"), client("C-0003")]
    assert found(contacts, clients) == {("missing_record", "C-0002"), ("missing_record", "C-0003")}


def test_second_copy_of_a_client_is_a_duplicate_not_a_missing_record():
    contacts = [contact("C-0001"), contact("C-0002", Email="ana.reyes0001@example.com")]
    assert found(contacts, [client("C-0001")]) == {("duplicate_client", "C-0002")}


def test_service_for_an_unknown_client_is_an_orphan():
    services = [
        service("S-00001", "C-0001", date(2026, 3, 1)),
        service("S-00002", "C-0404", date(2026, 3, 1)),
    ]
    assert found([contact("C-0001")], [client("C-0001")], services) == {
        ("orphan_service", "S-00002")
    }


def test_service_dated_before_the_client_was_born_is_invalid():
    services = [
        service("S-00001", "C-0001", date(2026, 3, 1)),
        service("S-00002", "C-0001", date(1979, 3, 1)),
    ]
    assert found([contact("C-0001")], [client("C-0001")], services) == {
        ("invalid_service_date", "S-00002")
    }


def test_repeated_client_id_is_rejected():
    contacts = [contact("C-0001"), contact("C-0001", Status__c="Closed")]
    with pytest.raises(pd.errors.MergeError):
        found(contacts, [client("C-0001")])


@pytest.mark.parametrize("seed", [42, 7])
def test_generated_data_gives_exactly_the_labelled_discrepancies(seed):
    """Every injected error is found, and no benign variation is reported."""
    data = generate(n_clients=100, n_services=500, seed=seed)
    labels = data["labels"]
    real = labels[labels["is_discrepancy"]]

    result = reconcile(data["salesforce_contacts"], data["sql_clients"], data["sql_services"])

    assert set(zip(result["check"], result["record_id"], strict=True)) == set(
        zip(real["error_type"], real["record_id"], strict=True)
    )
