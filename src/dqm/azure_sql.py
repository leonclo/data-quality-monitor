"""Load the generated clients and services into Azure SQL.

    python -m dqm.azure_sql

The tables must already exist; their definitions are in sql/create_tables.sql.
Credentials are read from a .env file; see .env.example.
"""

import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from mssql_python import connect as sql_connect

GENERATED = Path("data/generated")
TABLES = {"clients": "sql_clients.csv", "services": "sql_services.csv"}


def connect():
    load_dotenv()
    # Braces let the password contain ";" or "="; a "}" inside braces is written "}}".
    password = os.environ["AZURE_SQL_PASSWORD"].replace("}", "}}")
    return sql_connect(
        f"Server=tcp:{os.environ['AZURE_SQL_SERVER']},1433;"
        f"Database={os.environ['AZURE_SQL_DATABASE']};"
        f"Uid={os.environ['AZURE_SQL_USER']};"
        f"Pwd={{{password}}};"
        "Encrypt=yes;TrustServerCertificate=no;"
    )


def load_table(connection, table, rows):
    """Replace the contents of a table with the rows of a DataFrame."""
    columns = list(rows.columns)
    insert = (
        f"INSERT INTO {table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(f'%({column})s' for column in columns)})"
    )
    # SQL Server expects None for a blank value; pandas reads blanks as NaN.
    records = rows.astype(object).where(rows.notna(), None).to_dict("records")

    # Delete and insert commit together, so a failed load leaves the old rows in place.
    cursor = connection.cursor()
    cursor.execute(f"DELETE FROM {table}")
    cursor.executemany(insert, records)
    connection.commit()


def main():
    connection = connect()
    for table, filename in TABLES.items():
        rows = pd.read_csv(GENERATED / filename, dtype=str)
        load_table(connection, table, rows)
        print(f"{table}: {len(rows)} rows loaded")
    connection.close()


if __name__ == "__main__":
    main()
