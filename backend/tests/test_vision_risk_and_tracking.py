"""Tests ciblés de la stabilisation de classe et des seuils de risque vision."""

from __future__ import annotations

from backend.app.vision import analyzer


def _detection(label: str, confidence: float, box: list[int]) -> dict:
    return {"class": label, "confidence": confidence, "box": box}


def test_track_keeps_car_class_despite_noisy_truck_detections() -> None:
    tracker = analyzer.IoUTracker()
    box = [100, 100, 180, 150]

    tracks = tracker.update([_detection("car", 0.9, box)])
    track_id = tracks[0]["track_id"]

    # Quelques faux "truck" isolés ne doivent pas faire changer la classe.
    for label, confidence in [
        ("truck", 0.2),
        ("truck", 0.2),
        ("car", 0.9),
        ("truck", 0.2),
    ]:
        tracks = tracker.update([_detection(label, confidence, box)])

    assert tracks[0]["track_id"] == track_id
    assert tracks[0]["class"] == "car"


def test_track_switches_to_truck_after_durable_dominance() -> None:
    tracker = analyzer.IoUTracker()
    box = [100, 100, 180, 150]
    tracker.update([_detection("car", 0.9, box)])

    tracks = tracker.update([_detection("car", 0.9, box)])
    for _ in range(10):
        tracks = tracker.update([_detection("truck", 0.9, box)])

    assert tracks[0]["class"] == "truck"


def test_geometric_rule_reclassifies_small_car_like_truck() -> None:
    car_box = analyzer._correct_geometric_class("truck", 60, 40, 960, 540)
    real_truck = analyzer._correct_geometric_class("truck", 300, 250, 960, 540)

    assert car_box == "car"
    assert real_truck == "truck"


def test_risk_thresholds_use_distance_and_ttc() -> None:
    assert analyzer._risk_level(100.0, None) == 0
    assert analyzer._risk_level(30.0, None) == 2
    assert analyzer._risk_level(10.0, None) == 3
    assert analyzer._risk_level(100.0, 5.0) == 1
    assert analyzer._risk_level(100.0, 2.0) == 2
    assert analyzer._risk_level(100.0, 1.0) == 3


def test_risk_hysteresis_requires_margin_before_downgrade() -> None:
    # Niveau 3 : on reste rouge juste au-dessus du seuil de danger.
    assert analyzer._apply_risk_hysteresis(2, 3, 16.0, 1.3) == 3
    # Avec la marge distance + TTC, on peut redescendre à orange.
    assert analyzer._apply_risk_hysteresis(2, 3, 21.0, 2.0) == 2
