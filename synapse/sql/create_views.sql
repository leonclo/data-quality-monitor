-- Views over the data lake, for the Synapse serverless SQL pool ("Built-in").
-- Power BI reads these views as if they were ordinary tables.
--
-- Run each batch in order. Before running, replace <password>, <storage account> and
-- <file system> with your own values.

-- Parquet stores text as UTF-8, so the database uses a UTF-8 collation.
CREATE DATABASE quality_monitor COLLATE Latin1_General_100_BIN2_UTF8;
GO

USE quality_monitor;
GO

-- The database reads the lake as the Synapse workspace's managed identity, so a report
-- user needs access to the views only, not to the storage account. A master key must
-- exist before a credential can be stored.
CREATE MASTER KEY ENCRYPTION BY PASSWORD = '<password>';
GO

CREATE DATABASE SCOPED CREDENTIAL workspace_identity
WITH IDENTITY = 'Managed Identity';
GO

-- One place that says where the lake is. The views below give paths relative to it.
CREATE EXTERNAL DATA SOURCE lake
WITH (
    LOCATION = 'https://<storage account>.dfs.core.windows.net/<file system>',
    CREDENTIAL = workspace_identity
);
GO

-- Raw copies of the two source systems ------------------------------------------------

CREATE OR ALTER VIEW dbo.sql_clients AS
SELECT client_id, full_name, email, date_of_birth, status
FROM OPENROWSET(
    BULK 'raw/azure_sql/clients/*.parquet', DATA_SOURCE = 'lake', FORMAT = 'PARQUET'
) AS source;
GO

CREATE OR ALTER VIEW dbo.sql_services AS
SELECT service_id, client_id, service_type, service_date
FROM OPENROWSET(
    BULK 'raw/azure_sql/services/*.parquet', DATA_SOURCE = 'lake', FORMAT = 'PARQUET'
) AS source;
GO

-- The Salesforce extract holds the birth date as text; convert it to a date here.
CREATE OR ALTER VIEW dbo.salesforce_contacts AS
SELECT Client_ID__c, FirstName, LastName, Email, CAST(Birthdate AS DATE) AS Birthdate, Status__c
FROM OPENROWSET(
    BULK 'raw/salesforce/contacts/*.parquet', DATA_SOURCE = 'lake', FORMAT = 'PARQUET'
) AS source;
GO

-- Results written by the Python reconciliation ----------------------------------------

CREATE OR ALTER VIEW dbo.discrepancies AS
SELECT [check], record_type, record_id, field, salesforce_value, azure_sql_value
FROM OPENROWSET(
    BULK 'curated/discrepancies/*.parquet', DATA_SOURCE = 'lake', FORMAT = 'PARQUET'
) AS source;
GO

CREATE OR ALTER VIEW dbo.accuracy AS
SELECT [check], labelled, detected, correct, [precision], recall
FROM OPENROWSET(
    BULK 'curated/accuracy/*.parquet', DATA_SOURCE = 'lake', FORMAT = 'PARQUET'
) AS source;
GO

-- One row per client ------------------------------------------------------------------
-- Every client ID found in either system, which systems hold it, and how many
-- discrepancies were reported for it. This is the table a data quality rate is built on.

CREATE OR ALTER VIEW dbo.client_quality AS
WITH client_ids AS (
    SELECT client_id FROM dbo.sql_clients
    UNION
    SELECT Client_ID__c FROM dbo.salesforce_contacts
),
found AS (
    SELECT record_id, COUNT(*) AS discrepancies
    FROM dbo.discrepancies
    WHERE record_type = 'client'
    GROUP BY record_id
)
SELECT
    ids.client_id,
    COALESCE(clients.full_name, CONCAT(contacts.FirstName, ' ', contacts.LastName)) AS full_name,
    COALESCE(clients.status, contacts.Status__c) AS status,
    CASE WHEN clients.client_id IS NULL THEN 'No' ELSE 'Yes' END AS in_azure_sql,
    CASE WHEN contacts.Client_ID__c IS NULL THEN 'No' ELSE 'Yes' END AS in_salesforce,
    COALESCE(found.discrepancies, 0) AS discrepancies
FROM client_ids AS ids
LEFT JOIN dbo.sql_clients AS clients ON clients.client_id = ids.client_id
LEFT JOIN dbo.salesforce_contacts AS contacts ON contacts.Client_ID__c = ids.client_id
LEFT JOIN found ON found.record_id = ids.client_id;
GO

-- A check to run before loading services into Salesforce ------------------------------
-- A service can only be loaded if its client has a contact in Salesforce. This lists the
-- services that would be rejected, and why. It should match data/rejected/services.csv,
-- the rows Salesforce actually rejected.

CREATE OR ALTER VIEW dbo.services_without_contact AS
SELECT
    services.service_id,
    services.client_id,
    services.service_type,
    services.service_date,
    CASE
        WHEN clients.client_id IS NULL THEN 'Client not in Azure SQL'
        ELSE 'Client not in Salesforce'
    END AS reason
FROM dbo.sql_services AS services
LEFT JOIN dbo.salesforce_contacts AS contacts ON contacts.Client_ID__c = services.client_id
LEFT JOIN dbo.sql_clients AS clients ON clients.client_id = services.client_id
WHERE contacts.Client_ID__c IS NULL;
GO
