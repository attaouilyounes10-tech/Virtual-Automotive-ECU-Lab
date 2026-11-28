"""Shared pytest fixtures for all backend tests."""

import json
from pathlib import Path

import pytest
from backend.app.api.dependencies import reset_simulation_engine


@pytest.fixture(scope="session")
def telemetry_contract() -> dict:
    """Contrat du payload télémétrie, source unique de vérité partagée
    avec le frontend (`contracts/telemetry_payload.json`)."""
    contract_path = Path(__file__).resolve().parents[2] / "contracts" / "telemetry_payload.json"
    return json.loads(contract_path.read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def clean_simulation_engine():
    """Reset the singleton simulation engine before each test to prevent state leakage."""
    reset_simulation_engine()
    yield
    reset_simulation_engine()
