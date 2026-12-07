"""Diagnostic ECU Model.

Responsabilités :
- Surveiller l'activité du bus CAN (nombre de trames observées)
- Publier périodiquement la trame SYSTEM_DIAGNOSTICS (0x700)
- Exposer l'état de santé du réseau (uptime, dernier code défaut, erreurs)

Cet ECU ne participe pas à la dynamique du véhicule : il est en supervision
pure et n'est jamais prioritaire.
"""

from __future__ import annotations

import time
from typing import Dict, Any
from datetime import datetime

from ..canbus.bus import CANBus
from ..canbus.frame import CANFrame
from ..canbus.subscriber import CANSubscriber
from ..canbus.dbc_loader import CANDbcLoader


class Diagnostic_Ecu:
    """ECU de diagnostic du bus CAN."""

    CAN_ID_SYSTEM_DIAGNOSTICS = 0x700  # 1792
    ECU_ID = 0xF0
    PUBLISH_INTERVAL_S = 1.0
    MAX_ERROR_COUNT = 1023
    MAX_UPTIME_S = 268_435_455

    def __init__(self, ecus_id: str, can_bus: CANBus) -> None:
        self.ecus_id = ecus_id
        self.can_bus = can_bus
        self.dbc_loader = CANDbcLoader()
        self.dbc_loader.load()

        self.is_active = True
        self.last_message_time = datetime.now().timestamp()
        self.message_history = []

        # Métriques de supervision
        self.uptime_s = 0.0
        self.error_count = 0
        self.last_error_code = 0
        self.frames_observed = 0
        self.published_count = 0
        self._last_publish_uptime = 0.0
        # Publication déclenchée par l'activité du bus : l'interface pilote le
        # bus par `/vision/sync` sans démarrer la boucle de simulation, donc
        # `step()` n'est jamais appelé et 0x700 n'était jamais publié.
        self._last_activity_publish_ts = 0.0

        self.subscriber = CANSubscriber(
            subscriber_id=f"Diagnostic_ECU_{ecus_id}",
            callback=self._handle_can_message,
        )
        self.can_bus.add_subscriber(self.subscriber)

    def _handle_can_message(self, frame: CANFrame) -> None:
        """Observe chaque trame du bus (supervision passive)."""
        self.frames_observed += 1
        self.last_message_time = datetime.now().timestamp()
        self.message_history.append(frame)
        if len(self.message_history) > 100:
            self.message_history = self.message_history[-100:]

        # Heartbeat de supervision : tant que le bus vit, 0x700 est publié à
        # cadence fixe, même sans boucle de simulation. La trame 0x700
        # elle-même est ignorée pour ne pas récursionner.
        if frame.id != self.CAN_ID_SYSTEM_DIAGNOSTICS:
            self._publish_if_due()

    def _publish_if_due(self) -> None:
        """Publie SYSTEM_DIAGNOSTICS si le délai de supervision est écoulé."""
        now = time.monotonic()
        if (
            self.published_count
            and (now - self._last_activity_publish_ts) < self.PUBLISH_INTERVAL_S
        ):
            return
        self._last_activity_publish_ts = now
        self.publish_system_diagnostics()

    def step(self, delta_time: float) -> None:
        """Avance l'horloge de supervision et publie 0x700 à cadence fixe."""
        self.uptime_s += max(0.0, delta_time)
        if (
            self.published_count == 0
            or (self.uptime_s - self._last_publish_uptime) >= self.PUBLISH_INTERVAL_S
        ):
            self.publish_system_diagnostics()

    def publish_system_diagnostics(self) -> None:
        """Publie SYSTEM_DIAGNOSTICS (0x700) sur le bus."""
        try:
            signal_values = {
                "ECU_ID": self.ECU_ID,
                "Error_Code": self.last_error_code,
                "Error_Severity": 0,
                "Error_Count": min(self.error_count, self.MAX_ERROR_COUNT),
                "Uptime_s": int(self.uptime_s) % self.MAX_UPTIME_S,
            }
            encoded = self.dbc_loader.encode_message(
                self.CAN_ID_SYSTEM_DIAGNOSTICS, signal_values
            )
            frame = CANFrame(
                id=self.CAN_ID_SYSTEM_DIAGNOSTICS,
                data=encoded,
                dlc=len(encoded),
                is_rtr=False,
            )
            self.can_bus.publish(frame)
            self._last_publish_uptime = self.uptime_s
            self.published_count += 1
        except Exception as e:
            print(f"[Diagnostic_ECU_{self.ecus_id}] Erreur publication 0x700: {e}")

    def set_callback(self, callback_func) -> None:
        self.subscriber.set_callback(callback_func)

    def is_connected(self) -> bool:
        return self.is_active and self.can_bus is not None

    def get_message_history(self) -> list:
        return self.message_history.copy()

    def get_status(self) -> Dict[str, Any]:
        """Statut de supervision : jamais prioritaire."""
        return {
            "id": self.ecus_id,
            "type": "Diagnostic_ECU",
            "active": self.is_active,
            "connected": self.is_connected(),
            "last_message_time": self.last_message_time,
            "message_count": len(self.message_history),
            "uptime_s": round(self.uptime_s, 2),
            "error_count": self.error_count,
            "last_error_code": self.last_error_code,
            "frames_observed": self.frames_observed,
            "published_count": self.published_count,
            "priority": False,
            "priority_reason": "Supervision (pas prioritaire)",
            "priority_score": 0,
            "priority_metric": "error_count",
        }

    def reset_state(self) -> None:
        """Remet les compteurs de supervision à zéro."""
        self.uptime_s = 0.0
        self.error_count = 0
        self.last_error_code = 0
        self.frames_observed = 0
        self.published_count = 0
        self._last_publish_uptime = 0.0
        self._last_activity_publish_ts = 0.0
        self.message_history.clear()
