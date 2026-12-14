"""Serve the read-only Lab 5 inventory over MCP stdio."""

from datetime import UTC, datetime

from mcp.server.fastmcp import FastMCP

from inventory_data import (
    CURRENT_VERSIONS,
    PACKAGE,
    PRODUCT_CPE,
    SAVED_OBSERVED_AT,
    SAVED_VERSIONS,
    SBOM_COMPONENTS,
    TELEMETRY_KEYS,
)
from inventory_sql import InventoryQueryResult, SCHEMA_NOTES, SCHEMA_SQL, select_inventory_evidence

app = FastMCP("lab-asset-inventory")


@app.tool()
def get_inventory_schema() -> dict[str, str]:
    """Return the approved SQLite inventory tables and the meaning of their columns."""
    return {"dialect": "SQLite", "schema": SCHEMA_SQL.strip(), "notes": SCHEMA_NOTES}


@app.tool()
def query_inventory_sql(sql: str, snapshot: str) -> InventoryQueryResult:
    """Run one read-only SELECT against saved inventory and return its evidence."""
    return select_inventory_evidence(sql, snapshot)


def format_saved_observation(asset_id: str, version: str) -> dict[str, str]:
    return {"asset_id": asset_id, "version": version, "observed_at": SAVED_OBSERVED_AT}


@app.tool()
def query_saved_sbom(cpe: str, snapshot: str) -> dict[str, list[dict[str, str]]]:
    """Read components from the saved SBOM by vendor and product."""
    identity = cpe.split(":")[:5]
    rows = []
    if identity == PRODUCT_CPE:
        for asset_id, component in SBOM_COMPONENTS[snapshot]:
            fields = component.split(":")
            if fields[:5] == identity:
                rows.append(format_saved_observation(asset_id, fields[5]))
    return {"rows": rows}


@app.tool()
def query_saved_software(
    probe: str, key: str, snapshot: str
) -> dict[str, list[dict[str, str]]]:
    """Search one type of saved software telemetry by its exact key."""
    expected_key, observed_assets = TELEMETRY_KEYS[probe]
    rows = []
    if key == expected_key:
        for asset_id, version in SAVED_VERSIONS[snapshot].items():
            if asset_id in observed_assets:
                rows.append(format_saved_observation(asset_id, version))
    return {"rows": rows}


@app.tool()
def read_installed_package(asset_id: str, package: str) -> dict[str, str | None]:
    """Return a fresh package version observation for a lab asset."""
    version = CURRENT_VERSIONS.get(asset_id) if package == PACKAGE else None
    observed_at = None
    if version is not None:
        observed_at = datetime.now(UTC).isoformat()
    return {"version": version, "observed_at": observed_at}


if __name__ == "__main__":
    app.run(transport="stdio")
