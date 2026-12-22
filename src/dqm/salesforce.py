"""Load the generated contacts and services into Salesforce, and extract the contacts
to the data lake.

    python -m dqm.salesforce load
    python -m dqm.salesforce extract

Credentials are read from a .env file; see .env.example.
"""

import argparse
import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from simple_salesforce import Salesforce

from dqm import lake

GENERATED = Path("data/generated")
REJECTED = Path("data/rejected")
CONTACT_FIELDS = ["Client_ID__c", "FirstName", "LastName", "Email", "Birthdate", "Status__c"]


def connect():
    """Log in with the OAuth client credentials flow."""
    load_dotenv()
    return Salesforce(
        # simple-salesforce appends ".salesforce.com" to the domain itself.
        domain=os.environ["SF_DOMAIN"].removesuffix(".salesforce.com"),
        consumer_key=os.environ["SF_CLIENT_ID"],
        consumer_secret=os.environ["SF_CLIENT_SECRET"],
    )


def load_contacts(sf, contacts):
    """Upsert a DataFrame of contacts, matching existing records on Client_ID__c.

    Returns one result per contact, each a dict with `success`, `created`, `id`
    and `errors`.
    """
    # Salesforce expects None for a blank value; pandas reads blanks as NaN.
    records = contacts.astype(object).where(contacts.notna(), None).to_dict("records")
    return sf.bulk.Contact.upsert(records, "Client_ID__c")


def load_services(sf, services):
    """Upsert a DataFrame of services, matching existing records on Service_ID__c.

    Each service names its parent by the contact's Client ID, and Salesforce finds the
    contact. A service whose client is not in Salesforce is rejected.
    """
    records = [
        {
            "Service_ID__c": service.service_id,
            "Name": service.service_id,
            "Service_Type__c": service.service_type,
            "Service_Date__c": service.service_date,
            "Contact__r": {"Client_ID__c": service.client_id},
        }
        for service in services.itertuples()
    ]
    return sf.bulk.Service__c.upsert(records, "Service_ID__c")


def report(name, rows, results):
    """Print how a load went, and save the rejected rows with Salesforce's reason for each."""
    failed = [not result["success"] for result in results]
    print(f"{name}: {len(rows) - sum(failed)} loaded, {sum(failed)} failed")
    if any(failed):
        errors = [result["errors"][0] for result in results if not result["success"]]
        reasons = [f"{error['statusCode']}: {error['message']}" for error in errors]
        REJECTED.mkdir(parents=True, exist_ok=True)
        rows[failed].assign(error=reasons).to_csv(REJECTED / f"{name}.csv", index=False)
        print(f"rejected rows saved to {REJECTED / name}.csv")


def extract_contacts(sf):
    """Return every contact that has a Client ID, as a DataFrame of CONTACT_FIELDS."""
    soql = f"SELECT {','.join(CONTACT_FIELDS)} FROM contact WHERE Client_ID__c != null"
    result = sf.query_all(soql)
    records = result["records"]
    # Each record also carries an `attributes` entry; naming the columns drops it.
    return pd.DataFrame(records, columns=CONTACT_FIELDS)


def main():
    parser = argparse.ArgumentParser(description="Load records into Salesforce or extract them.")
    parser.add_argument("action", choices=["load", "extract"])
    args = parser.parse_args()

    sf = connect()
    if args.action == "load":
        # Contacts first: a service can only be loaded once its parent contact exists.
        contacts = pd.read_csv(GENERATED / "salesforce_contacts.csv", dtype=str)
        report("contacts", contacts, load_contacts(sf, contacts))
        services = pd.read_csv(GENERATED / "sql_services.csv", dtype=str)
        report("services", services, load_services(sf, services))
    else:
        contacts = extract_contacts(sf)
        lake.write_parquet(contacts, lake.CONTACTS)
        print(f"{len(contacts)} contacts extracted to {lake.CONTACTS}")


if __name__ == "__main__":
    main()
