"""Tests du pilotage du moteur par la perception vidéo."""

from __future__ import annotations

import time

from backend.app.simulation.simulation import SimulationEngine


def _frame(
    t: float,
    speed: float,
    distance: float,
    risk: int = 0,
    speed_valid: bool = True,
) -> dict:
    return {
        "t": t,
        "speed_kmh": speed,
        "speed_valid": speed_valid,
        "lead_distance_m": distance,
        "relative_speed_mps": -2.0,
        "ttc_s": 4.0 if risk >= 2 else None,
        "risk": risk,
        "fcw": risk >= 2,
        "aeb": risk >= 3,
    }


def test_apply_vision_frame_publishes_can_and_metrics() -> None:
    engine = SimulationEngine(bus_name="vision_bus")
    try:
        applied = engine.apply_vision_frame(_frame(10.0, 101.5, 36.0, risk=2))

        assert engine.vision_mode is True
        assert applied["speed_kmh"] == 101.5
        assert engine.vcu.vehicle_speed_kmh == 101.5
        assert engine.vehicle_state["speed_kmh"] == 101.5
        assert engine.vehicle_state["target_speed_kmh"] == 101.5
        assert engine.adas.obstacle_distance_m == 36.0
        assert engine.adas.fcw_active is True
        assert engine.adas.aeb_active is False

        ids = [frame.id for frame in engine.bus.get_message_history()]
        assert 0x200 in ids and 0x100 in ids and 0x101 in ids
    finally:
        engine.stop()


def test_vision_acceleration_is_derived_between_frames() -> None:
    engine = SimulationEngine(bus_name="vision_accel_bus")
    try:
        engine.apply_vision_frame(_frame(0.0, 100.0, 50.0))
        applied = engine.apply_vision_frame(_frame(1.0, 103.0, 48.0))
        assert applied["acceleration_mps2"] == 3.0
        assert engine.vehicle_state["acceleration_mps2"] == 3.0
    finally:
        engine.stop()


def test_aeb_frame_brakes() -> None:
    engine = SimulationEngine(bus_name="vision_aeb_bus")
    try:
        engine.apply_vision_frame(_frame(0.0, 90.0, 12.0, risk=3))
        assert engine.adas.aeb_active is True
        assert engine.vcu.brake_pressure_bar > 0.0
        assert engine.vehicle_state["brake_pressure_bar"] > 0.0
    finally:
        engine.stop()


def test_invalid_speed_keeps_the_last_valid_value() -> None:
    engine = SimulationEngine(bus_name="vision_hold_bus")
    try:
        engine.apply_vision_frame(_frame(0.0, 100.0, 50.0))
        applied = engine.apply_vision_frame(
            _frame(1.0, 90.0, 48.0, speed_valid=False)
        )

        assert applied["speed_kmh"] == 100.0
        assert applied["speed_valid"] is False
        assert applied["speed_held"] is True
        # Une vitesse maintenue n'est pas un freinage : pas d'accélération dérivée.
        assert applied["acceleration_mps2"] == 0.0
        assert engine.vcu.vehicle_speed_kmh == 100.0
        assert engine.vehicle_state["speed_valid"] is False
        assert engine.vehicle_state["speed_held"] is True
    finally:
        engine.stop()


def test_invalid_speed_without_a_previous_measure_is_flagged() -> None:
    engine = SimulationEngine(bus_name="vision_no_measure_bus")
    try:
        applied = engine.apply_vision_frame(
            _frame(0.0, 90.0, 50.0, speed_valid=False)
        )

        assert applied["speed_kmh"] == 90.0
        assert applied["speed_valid"] is False
        # Rien à maintenir : la valeur est appliquée faute de mieux, mais signalée.
        assert applied["speed_held"] is False
        assert engine.vehicle_state["speed_valid"] is False
    finally:
        engine.stop()


def test_a_valid_frame_resumes_the_measured_speed() -> None:
    engine = SimulationEngine(bus_name="vision_resume_bus")
    try:
        engine.apply_vision_frame(_frame(0.0, 100.0, 50.0))
        engine.apply_vision_frame(_frame(1.0, 90.0, 48.0, speed_valid=False))
        applied = engine.apply_vision_frame(_frame(3.0, 96.0, 46.0))

        assert applied["speed_kmh"] == 96.0
        assert applied["speed_valid"] is True
        assert applied["speed_held"] is False
        # 100 km/h maintenus jusqu'à 3 s, puis 96 : -2 m/s².
        assert applied["acceleration_mps2"] == -2.0
        assert engine.vcu.vehicle_speed_kmh == 96.0
    finally:
        engine.stop()


def test_missing_speed_validity_is_trusted() -> None:
    """Un cache antérieur au contrôle n'a pas `speed_valid` : il reste valide."""
    engine = SimulationEngine(bus_name="vision_legacy_bus")
    try:
        frame = _frame(0.0, 104.0, 50.0)
        frame.pop("speed_valid")

        applied = engine.apply_vision_frame(frame)

        assert applied["speed_kmh"] == 104.0
        assert applied["speed_valid"] is True
        assert applied["speed_held"] is False
    finally:
        engine.stop()


def test_loop_keeps_video_metrics_while_running() -> None:
    engine = SimulationEngine(bus_name="vision_loop_bus")
    try:
        engine.start()
        time.sleep(0.1)
        engine.apply_vision_frame(_frame(0.0, 95.0, 42.0))
        time.sleep(0.3)

        # La boucle ne réintègre pas la physique : elle republie l'image.
        assert abs(engine.vcu.vehicle_speed_kmh - 95.0) < 0.01
        assert engine.adas.obstacle_distance_m == 42.0
    finally:
        engine.stop()


def test_disable_restores_previous_scenario() -> None:
    engine = SimulationEngine(bus_name="vision_restore_bus")
    try:
        engine.configure(target_speed_kmh=70.0, throttle_position_pct=25.0)
        engine.apply_vision_frame(_frame(0.0, 110.0, 30.0))
        assert engine.vcu.vehicle_speed_kmh == 110.0

        engine.enable_vision_mode(False)

        assert engine.vision_mode is False
        assert engine._vision_frame is None
        assert engine.config["target_speed_kmh"] == 70.0
        assert engine.vcu.target_speed_kmh == 70.0
        assert engine.vehicle_state["vision_mode"] is False
        assert engine.vehicle_state["target_speed_kmh"] == 70.0
        assert engine.vehicle_state["speed_valid"] is True
        assert engine.vehicle_state["speed_held"] is False
        assert engine._last_valid_speed_kmh is None
    finally:
        engine.stop()
