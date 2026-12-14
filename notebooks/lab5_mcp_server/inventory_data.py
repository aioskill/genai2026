"""Synthetic Apache Log4j inventory for Lab 5."""

PACKAGE = "org.apache.logging.log4j:log4j-core"
PRODUCT_CPE = ["cpe", "2.3", "a", "apache", "log4j"]
SAVED_OBSERVED_AT = "2026-12-12T08:00:00+00:00"

SAVED_VERSIONS = {
    "mixed": {
        "demo-01": "2.14.1",
        "demo-02": "2.12.1",
        "demo-03": "2.14.0",
        "demo-04": "2.24.3",
    },
    "patched": {"demo-01": "2.24.3", "demo-02": "2.24.3"},
}

CURRENT_VERSIONS = {"demo-01": "2.14.1", "demo-02": "2.24.3"}

TELEMETRY_KEYS = {
    "maven": (PACKAGE, {"demo-01", "demo-04"}),
    "jar": ("log4j-core.jar", {"demo-01", "demo-02"}),
    "runtime": ("Apache Log4j Core", {"demo-03"}),
}

SBOM_COMPONENTS = {}
for snapshot, assets in SAVED_VERSIONS.items():
    SBOM_COMPONENTS[snapshot] = [
        (asset_id, f"cpe:2.3:a:apache:log4j:{version}:*:*:*:*:*:*:*")
        for asset_id, version in assets.items()
    ]
