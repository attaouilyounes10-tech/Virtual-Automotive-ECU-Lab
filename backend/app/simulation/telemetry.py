"""Construction unique du payload télémétrie du simulateur.

Les 11 champs ne sont listés qu'ici, via `TelemetryResponse` : le modèle et la
construction ne peuvent donc pas diverger. `/api/telemetry` et
`/api/ws/live` partagent cette même construction.
"""

from pydantic import BaseModel, Field

from .simulation import SimulationEngine


class TelemetryResponse(BaseModel):
    """Telemetry data response.

    L'ordre de déclaration est l'ordre des clés du contrat partagé
    (`contracts/telemetry_payload.json`). Les bornes reprennent celles de
    l'API de configuration (`SimulationConfig`) et les niveaux de risque de
    l'ADAS (0 = aucun … 3 = élevé) : une valeur hors domaine lève une
    `ValidationError` au lieu de partir telle quelle vers les clients.
    """

    speed_kmh: float = Field(ge=0, le=300)
    target_speed_kmh: float = Field(ge=0, le=300)
    acceleration_mps2: float
    throttle_position_pct: float = Field(ge=0, le=100)
    brake_pressure_bar: float
    obstacle_detected: bool
    obstacle_distance_m: float = Field(ge=0, le=1000)
    relative_speed_mps: float = Field(ge=-100, le=100)
    collision_risk_level: int = Field(ge=0, le=3)
    fcw_active: bool
    aeb_active: bool


def build_telemetry_data(engine: SimulationEngine) -> TelemetryResponse:
    """Télémétrie de l'état courant du moteur.

    `vehicle_state` porte d'autres clés que la télémétrie : Pydantic ne retient
    que les champs déclarés dans `TelemetryResponse` et rejette une clé
    manquante.
    """
    # `throttle_position_pct` a une seule sémantique partout (télémétrie,
    # /api/status, trame VEHICLE_STATUS) : le couple réellement appliqué, qui
    # tombe à 0 quand l'AEB coupe le moteur. La pédale conducteur est exposée
    # séparément dans `driver_throttle_pct`.
    return TelemetryResponse.model_validate(
        engine.get_simulation_state()["vehicle_state"]
    )
