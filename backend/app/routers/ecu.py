"""ECU status router — exposes per-ECU state via REST."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from typing import List, Optional

from ..api.dependencies import get_simulation_engine
from ..simulation.simulation import SimulationEngine

router = APIRouter()


class ECUStatusResponse(BaseModel):
    """Status summary for one ECU."""
    id: str
    type: str
    active: bool
    connected: bool
    last_message_time: float
    message_count: int
    priority: bool = False
    priority_reason: str = ""
    priority_score: int = 0
    extra: dict


class AllECUStatusResponse(BaseModel):
    ecus: List[ECUStatusResponse]


@router.get("/ecus/status", response_model=AllECUStatusResponse, tags=["ecus"])
async def get_all_ecu_status(engine: SimulationEngine = Depends(get_simulation_engine)):
    """Return the current status of all three ECUs (ADAS, VCU, Dashboard)."""
    adas = engine.adas.get_status()
    vcu = engine.vcu.get_status()
    dash = engine.dash.get_status()
    diag = engine.diag.get_status()

    def _to_response(raw: dict) -> ECUStatusResponse:
        return ECUStatusResponse(
            id=raw["id"],
            type=raw["type"],
            active=raw["active"],
            connected=raw["connected"],
            last_message_time=raw["last_message_time"],
            message_count=raw["message_count"],
            priority=raw.get("priority", False),
            priority_reason=raw.get("priority_reason", ""),
            priority_score=raw.get("priority_score", 0),
            extra={k: v for k, v in raw.items() if k not in
                  ("id", "type", "active", "connected", "last_message_time", "message_count",
                   "priority", "priority_reason", "priority_score")},
        )

    responses = [
        _to_response(adas),
        _to_response(vcu),
        _to_response(dash),
        _to_response(diag),
    ]

    # Un seul ECU est prioritaire à la fois : celui de plus haut score, et
    # seulement s'il est réellement en situation prioritaire. Les scores locaux
    # restent exposés, mais le drapeau `priority` ne désigne qu'un gagnant.
    top = max(responses, key=lambda r: r.priority_score)
    for response in responses:
        response.priority = response.id == top.id and top.priority_score > 0

    return AllECUStatusResponse(ecus=responses)


@router.get("/ecus/can/messages", tags=["ecus"])
async def get_dbc_messages(engine: SimulationEngine = Depends(get_simulation_engine)):
    """Return all CAN message definitions from the DBC file."""
    return {"messages": engine.dbc_loader.list_all_messages()}


@router.get("/ecus/priority", tags=["ecus"])
async def get_priority_ecu(engine: SimulationEngine = Depends(get_simulation_engine)):
    """Retourne l'ECU actuellement prioritaire et la raison."""
    statuses = [
        engine.adas.get_status(),
        engine.vcu.get_status(),
        engine.dash.get_status(),
        engine.diag.get_status(),
    ]
    candidates = [s for s in statuses if s.get("priority")]
    if candidates:
        top = max(candidates, key=lambda s: s.get("priority_score", 0))
    else:
        top = max(statuses, key=lambda s: s.get("priority_score", 0))
    return {
        "priority_ecu": top["id"],
        "priority_type": top["type"],
        "priority_reason": top.get("priority_reason", ""),
        "priority_score": top.get("priority_score", 0),
        "metric": top.get("priority_metric", ""),
    }
