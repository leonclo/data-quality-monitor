"""Load the generated contacts into Salesforce, and extract them to the data lake.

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
LAKE_PATH = "raw/salesforce/contacts/contacts.parquet"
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


def extract_contacts(sf):
    """Return every contact that has a Client ID, as a DataFrame of CONTACT_FIELDS."""
    soql = f"SELECT {','.join(CONTACT_FIELDS)} FROM contact WHERE Client_ID__c != null"
    result = sf.query_all(soql)
    records = result["records"]
    # Each record also carries an `attributes` entry; naming the columns drops it.
    return pd.DataFrame(records, columns=CONTACT_FIELDS)


def main():
    parser = argparse.ArgumentParser(description="Load contacts into Salesforce or extract them.")
    parser.add_argument("action", choices=["load", "extract"])
    args = parser.parse_args()

    sf = connect()
    if args.action == "load":
        contacts = pd.read_csv(GENERATED / "salesforce_contacts.csv", dtype=str)
        results = load_contacts(sf, contacts)
        failed = [r for r in results if not r["success"]]
        print(f"{len(results) - len(failed)} loaded, {len(failed)} failed")
        for result in failed[:10]:
            print(result["errors"])
    else:
        contacts = extract_contacts(sf)
        lake.write_parquet(contacts, LAKE_PATH)
        print(f"{len(contacts)} contacts extracted to {LAKE_PATH}")


if __name__ == "__main__":
    main()
