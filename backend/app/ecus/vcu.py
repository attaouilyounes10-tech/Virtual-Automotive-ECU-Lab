"""Vehicle Control ECU (VCU) Model.

Responsabilités :
- Source de vérité de la dynamique longitudinale du véhicule
- Régulation PI de la vitesse vers la vitesse cible
- Modèle physique : traînée aérodynamique, résistance au roulement, saturation
- Traitement des BRAKE_COMMAND (0x201) provenant de l'ADAS ECU (AEB)
- Priorité du freinage d'urgence : coupure du couple moteur (override pédale)
- Publication de la trame VEHICLE_STATUS (0x200)

Interfaces :
- CAN Bus pour la publication et la réception de trames
- DBC Loader pour l'encodage/décodage des signaux selon vael_can.dbc
"""

from __future__ import annotations
import math
import time
from typing import Dict, Any
from datetime import datetime
from ..canbus.bus import CANBus
from ..canbus.frame import CANFrame
from ..canbus.subscriber import CANSubscriber
from ..canbus.dbc_loader import CANDbcLoader


class VCU_Ecu:
    """Vehicle Control ECU implementation."""

    # Identifiants CAN (cohérence Phase 1 et Phase 2)
    CAN_ID_VEHICLE_STATUS = 0x200   # 512
    CAN_ID_BRAKE_COMMAND = 0x201    # 513

    # ------------------------------------------------------------------
    # Modèle dynamique longitudinal
    # ------------------------------------------------------------------
    VEHICLE_MASS_KG = 1500.0
    GRAVITY_MPS2 = 9.81
    AIR_DENSITY_KG_M3 = 1.225
    DRAG_COEFFICIENT = 0.32
    FRONTAL_AREA_M2 = 2.2
    ROLLING_RESISTANCE_COEFF = 0.015

    # Capacité motrice : force maximale et puissance limitée (vitesse limite
    # naturelle en plus de la saturation explicite).
    MAX_DRIVE_FORCE_N = 4500.0
    ENGINE_MAX_POWER_W = 110_000.0
    MAX_SPEED_KMH = 220.0

    # Régulation PI de la vitesse (sortie : accélération désirée, m/s²).
    SPEED_KP = 1.5
    SPEED_KI = 0.4
    SPEED_KD = 0.0
    PID_INTEGRAL_LIMIT = 1.5

    # Une commande de freinage cesse d'être appliquée si elle n'est pas
    # rafraîchie par l'ADAS (évite un freinage « collé »).
    BRAKE_COMMAND_TIMEOUT_S = 0.4
    BRAKE_FORCE_PER_BAR = 400.0
    MAX_BRAKE_PRESSURE_BAR = 40.95

    def __init__(self, ecus_id: str, can_bus: CANBus) -> None:
        """
        Initialise l'ECU VCU.

        Args:
            ecus_id: Identifiant unique de cet ECU
            can_bus: Instance du bus CAN pour communiquer avec les autres ECUs
        """
        self.ecus_id = ecus_id
        self.can_bus = can_bus
        self.dbc_loader = CANDbcLoader()
        self.dbc_loader.load()

        self.is_active = True
        self.last_message_time = datetime.now().timestamp()
        self.message_history = []  # Historique des messages reçus

        # Entrées conducteur / consigne
        self.vehicle_speed_kmh = 0.0
        self.target_speed_kmh = 0.0
        self.acceleration_mps2 = 0.0
        self.throttle_position_pct = 0.0
        self.effective_throttle_pct = 0.0

        # Freinage (reçu de l'ADAS via BRAKE_COMMAND)
        self.brake_pressure_bar = 0.0
        self.brake_force_n = 0.0
        self.brake_request_active = False
        self._last_brake_command_ts = 0.0

        # Régulateur PI
        self._speed_integral = 0.0
        self._last_speed_error = 0.0

        # Enregistre cet ECU comme abonné au bus CAN
        self.subscriber = CANSubscriber(
            subscriber_id=f"VCU_{ecus_id}",
            callback=self._handle_can_message,
        )
        self.can_bus.add_subscriber(self.subscriber)

    # ------------------------------------------------------------------
    # Réception CAN
    # ------------------------------------------------------------------

    def _handle_can_message(self, frame: CANFrame) -> None:
        """
        Traite les messages CAN reçus sur le bus.
        L'ECU VCU écoute principalement BRAKE_COMMAND (0x201).
        """
        self.message_history.append(frame)
        self.last_message_time = datetime.now().timestamp()

        try:
            decoded = self.dbc_loader.decode_can_frame(frame.id, frame.data)
            signals = decoded.get("signals", {})

            if frame.id == self.CAN_ID_BRAKE_COMMAND:
                self._process_brake_command(signals)

        except Exception as e:
            print(f"[VCU_{self.ecus_id}] Erreur décodage message 0x{frame.id:03X}: {e}")

    def _process_brake_command(self, signals: Dict[str, Any]) -> None:
        """
        Traite une commande de freinage reçue (BRAKE_COMMAND 0x201).

        L'AEB est prioritaire sur la pédale : le couple moteur est coupé et la
        décélération est appliquée par le modèle dynamique au tick suivant.
        """
        brake_request = int(signals.get("Brake_Request", 0))
        brake_force_n = float(signals.get("Brake_Force_N", 0))

        if brake_request == 1:
            self.brake_request_active = True
            self.brake_force_n = max(0.0, min(brake_force_n, 40_000.0))
            self._last_brake_command_ts = time.monotonic()
            self.brake_pressure_bar = min(
                self.brake_force_n / self.BRAKE_FORCE_PER_BAR,
                self.MAX_BRAKE_PRESSURE_BAR,
            )
            # Accélération attendue immédiatement visible (avant le prochain tick).
            self.acceleration_mps2 = -min(
                self.brake_force_n / self.VEHICLE_MASS_KG,
                20.0,
            )
        else:
            self.brake_request_active = False
            self.brake_force_n = 0.0
            self.brake_pressure_bar = 0.0

    # ------------------------------------------------------------------
    # Entrées conducteur et dynamique
    # ------------------------------------------------------------------

    def set_driver_inputs(
        self,
        target_speed_kmh: float,
        throttle_position_pct: float,
    ) -> None:
        """Reçoit la consigne de vitesse et la position de pédale du conducteur."""
        self.target_speed_kmh = max(0.0, target_speed_kmh)
        self.throttle_position_pct = max(0.0, min(100.0, throttle_position_pct))

    def step(self, delta_time: float) -> None:
        """Intègre un pas de dynamique longitudinale et publie VEHICLE_STATUS.

        Le VCU est la seule source de la vitesse : le moteur de simulation ne
        fait que lui fournir les entrées conducteur et lire son état.
        """
        dt = max(0.0, min(delta_time, 0.2))
        now = time.monotonic()

        # Une commande de freinage non rafraîchie est relâchée.
        if (
            self.brake_request_active
            and (now - self._last_brake_command_ts) > self.BRAKE_COMMAND_TIMEOUT_S
        ):
            self.brake_request_active = False
            self.brake_force_n = 0.0

        speed_ms = max(0.0, self.vehicle_speed_kmh) / 3.6

        # Forces résistives : traînée aérodynamique + résistance au roulement.
        drag_force = (
            0.5
            * self.AIR_DENSITY_KG_M3
            * self.DRAG_COEFFICIENT
            * self.FRONTAL_AREA_M2
            * speed_ms
            * speed_ms
        )
        rolling_force = (
            self.ROLLING_RESISTANCE_COEFF * self.VEHICLE_MASS_KG * self.GRAVITY_MPS2
            if speed_ms > 0.05
            else 0.0
        )

        if self.brake_request_active:
            # Override AEB : couple moteur coupé, freinage prioritaire.
            self.effective_throttle_pct = 0.0
            drive_force = 0.0
            net_force = -self.brake_force_n - drag_force - rolling_force
        else:
            target_ms = max(0.0, self.target_speed_kmh) / 3.6
            error = target_ms - speed_ms

            # Intégrateur borné (anti-windup simple).
            self._speed_integral += error * dt
            self._speed_integral = max(
                -self.PID_INTEGRAL_LIMIT,
                min(self.PID_INTEGRAL_LIMIT, self._speed_integral),
            )
            derivative = (error - self._last_speed_error) / dt if dt > 0 else 0.0
            self._last_speed_error = error

            desired_accel = (
                self.SPEED_KP * error
                + self.SPEED_KI * self._speed_integral
                + self.SPEED_KD * derivative
            )
            desired_force = self.VEHICLE_MASS_KG * desired_accel

            # Saturation : force maximale, puissance limitée et pédale.
            pedal_force = self.MAX_DRIVE_FORCE_N * (self.throttle_position_pct / 100.0)
            power_force = self.ENGINE_MAX_POWER_W / max(speed_ms, 1.0)
            max_force = max(0.0, min(self.MAX_DRIVE_FORCE_N, power_force, pedal_force))
            drive_force = max(0.0, min(desired_force, max_force))
            self.effective_throttle_pct = (
                (drive_force / self.MAX_DRIVE_FORCE_N) * 100.0
                if self.MAX_DRIVE_FORCE_N > 0
                else 0.0
            )

            net_force = drive_force - drag_force - rolling_force
            # Pression de frein relâchée progressivement sans commande active.
            self.brake_pressure_bar = max(0.0, self.brake_pressure_bar - 8.0 * dt)

        acceleration = net_force / self.VEHICLE_MASS_KG
        new_speed_ms = speed_ms + acceleration * dt

        if new_speed_ms <= 0.0:
            new_speed_ms = 0.0
            acceleration = 0.0

        # Saturation explicite de la vitesse maximale.
        max_speed_ms = self.MAX_SPEED_KMH / 3.6
        if new_speed_ms > max_speed_ms:
            new_speed_ms = max_speed_ms
            acceleration = min(acceleration, 0.0)

        self.vehicle_speed_kmh = min(new_speed_ms * 3.6, self.MAX_SPEED_KMH)
        self.acceleration_mps2 = round(acceleration, 2)

        if self.brake_request_active:
            self.brake_pressure_bar = min(
                self.brake_force_n / self.BRAKE_FORCE_PER_BAR,
                self.MAX_BRAKE_PRESSURE_BAR,
            )

        self.publish_vehicle_status()

    def apply_vision_state(
        self,
        speed_kmh: float,
        acceleration_mps2: float,
        aeb_active: bool = False,
    ) -> None:
        """Applique l'état issu de la vidéo (mode vision).

        La vitesse et l'accélération ne sont pas intégrées : elles viennent de
        la perception. Le couple affiché est un proxy de croisière calculé à
        partir des forces résistives et de l'accélération observée.
        """
        speed = max(0.0, min(self.MAX_SPEED_KMH, float(speed_kmh)))
        self.vehicle_speed_kmh = speed
        self.acceleration_mps2 = max(-20.0, min(20.0, float(acceleration_mps2)))
        self.target_speed_kmh = speed

        speed_ms = speed / 3.6
        drag_force = (
            0.5
            * self.AIR_DENSITY_KG_M3
            * self.DRAG_COEFFICIENT
            * self.FRONTAL_AREA_M2
            * speed_ms
            * speed_ms
        )
        rolling_force = (
            self.ROLLING_RESISTANCE_COEFF * self.VEHICLE_MASS_KG * self.GRAVITY_MPS2
            if speed_ms > 0.05
            else 0.0
        )

        if aeb_active:
            self.effective_throttle_pct = 0.0
            self.throttle_position_pct = 0.0
            self.brake_force_n = 14_000.0
            self.brake_pressure_bar = min(
                self.brake_force_n / self.BRAKE_FORCE_PER_BAR,
                self.MAX_BRAKE_PRESSURE_BAR,
            )
            self.brake_request_active = True
        else:
            required_force = (
                self.VEHICLE_MASS_KG * self.acceleration_mps2
                + drag_force
                + rolling_force
            )
            throttle = max(
                0.0,
                min(100.0, required_force / self.MAX_DRIVE_FORCE_N * 100.0),
            )
            self.effective_throttle_pct = round(throttle, 1)
            self.throttle_position_pct = self.effective_throttle_pct
            self.brake_force_n = 0.0
            self.brake_pressure_bar = 0.0
            self.brake_request_active = False

        self._speed_integral = 0.0
        self._last_speed_error = 0.0
        self.publish_vehicle_status()

    def reset_controller(self) -> None:
        """Réinitialise le régulateur PI (retour à la physique)."""
        self._speed_integral = 0.0
        self._last_speed_error = 0.0

    def update_vehicle_state(
        self,
        target_speed_kmh: float,
        throttle_position_pct: float,
    ) -> None:
        """Compatibilité : applique une consigne et intègre un pas court."""
        self.set_driver_inputs(target_speed_kmh, throttle_position_pct)
        self.step(0.1)

    # ------------------------------------------------------------------
    # Publication
    # ------------------------------------------------------------------

    def publish_vehicle_status(self) -> None:
        """Publie la trame VEHICLE_STATUS (0x200) sur le bus CAN."""
        try:
            signal_values = {
                "Vehicle_Speed_kmh": round(min(655.35, max(0.0, self.vehicle_speed_kmh)), 2),
                "Target_Speed_kmh": round(min(655.35, max(0.0, self.target_speed_kmh)), 2),
                "Acceleration_mps2": round(
                    min(20.47, max(-20.48, self.acceleration_mps2)), 2
                ),
                # Même sémantique que la télémétrie : couple réellement appliqué.
                "Throttle_Position_Pct": round(
                    min(100.0, max(0.0, self.effective_throttle_pct)), 1
                ),
                "Brake_Pressure_Bar": round(
                    min(self.MAX_BRAKE_PRESSURE_BAR, max(0.0, self.brake_pressure_bar)), 2
                ),
            }

            encoded = self.dbc_loader.encode_message(
                self.CAN_ID_VEHICLE_STATUS, signal_values
            )

            frame = CANFrame(
                id=self.CAN_ID_VEHICLE_STATUS,
                data=encoded,
                dlc=len(encoded),
                is_rtr=False,
            )
            self.can_bus.publish(frame)

        except Exception as e:
            print(f"[VCU_{self.ecus_id}] Erreur publication VEHICLE_STATUS: {e}")

    def publish_telemetry(
        self,
        speed_kmh: float,
        target_speed_kmh: float,
        acceleration_mps2: float,
        throttle_position_pct: float,
    ) -> None:
        """Compatibilité : force l'état puis publie VEHICLE_STATUS.

        Le moteur de simulation n'utilise plus cette méthode : la dynamique est
        intégrée par `step()`, le VCU restant la source de vérité.
        """
        self.vehicle_speed_kmh = speed_kmh
        self.target_speed_kmh = target_speed_kmh
        self.acceleration_mps2 = acceleration_mps2
        self.throttle_position_pct = throttle_position_pct
        self.publish_vehicle_status()

    def set_callback(self, callback_func) -> None:
        """Définit une fonction de rappel personnalisée pour la réception."""
        self.subscriber.set_callback(callback_func)

    def is_connected(self) -> bool:
        """Vérifie si l'ECU est connecté au bus CAN."""
        return self.is_active and self.can_bus is not None

    def get_message_history(self) -> list:
        """Retourne l'historique des messages reçus par cet ECU."""
        return self.message_history.copy()

    def get_status(self) -> Dict[str, Any]:
        """Retourne le statut actuel de l'ECU VCU."""
        return {
            "id": self.ecus_id,
            "type": "VCU",
            "active": self.is_active,
            "connected": self.is_connected(),
            "last_message_time": self.last_message_time,
            "message_count": len(self.message_history),
            "vehicle_speed_kmh": self.vehicle_speed_kmh,
            "target_speed_kmh": self.target_speed_kmh,
            "acceleration_mps2": self.acceleration_mps2,
            "throttle_position_pct": self.effective_throttle_pct,
            "effective_throttle_pct": self.effective_throttle_pct,
            "driver_throttle_pct": self.throttle_position_pct,
            "brake_pressure_bar": self.brake_pressure_bar,
            "brake_force_n": self.brake_force_n,
            "brake_request_active": self.brake_request_active,
            "priority": self._is_priority(),
            "priority_reason": self._priority_reason(),
            "priority_score": self._priority_score(),
            "priority_metric": "brake_pressure_bar" if self.brake_pressure_bar > 0 else "speed_kmh",
        }

    def _is_priority(self) -> bool:
        return bool(self.brake_pressure_bar > 0 or self.vehicle_speed_kmh > 130.0 or self.acceleration_mps2 < -2.0)

    def _priority_reason(self) -> str:
        if self.brake_pressure_bar >= 30.0:
            return "Freinage fort actif"
        if self.brake_pressure_bar > 0:
            return "Freinage actif"
        if self.vehicle_speed_kmh > 130.0:
            return "Vitesse excessive"
        if self.acceleration_mps2 < -2.0:
            return "Décélération forte"
        return "Nominal"

    def _priority_score(self) -> int:
        if self.brake_pressure_bar >= 30.0:
            return 85
        if self.brake_pressure_bar > 0:
            return 55
        if self.vehicle_speed_kmh > 130.0:
            return 70
        if self.acceleration_mps2 < -2.0:
            return 60
        return 0

    def reset_state(self) -> None:
        """Remet l'état dynamique à zéro (nouveau démarrage de simulation)."""
        self.vehicle_speed_kmh = 0.0
        self.target_speed_kmh = 0.0
        self.acceleration_mps2 = 0.0
        self.throttle_position_pct = 0.0
        self.effective_throttle_pct = 0.0
        self.brake_pressure_bar = 0.0
        self.brake_force_n = 0.0
        self.brake_request_active = False
        self._last_brake_command_ts = 0.0
        self._speed_integral = 0.0
        self._last_speed_error = 0.0

    def emergency_stop(self) -> None:
        """Arrêt d'urgence du véhicule (simulation uniquement)."""
        self.target_speed_kmh = 0.0
        self.throttle_position_pct = 0.0
        self.effective_throttle_pct = 0.0
        self.brake_pressure_bar = self.MAX_BRAKE_PRESSURE_BAR
        self.brake_force_n = self.MAX_BRAKE_PRESSURE_BAR * self.BRAKE_FORCE_PER_BAR
        self.brake_request_active = True
        self._last_brake_command_ts = time.monotonic()
        self.acceleration_mps2 = -9.0
        self.vehicle_speed_kmh = max(0.0, self.vehicle_speed_kmh - 10.0)
        self.publish_vehicle_status()
