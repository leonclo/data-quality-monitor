"""Read and write Parquet files in the Azure data lake.

Signs in with whichever Azure identity is available locally, normally `az login`.
The storage account and file system are read from .env; see .env.example.
"""

import io
import os

import pandas as pd
from azure.identity import DefaultAzureCredential
from azure.storage.filedatalake import DataLakeServiceClient
from dotenv import load_dotenv

# Where each file lives. `raw` holds copies of the source systems, untouched;
# `curated` holds what this project works out from them.
CONTACTS = "raw/salesforce/contacts/contacts.parquet"
CLIENTS = "raw/azure_sql/clients/clients.parquet"
SERVICES = "raw/azure_sql/services/services.parquet"
DISCREPANCIES = "curated/discrepancies/discrepancies.parquet"
ACCURACY = "curated/accuracy/accuracy.parquet"


def _file(path):
    load_dotenv()
    service = DataLakeServiceClient(
        f"https://{os.environ['AZURE_STORAGE_ACCOUNT']}.dfs.core.windows.net",
        credential=DefaultAzureCredential(),
    )
    return service.get_file_system_client(os.environ["AZURE_FILE_SYSTEM"]).get_file_client(path)


def read_parquet(path):
    return pd.read_parquet(io.BytesIO(_file(path).download_file().readall()))


def write_parquet(frame, path):
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    _file(path).upload_data(buffer.getvalue(), overwrite=True)
