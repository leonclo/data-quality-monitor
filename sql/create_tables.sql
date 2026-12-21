CREATE TABLE clients (
    client_id       VARCHAR(10)             NOT NULL PRIMARY KEY,
    full_name       NVARCHAR(100)           NOT NULL,
    email           VARCHAR(255)            NULL,
    date_of_birth   DATE                    NULL,
    status          VARCHAR(20)             NOT NULL
);

CREATE TABLE services (
    service_id      VARCHAR(10)             NOT NULL PRIMARY KEY,
    client_id       VARCHAR(10)             NOT NULL,
    service_type    VARCHAR(50)             NOT NULL,
    service_date    DATE                    NOT NULL
);