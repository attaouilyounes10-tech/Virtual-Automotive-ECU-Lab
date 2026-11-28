"""Simulation control and monitoring router."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from typing import Optional, List

from ..api.dependencies import get_simulation_engine
from ..simulation.simulation import SimulationEngine
from ..simulation.telemetry import TelemetryResponse, build_telemetry_data

router = APIRouter()


# ============================================================================
# PYDANTIC MODELS
# ============================================================================

class SimulationConfig(BaseModel):
    """Configuration model for simulation parameters."""
    target_speed_kmh: Optional[float] = Field(None, ge=0, le=300, description="Target vehicle speed in km/h")
    throttle_position_pct: Optional[float] = Field(None, ge=0, le=100, description="Throttle position percentage")
    obstacle_detected: Optional[bool] = Field(None, description="Whether an obstacle is detected")
    obstacle_distance_m: Optional[float] = Field(None, ge=0, le=1000, description="Distance to obstacle in meters")
    relative_speed_mps: Optional[float] = Field(None, ge=-100, le=100, description="Relative speed of obstacle in m/s")


class SimulationStatus(BaseModel):
    """Current simulation status model."""
    running: bool
    paused: bool
    vision_mode: bool = False
    current_time: float
    elapsed_time: float
    vehicle_state: dict


class CANFrameResponse(BaseModel):
    """CAN frame response model."""
    id: int
    data: str  # hex string
    dlc: int
    is_rtr: bool
    timestamp: float
    decoded: Optional[dict] = None


class CANFramesResponse(BaseModel):
    """Response model for CAN frames list."""
    frames: List[CANFrameResponse]
    total: int


class SimulationControlResponse(BaseModel):
    """Response model for simulation control operations."""
    success: bool
    message: str
    state: Optional[SimulationStatus] = None


# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def get_engine_state(engine: SimulationEngine) -> SimulationStatus:
    """Get formatted engine state."""
    state = engine.get_simulation_state()
    return SimulationStatus(
        running=state['is_running'],
        paused=state['is_paused'],
        vision_mode=state.get('vision_mode', False),
        current_time=state['current_time'],
        elapsed_time=state['elapsed_time'],
        vehicle_state=state['vehicle_state']
    )


def frame_to_response(frame) -> CANFrameResponse:
    """Convert CAN frame to response model."""
    return CANFrameResponse(
        id=frame.id,
        data=frame.data.hex(),
        dlc=frame.dlc,
        is_rtr=frame.is_rtr,
        timestamp=frame.timestamp
    )


# ============================================================================
# ENDPOINTS
# ============================================================================

@router.get("/status", response_model=SimulationStatus, tags=["simulation"])
async def get_simulation_status(engine: SimulationEngine = Depends(get_simulation_engine)):
    """
    Get the current simulation status including engine state and vehicle telemetry.
    """
    return get_engine_state(engine)


@router.get("/telemetry", response_model=TelemetryResponse, tags=["simulation"])
async def get_telemetry(engine: SimulationEngine = Depends(get_simulation_engine)):
    """
    Get current vehicle telemetry data.
    Returns key vehicle parameters including speed, acceleration, and ADAS status.
    """
    return build_telemetry_data(engine)


@router.get("/can/frames", response_model=CANFramesResponse, tags=["simulation"])
async def get_can_frames(
    limit: int = 100,
    engine: SimulationEngine = Depends(get_simulation_engine)
):
    """
    Get recent CAN frames from the bus.
    """
    history = engine.bus.get_message_history()
    # Get the last 'limit' frames
    frames = history[-limit:] if limit > 0 else history

    responses = []
    for f in frames:
        resp = frame_to_response(f)
        try:
            decoded = engine.dbc_loader.decode_can_frame(f.id, f.data)
            resp.decoded = decoded.get("signals", {})
        except Exception:
            resp.decoded = None
        responses.append(resp)

    return CANFramesResponse(
        frames=responses,
        total=len(history)
    )


@router.get("/can/diagnostics", tags=["simulation"])
async def get_can_diagnostics(
    engine: SimulationEngine = Depends(get_simulation_engine)
):
    """Diagnostics de type CANalyzer : compteurs par message, débit, charge bus, erreurs."""
    history = engine.bus.get_message_history()
    now = history[-1].timestamp if history else 0.0
    window = 1.0
    recent = [f for f in history if now - f.timestamp <= window]

    # Comptage par identifiant
    per_id: dict = {}
    for frame in history:
        entry = per_id.setdefault(frame.id, {"id": frame.id, "count": 0, "last_timestamp": frame.timestamp})
        entry["count"] += 1
        entry["last_timestamp"] = frame.timestamp

    # Enrichir avec les définitions DBC
    dbc_messages = {m["frame_id"]: m for m in engine.dbc_loader.list_all_messages()}
    per_message = []
    for fid, entry in per_id.items():
        meta = dbc_messages.get(fid, {})
        recent_count = sum(1 for f in recent if f.id == fid)
        per_message.append({
            "id": fid,
            "hex_id": f"0x{fid:03X}",
            "name": meta.get("name", "hors DBC"),
            "sender": meta.get("sender", "—"),
            "count": entry["count"],
            "rate_hz": recent_count,
            "dlc": meta.get("dlc", 0),
            "last_timestamp": entry["last_timestamp"],
        })
    per_message.sort(key=lambda m: m["id"])

    # Comptage par émetteur
    per_sender: dict = {}
    for m in per_message:
        per_sender[m["sender"]] = per_sender.get(m["sender"], 0) + m["count"]

    # Charge de bus approximative (bitrate 500 kbps)
    bits = sum(f.dlc * 8 + 47 for f in recent)  # 47 bits overhead par trame
    bus_load_percent = round(min(100.0, bits / 5000.0), 2)  # 5000 bits/s window*... simplifié

    return {
        "total_frames": len(history),
        "frames_last_second": len(recent),
        "per_message": per_message,
        "per_sender": per_sender,
        "bus_load_percent": bus_load_percent,
        "bus_error": str(engine.bus.get_bus_error()) if engine.bus.get_bus_error() else None,
        "subscriber_count": len(engine.bus.get_subscribers()),
    }


@router.post("/simulation/start", response_model=SimulationControlResponse, tags=["simulation"])
async def start_simulation(engine: SimulationEngine = Depends(get_simulation_engine)):
    """
    Start the simulation engine.
    """
    if engine.is_running:
        return SimulationControlResponse(
            success=False,
            message="Simulation is already running",
            state=get_engine_state(engine)
        )

    engine.start()
    return SimulationControlResponse(
        success=True,
        message="Simulation started successfully",
        state=get_engine_state(engine)
    )


@router.post("/simulation/stop", response_model=SimulationControlResponse, tags=["simulation"])
async def stop_simulation(engine: SimulationEngine = Depends(get_simulation_engine)):
    """
    Stop the simulation engine.
    """
    if not engine.is_running:
        return SimulationControlResponse(
            success=False,
            message="Simulation is not running",
            state=get_engine_state(engine)
        )

    engine.stop()
    return SimulationControlResponse(
        success=True,
        message="Simulation stopped successfully",
        state=get_engine_state(engine)
    )


@router.post("/simulation/pause", response_model=SimulationControlResponse, tags=["simulation"])
async def pause_simulation(engine: SimulationEngine = Depends(get_simulation_engine)):
    """
    Pause the simulation engine.
    """
    if not engine.is_running:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot pause: simulation is not running"
        )

    if engine.is_paused:
        return SimulationControlResponse(
            success=False,
            message="Simulation is already paused",
            state=get_engine_state(engine)
        )

    engine.pause()
    return SimulationControlResponse(
        success=True,
        message="Simulation paused successfully",
        state=get_engine_state(engine)
    )


@router.post("/simulation/resume", response_model=SimulationControlResponse, tags=["simulation"])
async def resume_simulation(engine: SimulationEngine = Depends(get_simulation_engine)):
    """
    Resume the simulation engine from paused state.
    """
    if not engine.is_running:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot resume: simulation is not running"
        )

    if not engine.is_paused:
        return SimulationControlResponse(
            success=False,
            message="Simulation is not paused",
            state=get_engine_state(engine)
        )

    engine.resume()
    return SimulationControlResponse(
        success=True,
        message="Simulation resumed successfully",
        state=get_engine_state(engine)
    )


@router.post("/simulation/reset", response_model=SimulationControlResponse, tags=["simulation"])
async def reset_simulation(engine: SimulationEngine = Depends(get_simulation_engine)):
    """
    Reset the simulation to initial state.
    """
    if engine.is_running:
        engine.reset()
    else:
        engine.start()

    return SimulationControlResponse(
        success=True,
        message="Simulation reset successfully",
        state=get_engine_state(engine)
    )


@router.post("/simulation/config", response_model=SimulationControlResponse, tags=["simulation"])
async def configure_simulation(
    config: SimulationConfig,
    engine: SimulationEngine = Depends(get_simulation_engine)
):
    """
    Configure simulation parameters.
    """
    # La configuration est appliquée et mémorisée par le moteur (sous son
    # verrou), afin qu'elle survive à un /simulation/start et ne course pas la
    # boucle de simulation.
    updated = engine.configure(
        target_speed_kmh=config.target_speed_kmh,
        throttle_position_pct=config.throttle_position_pct,
        obstacle_detected=config.obstacle_detected,
        obstacle_distance_m=config.obstacle_distance_m,
        relative_speed_mps=config.relative_speed_mps,
    )

    message = f"Configuration updated: {', '.join(updated)}" if updated else "No configuration changes"

    return SimulationControlResponse(
        success=True,
        message=message,
        state=get_engine_state(engine)
    )