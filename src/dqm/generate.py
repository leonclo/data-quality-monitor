"""Generate synthetic client and service records with deliberately injected errors.

Two systems hold overlapping client data:

* Salesforce - one Contact per client
* Azure SQL  - a clients table and a services table

Every client starts out identical in both systems. Errors are then injected, and each
one is written to a labels file so a detector can later be scored against the truth.

    python -m dqm.generate --clients 100 --services 500 --seed 42
"""

import argparse
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from faker import Faker

AS_OF = date(2026, 12, 1)  # fixed "today", so output never depends on the run date
SALESFORCE, AZURE_SQL = "salesforce", "azure_sql"
STATUSES = ["Active", "Inactive", "Closed"]
SERVICE_TYPES = [
    "Case Management",
    "Nutrition Assistance",
    "Behavioral Health",
    "Housing Support",
    "Child Care Subsidy",
    "Medical Transport",
]


def _make_client(number, rng, fake):
    first, last = fake.first_name(), fake.last_name()
    return {
        "client_id": f"C-{number:04d}",
        "first_name": first,
        "last_name": last,
        "email": f"{first}.{last}{number}@example.com".lower(),
        "date_of_birth": date(1936, 1, 1) + timedelta(days=rng.randrange(25_900)),  # to 2006
        "status": rng.choices(STATUSES, weights=[70, 20, 10])[0],
    }


def _change(record, system, record_id, field, value):
    """Overwrite one field of a record and return the label describing the change."""
    label = {
        "system": system,
        "record_id": record_id,
        "field": field,
        "original_value": record[field],
        "injected_value": value,
    }
    record[field] = value
    return label


def _highest_number(systems):
    return max(int(client_id[2:]) for records in systems.values() for client_id in records)


# --- Client errors -----------------------------------------------------------------
# Each function damages one client and returns its label. `systems` maps a system name
# to that system's records, keyed by client_id.


def status_mismatch(client_id, systems, rng, fake):
    system = rng.choice([SALESFORCE, AZURE_SQL])
    record = systems[system][client_id]
    other = rng.choice([s for s in STATUSES if s != record["status"]])
    return _change(record, system, client_id, "status", other)


def dob_mismatch(client_id, systems, rng, fake):
    system = rng.choice([SALESFORCE, AZURE_SQL])
    record = systems[system][client_id]
    shifted = record["date_of_birth"] + timedelta(days=rng.choice([-365, -31, -1, 1, 31, 365]))
    return _change(record, system, client_id, "date_of_birth", shifted)


def name_mismatch(client_id, systems, rng, fake):
    system = rng.choice([SALESFORCE, AZURE_SQL])
    record = systems[system][client_id]
    surname = fake.last_name()
    while surname == record["last_name"]:
        surname = fake.last_name()
    return _change(record, system, client_id, "last_name", surname)


def email_mismatch(client_id, systems, rng, fake):
    system = rng.choice([SALESFORCE, AZURE_SQL])
    record = systems[system][client_id]
    first, last = fake.first_name(), fake.last_name()
    number = rng.randrange(1_100)
    email = f"{first}.{last}{number}@example.com".lower()
    return _change(record, system, client_id, "email", email)


def missing_email(client_id, systems, rng, fake):
    system = rng.choice([SALESFORCE, AZURE_SQL])
    return _change(systems[system][client_id], system, client_id, "email", "")


def missing_record(client_id, systems, rng, fake):
    """The client was never entered into one of the systems."""
    system = rng.choice([SALESFORCE, AZURE_SQL])
    del systems[system][client_id]
    return {
        "system": system,
        "record_id": client_id,
        "field": "",
        "original_value": "",
        "injected_value": "",
    }


def duplicate_client(client_id, systems, rng, fake):
    """The same person was entered twice in one system, under a second client ID."""
    system = rng.choice([SALESFORCE, AZURE_SQL])
    new_id = f"C-{_highest_number(systems) + 1:04d}"
    systems[system][new_id] = {**systems[system][client_id], "client_id": new_id}
    return {
        "system": system,
        "record_id": new_id,
        "field": "client_id",
        "original_value": client_id,
        "injected_value": new_id,
    }


# Benign variations are formatting differences a good detector should NOT flag. They are
# injected on the Azure SQL side only: Salesforce trims whitespace when it saves a record,
# so a variation placed there would not survive the load.


def benign_email_case(client_id, systems, rng, fake):
    record = systems[AZURE_SQL][client_id]
    return _change(record, AZURE_SQL, client_id, "email", record["email"].upper())


def benign_name_whitespace(client_id, systems, rng, fake):
    record = systems[AZURE_SQL][client_id]
    return _change(record, AZURE_SQL, client_id, "last_name", record["last_name"] + " ")


# error type -> (share of clients affected, function that injects it)
CLIENT_ERRORS = {
    "status_mismatch": (0.05, status_mismatch),
    "dob_mismatch": (0.03, dob_mismatch),
    "name_mismatch": (0.03, name_mismatch),
    "missing_email": (0.04, missing_email),
    "missing_record": (0.03, missing_record),
    "duplicate_client": (0.02, duplicate_client),
    "benign_email_case": (0.05, benign_email_case),
    "benign_name_whitespace": (0.05, benign_name_whitespace),
    "email_mismatch": (0.03, email_mismatch),
}

# error type -> share of services affected
SERVICE_ERRORS = {
    "orphan_service": 0.01,
    "invalid_service_date": 0.01,
}


def generate(n_clients=100, n_services=500, seed=42):
    """Return the three source tables and the labels as a dict of DataFrames."""
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)

    clients = [_make_client(number, rng, fake) for number in range(1, n_clients + 1)]
    systems = {
        SALESFORCE: {c["client_id"]: dict(c) for c in clients},
        AZURE_SQL: {c["client_id"]: dict(c) for c in clients},
    }
    labels = []

    # Deal clients out from one shuffled list, so no client receives two errors.
    queue = [c["client_id"] for c in clients]
    rng.shuffle(queue)
    for error_type, (rate, inject) in CLIENT_ERRORS.items():
        for _ in range(max(1, round(rate * n_clients))):
            label = inject(queue.pop(), systems, rng, fake)
            labels.append({"error_type": error_type, **label})

    # Services live in Azure SQL only, so they reference the clients that exist there.
    sql_clients = systems[AZURE_SQL]
    sql_ids = list(sql_clients)
    services = [
        {
            "service_id": f"S-{number:05d}",
            "client_id": rng.choice(sql_ids),
            "service_type": rng.choice(SERVICE_TYPES),
            "service_date": AS_OF - timedelta(days=rng.randrange(730)),
        }
        for number in range(1, n_services + 1)
    ]

    counts = {t: max(1, round(rate * n_services)) for t, rate in SERVICE_ERRORS.items()}
    damaged = rng.sample(services, sum(counts.values()))
    for service in damaged[: counts["orphan_service"]]:
        unknown_id = f"C-{_highest_number(systems) + rng.randrange(1, 1000):04d}"
        label = _change(service, AZURE_SQL, service["service_id"], "client_id", unknown_id)
        labels.append({"error_type": "orphan_service", **label})
    for service in damaged[counts["orphan_service"] :]:
        birth = sql_clients[service["client_id"]]["date_of_birth"]
        before_birth = birth - timedelta(days=rng.randrange(1, 3650))
        label = _change(service, AZURE_SQL, service["service_id"], "service_date", before_birth)
        labels.append({"error_type": "invalid_service_date", **label})

    labels = pd.DataFrame(labels)
    labels.insert(1, "is_discrepancy", ~labels["error_type"].str.startswith("benign_"))

    return {
        "salesforce_contacts": pd.DataFrame(
            {
                "Client_ID__c": r["client_id"],
                "FirstName": r["first_name"],
                "LastName": r["last_name"],
                "Email": r["email"],
                "Birthdate": r["date_of_birth"],
                "Status__c": r["status"],
            }
            for r in systems[SALESFORCE].values()
        ),
        "sql_clients": pd.DataFrame(
            {
                "client_id": r["client_id"],
                "full_name": f"{r['first_name']} {r['last_name']}",
                "email": r["email"],
                "date_of_birth": r["date_of_birth"],
                "status": r["status"],
            }
            for r in sql_clients.values()
        ),
        "sql_services": pd.DataFrame(services),
        "labels": labels,
    }


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic records with labelled errors.")
    parser.add_argument("--clients", type=int, default=100)
    parser.add_argument("--services", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=Path("data/generated"))
    args = parser.parse_args()

    frames = generate(args.clients, args.services, args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, frame in frames.items():
        frame.to_csv(args.out / f"{name}.csv", index=False)
        print(f"{name}: {len(frame)} rows")


if __name__ == "__main__":
    main()
