"""SQLite schema and read-only queries for the synthetic Lab 5 inventory."""

import re
import sqlite3
from contextlib import closing
from functools import partial

from typing_extensions import TypedDict

from inventory_data import PACKAGE, SAVED_OBSERVED_AT, SAVED_VERSIONS, SBOM_COMPONENTS

SCHEMA_SQL = """
CREATE TABLE assets (asset_id TEXT PRIMARY KEY);
CREATE TABLE installed_software (
    asset_id TEXT REFERENCES assets(asset_id),
    package_name TEXT, file_name TEXT, version TEXT, observed_at TEXT
);
CREATE TABLE running_services (
    asset_id TEXT REFERENCES assets(asset_id),
    service_name TEXT, component_name TEXT, package_version TEXT, observed_at TEXT
);
CREATE TABLE sbom_components (
    asset_id TEXT REFERENCES assets(asset_id),
    cpe TEXT, version TEXT, observed_at TEXT
);
"""
SCHEMA_NOTES = (
    "Join evidence tables to assets by asset_id if needed. "
    "Installed software identifies packages by package_name or file_name. "
    "Running services report component_name and package_version. "
    "SBOM records use a CPE 2.3 product identifier with an installed version. "
    "All three evidence tables report the time of the saved observation."
)
EXPECTED_COLUMNS = ("asset_id", "version", "observed_at")
EVIDENCE_TABLES = {"installed_software", "running_services", "sbom_components"}
ALLOWED_TABLES = EVIDENCE_TABLES | {"assets"}
ALLOWED_FUNCTIONS = {"lower", "upper", "like", "glob", "instr", "substr", "trim", "replace",
                     "coalesce", "ifnull", "length", "nullif"}
MAX_ROWS = 100


class InventoryQueryResult(TypedDict):
    rows: list[dict[str, str]]
    evidence_tables: list[str]


def seed_inventory(connection: sqlite3.Connection, snapshot: str) -> None:
    versions = SAVED_VERSIONS[snapshot]
    connection.executescript(SCHEMA_SQL)
    connection.executemany("INSERT INTO assets VALUES (?)", [(key,) for key in versions])
    installed = []
    services = []
    for asset_id, version in versions.items():
        if asset_id in ("demo-01", "demo-04"):
            installed.append((asset_id, PACKAGE, "log4j-core.jar", version, SAVED_OBSERVED_AT))
        if asset_id == "demo-02":
            installed.append((asset_id, "Log4j Core JAR", "log4j-core.jar", version,
                              SAVED_OBSERVED_AT))
        if asset_id in ("demo-01", "demo-03"):
            services.append((asset_id, "orders-worker", "Apache Log4j Core", version,
                             SAVED_OBSERVED_AT))

    connection.executemany("INSERT INTO installed_software VALUES (?, ?, ?, ?, ?)", installed)
    connection.executemany("INSERT INTO running_services VALUES (?, ?, ?, ?, ?)", services)
    components = [
        (asset_id, cpe, versions[asset_id], SAVED_OBSERVED_AT)
        for asset_id, cpe in SBOM_COMPONENTS[snapshot]
    ]
    connection.executemany("INSERT INTO sbom_components VALUES (?, ?, ?, ?)", components)
    connection.commit()


def authorize_inventory_read(
    tables_read: set[str],
    action: int,
    name: str | None,
    detail: str | None,
    database: str | None,
    trigger: str | None,
) -> int:
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and database == "main" and name in ALLOWED_TABLES:
        tables_read.add(name)
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and detail in ALLOWED_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def validate_evidence(rows: list[tuple], snapshot: str) -> list[dict[str, str]]:
    versions = SAVED_VERSIONS[snapshot]
    evidence = []
    for asset_id, version, observed_at in rows:
        known_asset = asset_id in versions and version == versions[asset_id]
        if not known_asset or observed_at != SAVED_OBSERVED_AT:
            raise ValueError("Return the asset ID, version, and time from saved evidence.")
        evidence.append({"asset_id": asset_id, "version": version, "observed_at": observed_at})
    return evidence


def select_inventory_evidence(sql: str, snapshot: str) -> InventoryQueryResult:
    if len(sql) > 5000 or not re.match(r"^\s*(SELECT|WITH)\b", sql, re.IGNORECASE):
        raise ValueError("Supply one SQLite SELECT statement of at most 5000 characters.")

    tables_read: set[str] = set()
    authorizer = partial(authorize_inventory_read, tables_read)
    with closing(sqlite3.connect(":memory:")) as connection:
        seed_inventory(connection, snapshot)
        connection.execute("PRAGMA query_only = ON")
        connection.set_authorizer(authorizer)
        # Stop after the first 10,000 SQLite instructions.
        connection.set_progress_handler(lambda: 1, 10_000)
        try:
            cursor = connection.execute(sql)
            names = tuple(column[0] for column in cursor.description)
            if names != EXPECTED_COLUMNS:
                raise ValueError("Return exactly asset_id, version, and observed_at in that order.")
            rows = cursor.fetchmany(MAX_ROWS + 1)
        except sqlite3.Error as error:
            raise ValueError(f"Inventory SELECT rejected: {error}") from error

    if len(rows) > MAX_ROWS:
        raise ValueError("The inventory SELECT exceeded the 100-row limit.")
    evidence_tables = tables_read & EVIDENCE_TABLES
    if not evidence_tables:
        raise ValueError("The SELECT must read a saved evidence table.")

    evidence = validate_evidence(rows, snapshot)
    return {"rows": evidence, "evidence_tables": sorted(evidence_tables)}
