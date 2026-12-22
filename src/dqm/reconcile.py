"""Compare the Salesforce contacts with the Azure SQL records and list every discrepancy.

    python -m dqm.reconcile

Reads the raw files from the data lake and writes one row per discrepancy back to it.
The checks themselves are plain functions on DataFrames, so they can be tested without
any cloud access.
"""

import pandas as pd

from dqm import lake

SALESFORCE, AZURE_SQL = "salesforce", "azure_sql"
COLUMNS = ["check", "record_type", "record_id", "field", "salesforce_value", "azure_sql_value"]


# --- Canonical form ------------------------------------------------------------------
# Both systems are renamed to the canonical fields in docs/schema.md before anything is
# compared. Formatting differences that are not real discrepancies are removed here.


def _text(values):
    """Trim, collapse repeated spaces, and treat a blank as missing."""
    tidy = values.astype("string").str.strip().str.replace(r"\s+", " ", regex=True)
    return tidy.replace("", pd.NA)


def canonical_salesforce(contacts):
    return pd.DataFrame(
        {
            "client_id": contacts["Client_ID__c"],
            "full_name": _text(contacts["FirstName"] + " " + contacts["LastName"]),
            "email": _text(contacts["Email"]).str.lower(),
            "date_of_birth": pd.to_datetime(contacts["Birthdate"]),
            "status": contacts["Status__c"],
        }
    )


def canonical_azure_sql(clients):
    return clients.assign(
        full_name=_text(clients["full_name"]),
        email=_text(clients["email"]).str.lower(),
        date_of_birth=pd.to_datetime(clients["date_of_birth"]),
    )


def _found(check, record_type, record_id, field, salesforce_value=pd.NA, azure_sql_value=pd.NA):
    """Build the discrepancy rows for one check, in the shape every check shares."""
    found = pd.DataFrame(
        {
            "record_id": record_id,
            "salesforce_value": salesforce_value,
            "azure_sql_value": azure_sql_value,
        }
    )
    found = found.assign(check=check, record_type=record_type, field=field)
    return found[COLUMNS].astype("string")


# --- Client checks -------------------------------------------------------------------
# `matched` holds the clients present in both systems, with each field once per system.


def field_mismatch(matched, check, field):
    """Both systems hold a value for `field`, and the values differ."""
    salesforce, azure_sql = matched[f"{field}_{SALESFORCE}"], matched[f"{field}_{AZURE_SQL}"]
    differs = matched[salesforce.notna() & azure_sql.notna() & (salesforce != azure_sql)]
    return _found(
        check,
        "client",
        differs["client_id"],
        field,
        differs[f"{field}_{SALESFORCE}"],
        differs[f"{field}_{AZURE_SQL}"],
    )


def missing_value(matched, check, field):
    """One system holds a value for `field` and the other holds none."""
    salesforce, azure_sql = matched[f"{field}_{SALESFORCE}"], matched[f"{field}_{AZURE_SQL}"]
    one_blank = matched[salesforce.isna() != azure_sql.isna()]
    return _found(
        check,
        "client",
        one_blank["client_id"],
        field,
        one_blank[f"{field}_{SALESFORCE}"],
        one_blank[f"{field}_{AZURE_SQL}"],
    )


def duplicate_clients(clients, system):
    """A second record for the same person in one system: same name, birth date and email.

    The record with the lowest client ID is taken to be the original.
    """
    ordered = clients.sort_values("client_id")
    repeats = ordered[ordered.duplicated(["full_name", "date_of_birth", "email"])]
    values = {f"{system}_value": repeats["client_id"]}
    return _found("duplicate_client", "client", repeats["client_id"], "client_id", **values)


def missing_records(salesforce, azure_sql, duplicates):
    """A client held by one system only, leaving aside the duplicates already reported."""
    ids = salesforce[["client_id"]].merge(azure_sql[["client_id"]], how="outer", indicator=True)
    ids = ids[~ids["client_id"].isin(duplicates["record_id"])]
    only_salesforce = ids.loc[ids["_merge"] == "left_only", "client_id"]
    only_azure_sql = ids.loc[ids["_merge"] == "right_only", "client_id"]
    return pd.concat(
        [
            _found("missing_record", "client", only_salesforce, "client_id", only_salesforce),
            _found(
                "missing_record",
                "client",
                only_azure_sql,
                "client_id",
                azure_sql_value=only_azure_sql,
            ),
        ]
    )


# --- Service checks ------------------------------------------------------------------
# Services exist in Azure SQL only, so these check that system against itself.


def orphan_services(services, clients):
    """A service whose client ID matches no client."""
    orphans = services[~services["client_id"].isin(clients["client_id"])]
    return _found(
        "orphan_service",
        "service",
        orphans["service_id"],
        "client_id",
        azure_sql_value=orphans["client_id"],
    )


def invalid_service_dates(services, clients):
    """A service dated before its client was born."""
    dated = services.merge(clients[["client_id", "date_of_birth"]], on="client_id")
    service_date = pd.to_datetime(dated["service_date"])
    early = dated[service_date < dated["date_of_birth"]]
    return _found(
        "invalid_service_date",
        "service",
        early["service_id"],
        "service_date",
        azure_sql_value=service_date[early.index],
    )


def reconcile(contacts, clients, services):
    """Run every check and return the discrepancies as one DataFrame."""
    salesforce = canonical_salesforce(contacts)
    azure_sql = canonical_azure_sql(clients)
    matched = salesforce.merge(
        azure_sql,
        on="client_id",
        suffixes=(f"_{SALESFORCE}", f"_{AZURE_SQL}"),
        validate="one_to_one",
    )
    duplicates = pd.concat(
        [duplicate_clients(salesforce, SALESFORCE), duplicate_clients(azure_sql, AZURE_SQL)]
    )
    checks = [
        field_mismatch(matched, "status_mismatch", "status"),
        field_mismatch(matched, "dob_mismatch", "date_of_birth"),
        field_mismatch(matched, "name_mismatch", "full_name"),
        field_mismatch(matched, "email_mismatch", "email"),
        missing_value(matched, "missing_email", "email"),
        duplicates,
        missing_records(salesforce, azure_sql, duplicates),
        orphan_services(services, azure_sql),
        invalid_service_dates(services, azure_sql),
    ]
    return pd.concat(checks, ignore_index=True)


def main():
    discrepancies = reconcile(
        lake.read_parquet(lake.CONTACTS),
        lake.read_parquet(lake.CLIENTS),
        lake.read_parquet(lake.SERVICES),
    )
    lake.write_parquet(discrepancies, lake.DISCREPANCIES)
    print(f"{len(discrepancies)} discrepancies written to {lake.DISCREPANCIES}")
    print(discrepancies["check"].value_counts().to_string())


if __name__ == "__main__":
    main()
