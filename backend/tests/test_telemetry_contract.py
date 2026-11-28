"""Contrat du payload télémétrie, partagé avec le frontend.

Le fichier `contracts/telemetry_payload.json` est la référence commune (fixture
`telemetry_contract`) : ces tests vérifient que les réponses réelles du backend
exposent exactement ces champs, et que `TelemetryResponse` refuse une valeur
hors domaine ou un champ manquant. Côté frontend, `telemetryContract.test.ts`
compare le même fichier au type `TelemetryResponse`.
"""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.main import app
from backend.app.routers.websocket import build_telemetry_payload
from backend.app.simulation.simulation import SimulationEngine
from backend.app.simulation.telemetry import TelemetryResponse, build_telemetry_data


def _valid_telemetry() -> dict:
    """Payload télémétrie valide, base des tests de validation."""
    return build_telemetry_data(SimulationEngine()).model_dump()


def test_ws_payload_matches_contract(telemetry_contract):
    """Le payload WebSocket expose exactement les clés du contrat."""
    payload = build_telemetry_payload(SimulationEngine())

    assert set(payload) == set(telemetry_contract["envelope_keys"])
    assert list(payload["data"]) == telemetry_contract["data_keys"]

    # Un datetime naïf (ancien `datetime.utcnow()`) n'a pas de tzinfo : il
    # casserait ici au lieu de faire diverger silencieusement l'heure affichée.
    timestamp = datetime.fromisoformat(payload["timestamp"])
    assert timestamp.tzinfo is not None, "timestamp WebSocket sans fuseau horaire"
    assert timestamp.utcoffset() == timedelta(0), "timestamp WebSocket hors UTC"


def test_rest_telemetry_matches_contract(telemetry_contract):
    """`GET /api/telemetry` expose exactement les clés du contrat."""
    body = TestClient(app).get("/api/telemetry").json()

    assert list(body) == telemetry_contract["data_keys"]


@pytest.mark.parametrize(
    "field, value",
    [
        ("speed_kmh", -1.0),
        ("speed_kmh", 301.0),
        ("target_speed_kmh", -0.1),
        ("target_speed_kmh", 300.5),
        ("throttle_position_pct", -1.0),
        ("throttle_position_pct", 100.5),
        ("obstacle_distance_m", -0.1),
        ("obstacle_distance_m", 1001.0),
        ("relative_speed_mps", -101.0),
        ("relative_speed_mps", 101.0),
        ("collision_risk_level", -1),
        ("collision_risk_level", 4),
    ],
)
def test_telemetry_rejects_out_of_range_value(field, value):
    """Une valeur hors domaine est refusée au lieu d'être diffusée."""
    payload = _valid_telemetry()
    payload[field] = value

    with pytest.raises(ValidationError, match=field):
        TelemetryResponse(**payload)


def test_telemetry_accepts_boundary_values():
    """Les bornes elles-mêmes restent valides (pas d'exclusion accidentelle)."""
    payload = _valid_telemetry()
    payload.update(
        speed_kmh=300.0,
        target_speed_kmh=300.0,
        throttle_position_pct=100.0,
        obstacle_distance_m=1000.0,
        relative_speed_mps=-100.0,
        collision_risk_level=3,
    )

    assert TelemetryResponse(**payload).collision_risk_level == 3


def test_telemetry_rejects_missing_field(telemetry_contract):
    """Chaque champ du contrat est obligatoire dans `TelemetryResponse`."""
    for field in telemetry_contract["data_keys"]:
        payload = _valid_telemetry()
        payload.pop(field)

        with pytest.raises(ValidationError, match=field):
            TelemetryResponse(**payload)
