# Data Quality Monitor

Two systems hold overlapping client records: Salesforce holds clients, and an Azure SQL
database holds clients and the services they received. The records sometimes disagree,
have missing fields, or contain duplicates. This project finds those discrepancies and
reports on them.

All data is synthetic. Errors are injected deliberately and labelled, so the detector's
accuracy can be measured rather than assumed.

## Pipeline

```
generate (Python)  ->  Salesforce          -+
                       Azure SQL Database  -+->  data lake  ->  reconcile (Python)
                                                                     |
                                                 Azure Synapse serverless SQL views
                                                                     |
                                                            Power BI dashboard
```

## Status

Work in progress.

- [x] Schemas and synthetic data generator with ground-truth labels
- [x] Salesforce load and extract
- [x] Azure SQL load
- [ ] Synapse copy pipeline
- [ ] Reconciliation and validation
- [ ] Synapse SQL views
- [ ] Power BI model and dashboard

## Run it

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"

python -m dqm.generate --clients 100 --services 500 --seed 42
pytest
```

The generator writes four CSV files to `data/generated/`: the Salesforce contacts, the
two Azure SQL tables, and the labels. See [docs/schema.md](docs/schema.md) for the
schemas, the field mapping, and the list of injected errors.
