import pandas as pd
import pytest

from dqm.generate import CLIENT_ERRORS, SERVICE_ERRORS, generate


@pytest.fixture(scope="module")
def data():
    return generate(n_clients=100, n_services=500, seed=42)


def test_same_seed_gives_same_output(data):
    again = generate(n_clients=100, n_services=500, seed=42)
    for name, frame in data.items():
        pd.testing.assert_frame_equal(frame, again[name])


def test_every_error_type_is_labelled(data):
    assert set(data["labels"]["error_type"]) == set(CLIENT_ERRORS) | set(SERVICE_ERRORS)
    assert len(data["sql_services"]) == 500


def test_unlabelled_clients_match_across_systems(data):
    """The labels are only trustworthy if nothing differs that is not labelled."""
    labelled = set(data["labels"]["record_id"])
    salesforce = data["salesforce_contacts"].set_index("Client_ID__c")
    sql = data["sql_clients"].set_index("client_id")
    unlabelled = (set(salesforce.index) | set(sql.index)) - labelled
    assert unlabelled
    for client_id in unlabelled:
        contact, client = salesforce.loc[client_id], sql.loc[client_id]
        assert f"{contact.FirstName} {contact.LastName}" == client.full_name
        assert contact.Email == client.email
        assert contact.Birthdate == client.date_of_birth
        assert contact.Status__c == client.status


def test_unlabelled_services_are_valid(data):
    labelled = set(data["labels"]["record_id"])
    birth = data["sql_clients"].set_index("client_id")["date_of_birth"]
    for service in data["sql_services"].itertuples():
        if service.service_id not in labelled:
            assert service.service_date >= birth[service.client_id]


def test_status_mismatches_really_differ(data):
    labels = data["labels"]
    salesforce = data["salesforce_contacts"].set_index("Client_ID__c")
    sql = data["sql_clients"].set_index("client_id")
    for client_id in labels.loc[labels["error_type"] == "status_mismatch", "record_id"]:
        assert salesforce.loc[client_id, "Status__c"] != sql.loc[client_id, "status"]
