# Schemas

Two systems hold overlapping client data. The Azure SQL database stands in for a legacy
system, and Salesforce is the system its records are converted into. `client_id` is the
shared key.

All data is synthetic. Email addresses use the reserved `example.com` domain.

## Salesforce: `Contact`

| Field | Type | Notes |
|---|---|---|
| `Client_ID__c` | Text(10), External ID, Unique | Custom field. Format `C-0001`. |
| `FirstName` | Text | Standard field. |
| `LastName` | Text | Standard field, required by Salesforce. |
| `Email` | Email | Standard field. |
| `Birthdate` | Date | Standard field. |
| `Status__c` | Picklist | Custom field: `Active`, `Inactive`, `Closed`. |

## Salesforce: `Service__c`

A custom object. Each service belongs to one contact.

| Field | Type | Notes |
|---|---|---|
| `Service_ID__c` | Text(10), External ID, Unique | Format `S-00001`. |
| `Name` | Text | Standard field. Holds the service ID. |
| `Service_Type__c` | Picklist, restricted | The six service types. |
| `Service_Date__c` | Date | |
| `Contact__c` | Master-Detail(Contact) | The parent contact. A service cannot exist without one. |

## Azure SQL: `clients`

| Column | Type | Notes |
|---|---|---|
| `client_id` | VARCHAR(10), primary key | Format `C-0001`. |
| `full_name` | NVARCHAR(100) | First and last name in one column. |
| `email` | VARCHAR(255), nullable | |
| `date_of_birth` | DATE, nullable | |
| `status` | VARCHAR(20) | `Active`, `Inactive`, `Closed`. |

## Azure SQL: `services`

| Column | Type | Notes |
|---|---|---|
| `service_id` | VARCHAR(10), primary key | Format `S-00001`. |
| `client_id` | VARCHAR(10) | References `clients.client_id`, but with no foreign key constraint. |
| `service_type` | VARCHAR(50) | |
| `service_date` | DATE | |

There is deliberately no foreign key on `services.client_id`. Many operational systems
lack one, and it is what allows orphaned service records to exist.

## Field mapping

| Canonical field | Salesforce | Azure SQL |
|---|---|---|
| `client_id` | `Client_ID__c` | `clients.client_id` |
| `first_name`, `last_name` | `FirstName`, `LastName` | `clients.full_name` (joined with a space) |
| `email` | `Email` | `clients.email` |
| `date_of_birth` | `Birthdate` | `clients.date_of_birth` |
| `status` | `Status__c` | `clients.status` |

Services are loaded from Azure SQL into Salesforce:

| Azure SQL | Salesforce | Rule |
|---|---|---|
| `services.service_id` | `Service__c.Service_ID__c`, `Service__c.Name` | Copied. The load is an upsert on this field. |
| `services.client_id` | `Service__c.Contact__c` | Matched to the contact whose `Client_ID__c` is the same. |
| `services.service_type` | `Service__c.Service_Type__c` | Copied. Must be one of the picklist values. |
| `services.service_date` | `Service__c.Service_Date__c` | Copied, as `YYYY-MM-DD`. |

A service whose client has no contact in Salesforce is rejected by the load and written
to `data/rejected/services.csv` with the reason Salesforce gave.

## Injected errors

Each client receives at most one error, and each service at most one.

| Error type | What is injected | Where |
|---|---|---|
| `status_mismatch` | Status changed to a different value | Either system |
| `dob_mismatch` | Date of birth shifted by a day, a month, or a year | Either system |
| `name_mismatch` | Last name replaced with a different surname | Either system |
| `missing_email` | Email blanked | Either system |
| `email_mismatch` | Email replaced with a different address | Either system |
| `missing_record` | Client removed from one system | Either system |
| `duplicate_client` | Client copied under a second client ID | Either system |
| `orphan_service` | Service points at a client ID that does not exist | Azure SQL |
| `invalid_service_date` | Service dated before the client was born | Azure SQL |
| `benign_email_case` | Email upper-cased (not a real discrepancy) | Azure SQL |
| `benign_name_whitespace` | Trailing space added to the name (not a real discrepancy) | Azure SQL |

The two benign types are formatting differences that a detector should normalise away.
They exist to measure false positives.

## Ground-truth labels: `labels.csv`

One row per injected error.

| Column | Meaning |
|---|---|
| `error_type` | One of the types above. |
| `is_discrepancy` | `False` for the benign types, otherwise `True`. |
| `system` | The system whose data was changed: `salesforce` or `azure_sql`. |
| `record_id` | The client ID or service ID affected. |
| `field` | The canonical field changed. Blank for `missing_record`. |
| `original_value` | The value before the change. |
| `injected_value` | The value after the change. |

For `duplicate_client`, `record_id` is the duplicate's new ID and `original_value` is the
ID of the client it copies.
