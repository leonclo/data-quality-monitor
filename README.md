# Data Quality Monitor

A small data conversion pipeline with reconciliation. Client and service records sit in an
Azure SQL database, which stands in for a legacy system. They are mapped to Salesforce
objects and loaded there. The project then compares the two systems and reports every
record that is missing, duplicated or different.

All data is synthetic. Errors are injected deliberately and labelled, so the accuracy of
the checks can be measured rather than assumed.

## Pipeline

```
generate (Python)
    |
    +--> Azure SQL Database (clients, services) --- Synapse pipeline ---+
    |                                                                   |
    +--> Salesforce (Contact, Service__c) --------- SOQL extract -------+
                                                                        v
                                                          data lake (Parquet, raw)
                                                                        |
                                                              reconcile (Python)
                                                                        |
                                                          data lake (Parquet, curated)
                                                                        |
                                                     Synapse serverless SQL views
                                                                        |
                                                                Power BI report
```

| Step | Where | What happens |
|---|---|---|
| Generate | `src/dqm/generate.py` | Creates clients and services, copies each client to both systems, injects errors and writes a label for each one. |
| Load | `src/dqm/azure_sql.py`, `src/dqm/salesforce.py` | Loads the source tables into Azure SQL. Upserts contacts and then services into Salesforce through the Bulk API, matching on external IDs so a load can be repeated safely. |
| Copy to the lake | `synapse/copy_azure_sql_to_lake.json`, `src/dqm/salesforce.py` | A Synapse pipeline copies the Azure SQL tables to the lake as Parquet. The Salesforce contacts are extracted with SOQL. |
| Reconcile | `src/dqm/reconcile.py` | Maps both systems to the same field names, compares them, and writes one row per discrepancy. |
| Score | `src/dqm/score.py` | Compares the discrepancies found with the labels and reports precision and recall for each check. |
| Model | `synapse/sql/create_views.sql` | Serverless SQL views over the lake for Power BI, including a per-client quality table and a check that predicts which services Salesforce will reject. |

## What it checks

| Check | Meaning |
|---|---|
| `status_mismatch`, `dob_mismatch`, `name_mismatch`, `email_mismatch` | Both systems hold the field, with different values. |
| `missing_email` | One system holds an email and the other holds none. |
| `missing_record` | A client exists in one system only. |
| `duplicate_client` | The same person is recorded twice in one system. |
| `orphan_service` | A service points at a client ID that does not exist. |
| `invalid_service_date` | A service is dated before its client was born. |

Differences in letter case and stray whitespace are not reported. The generator injects
those as well, to confirm the checks ignore them.

The reconciliation reports both values and does not decide which system is right. A
service whose client has no contact in Salesforce is rejected by the load, and the row is
saved to `data/rejected/` with the reason Salesforce gave.

## Results

On the generated data set of 100 clients and 500 services, 33 errors are injected along
with 10 harmless formatting differences. The checks report all 33 and none of the 10. The
test suite asserts this for two different random seeds.

The Salesforce load accepts 483 of the 500 services and rejects 17. Five are orphans in
the source. The other 12 belong to clients that exist in Azure SQL but have no contact in
Salesforce, so there is no parent record to attach them to.

That figure describes clean synthetic errors. Real data would be messier, and a measured
precision and recall is what would show where the checks fall short.

## Report

One Power BI page over the Synapse views: the share of clients with no discrepancy, the
discrepancies by check, the detail of each one, and the accuracy of each check. It is
saved as a Power BI project in `powerbi/`, so the model and its measures are readable as
text.

![Power BI report](docs/report.png)

## Run it

Tests need no cloud accounts:

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
pytest
```

The full pipeline needs a Salesforce org, an Azure SQL database and a Synapse workspace.
Copy `.env.example` to `.env`, fill it in, sign in with `az login`, and create the tables
with `sql/create_tables.sql`. The Salesforce objects and fields are listed in
[docs/schema.md](docs/schema.md).

```
python -m dqm.generate              # write the synthetic data to data/generated/
python -m dqm.azure_sql             # load clients and services into Azure SQL
python -m dqm.salesforce load       # upsert contacts, then services, into Salesforce
python -m dqm.salesforce extract    # copy the Salesforce contacts to the lake
```

Run the `copy_azure_sql_to_lake` pipeline in Synapse, then:

```
python -m dqm.reconcile             # write the discrepancies to the lake
python -m dqm.score                 # compare them with the labels
```

Last, run `synapse/sql/create_views.sql` in the serverless SQL pool and point Power BI at
the `quality_monitor` database.

## Status

- [x] Schemas and synthetic data generator with ground-truth labels
- [x] Azure SQL load
- [x] Salesforce contact load and extract
- [x] Synapse copy pipeline
- [x] Reconciliation checks and accuracy scoring, with tests and CI
- [x] Services loaded into Salesforce
- [x] Synapse SQL views
- [x] Power BI report

## Limits

- The volume is small because a Salesforce Developer Edition org stores about 5 MB.
- Each run overwrites the files in the lake, so there is no history of earlier runs.
- The Azure SQL loader signs in with a SQL login. A production pipeline would use a
  managed identity, as the Synapse pipeline here does.
- The report connects with the workspace's SQL admin login. Beyond a demo it would use a
  read-only login.
