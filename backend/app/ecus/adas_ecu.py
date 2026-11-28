"""ADAS ECU Model - Phase 3 Implementation

Responsabilités :
- Traitement des données de détection d'obstacles (Obstacle_Distance_m, Relative_Speed_mps)
- Calcul du risque de collision (Collision_Risk_Level)
- Déclenchement FCW (Forward Collision Warning) et AEB (Autonomous Emergency Braking)
- Publication des trames CAN : ADAS_STATUS (0x100) et COLLISION_WARNING (0x101)
- Envoi de commandes de freinage d'urgence (BRAKE_COMMAND 0x201) via AEB

Interfaces :
- CAN Bus (Phase 1) pour la publication et la réception de trames
- DBC Loader (Phase 2) pour l'encodage/décodage des signaux selon vael_can.dbc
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


class ADAS_Ecu:
    """Advanced Driver Assistance Systems ECU implementation."""

    # Identifiants CAN (cohérence Phase 1 et Phase 2)
    CAN_ID_ADAS_STATUS = 0x100        # 256
    CAN_ID_COLLISION_WARNING = 0x101   # 257
    CAN_ID_BRAKE_COMMAND = 0x201       # 257 -> 0x201 pour AEB

    # Seuils de risque ADAS, exprimés en temps avant collision (TTC).
    # FCW vers 4 s puis AEB vers 1,5 s : la distance et la vitesse relative
    # déterminent ensemble le déclenchement, comme sur un vrai véhicule.
    # Seuils alignés sur la config vision (D_danger, D_safe, TTC_aeb, TTC_warn).
    FCW_TTC_S = 2.5
    AEB_TTC_S = 1.2
    # Repli sur la distance quand aucune vitesse d'approche n'est connue.
    OBSTACLE_DISTANCE_WARNING_M = 40.0
    OBSTACLE_DISTANCE_EMERGENCY_M = 15.0
    RELATIVE_SPEED_CLOSING_THRESHOLD = -5.0
    COLLISION_DISTANCE_M = 0.0
    # Distance initiale par défaut quand un obstacle est activé sans distance.
    OBSTACLE_INITIAL_DISTANCE_M = 100.0
    DEFAULT_CLOSING_SPEED_MPS = -20.0
    # Commandes de freinage : force d'urgence ≈ 9 m/s² sur 1500 kg.
    AEB_BRAKE_FORCE_N = 14_000
    BRAKE_COMMAND_INTERVAL_S = 0.1

    def __init__(self, ecus_id: str, can_bus: CANBus) -> None:
        """
        Initialise l'ECU ADAS.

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

        # État interne de l'ECU ADAS
        self.obstacle_detected = False
        self.obstacle_distance_m = 0.0
        self.relative_speed_mps = 0.0
        self.collision_risk_level = 0  # 0=None, 1=Low, 2=Medium, 3=High
        self.fcw_active = False
        self.aeb_active = False
        self.adas_mode = 1  # 1=Active, 0=Disabled
        self.collision_occurred = False
        self._last_brake_command_ts = 0.0
        self._brake_was_active = False
        # TTC fourni par la perception vidéo (prioritaire sur le calcul local).
        self._vision_ttc_s: float | None = None

        # Enregistre cet ECU comme abonné au bus CAN
        self.subscriber = CANSubscriber(
            subscriber_id=f"ADAS_ECU_{ecus_id}",
            callback=self._handle_can_message,
        )
        self.can_bus.add_subscriber(self.subscriber)

    def _handle_can_message(self, frame: CANFrame) -> None:
        """
        Traite les messages CAN reçus sur le bus.
        L'ECU ADAS écoute principalement VEHICLE_STATUS (0x200).
        """
        self.message_history.append({
            "timestamp": datetime.now().timestamp(),
            "frame_id": frame.id,
            "data_hex": frame.data.hex(),
        })
        self.last_message_time = datetime.now().timestamp()

        try:
            decoded = self.dbc_loader.decode_can_frame(frame.id, frame.data)
            signals = decoded.get("signals", {})

            if frame.id == self.CAN_ID_ADAS_STATUS:
                # Réception de son propre statut (auto-monitoring)
                pass

            elif frame.id == 0x200:  # VEHICLE_STATUS
                vehicle_speed = signals.get("Vehicle_Speed_kmh", 0)
                brake_pressure = signals.get("Brake_Pressure_Bar", 0)
                operating_mode = signals.get("Operating_Mode", 0)
                # Mise à jour de l'état interne si nécessaire

        except Exception as e:
            print(f"[ADAS_ECU_{self.ecus_id}] Erreur décodage message 0x{frame.id:03X}: {e}")

    def update_obstacle_data(
        self,
        obstacle_detected: bool,
        obstacle_distance_m: float,
        relative_speed_mps: float,
    ) -> None:
        """
        Met à jour les données de détection d'obstacles et recalcule le risque.

        Args:
            obstacle_detected: Un obstacle est-il détecté ?
            obstacle_distance_m: Distance à l'obstacle en mètres
            relative_speed_mps: Vitesse relative en m/s (négatif = approche)
        """
        self.obstacle_detected = obstacle_detected
        self.obstacle_distance_m = max(0.0, obstacle_distance_m)
        self.relative_speed_mps = relative_speed_mps

        # Une nouvelle configuration avec de la distance efface un éventuel
        # état de collision précédent.
        if not obstacle_detected or self.obstacle_distance_m > self.COLLISION_DISTANCE_M:
            self.collision_occurred = False

        # Recalcul du niveau de risque
        self._calculate_collision_risk()

        # Publication des trames CAN mises à jour
        self.publish_adas_status()
        self.publish_collision_warning()

        # Vérification AEB (freinage d'urgence autonome)
        if self._update_aeb_state():
            self._send_brake_command(emergency=True)

    def apply_vision_state(
        self,
        obstacle_detected: bool,
        obstacle_distance_m: float,
        relative_speed_mps: float,
        risk: int,
        fcw: bool,
        aeb: bool,
        ttc_s: float | None = None,
    ) -> None:
        """Applique les métriques de la vidéo sans faire évoluer le scénario.

        Le mode vision remplace la dynamique obstacle : la distance, le risque
        et les drapeaux FCW/AEB viennent de la perception, pas du modèle.
        """
        self.obstacle_detected = bool(obstacle_detected)
        self.obstacle_distance_m = max(0.0, min(1000.0, float(obstacle_distance_m)))
        self.relative_speed_mps = max(-100.0, min(100.0, float(relative_speed_mps)))
        self.collision_risk_level = max(0, min(3, int(risk)))
        self.fcw_active = bool(fcw) or self.collision_risk_level >= 2
        self.aeb_active = bool(aeb) or self.collision_risk_level >= 3
        self.collision_occurred = (
            self.obstacle_detected and self.obstacle_distance_m <= 0.0
        )
        self._vision_ttc_s = float(ttc_s) if ttc_s is not None else None

        self.publish_adas_status()
        if self.obstacle_detected:
            self.publish_collision_warning()

        if self.aeb_active:
            self._send_brake_command(emergency=True)
        elif self._brake_was_active:
            self._send_brake_release()
        self._brake_was_active = self.aeb_active

    def clear_vision_state(self) -> None:
        """Oublie le TTC vidéo au retour à la physique."""
        self._vision_ttc_s = None

    def step(self, delta_time: float) -> None:
        """Avance le scénario d'obstacle d'un pas de temps et publie ses trames.

        L'ECU ADAS est propriétaire de l'état obstacle : elle seule fait évoluer
        la distance (d(t+dt) = d(t) + v_rel·dt), recalcule le risque selon le
        TTC et publie ADAS_STATUS / COLLISION_WARNING / BRAKE_COMMAND.
        `relative_speed_mps` est négatif quand l'obstacle se rapproche.
        """
        now = time.monotonic()

        if self.obstacle_detected and not self.collision_occurred:
            self.obstacle_distance_m = max(
                0.0,
                self.obstacle_distance_m + self.relative_speed_mps * delta_time,
            )
            if self.obstacle_distance_m <= self.COLLISION_DISTANCE_M:
                self.collision_occurred = True

            self._calculate_collision_risk()
            self._update_aeb_state()

        # Tant que l'AEB est actif, la commande de freinage est rafraîchie
        # périodiquement pour que le VCU la maintienne (il la relâche sinon).
        if self.aeb_active:
            if (now - self._last_brake_command_ts) >= self.BRAKE_COMMAND_INTERVAL_S:
                self._send_brake_command(emergency=True)
        elif self._brake_was_active:
            self._send_brake_release()
        self._brake_was_active = self.aeb_active

        self.publish_adas_status()
        if self.fcw_active:
            self.publish_collision_warning()

    def _calculate_collision_risk(self) -> None:
        """Calcule le niveau de risque de collision basé sur distance et vitesse relative."""
        if not self.obstacle_detected:
            self.collision_risk_level = 0
            self.fcw_active = False
            self.aeb_active = False
            return

        distance = self.obstacle_distance_m
        closing_speed = abs(min(0.0, self.relative_speed_mps))
        distance_closing = self.relative_speed_mps < -0.5

        # Temps avant collision : distance / vitesse d'approche. Infini quand
        # l'obstacle ne se rapproche pas (TTC non défini).
        ttc_s = (
            distance / closing_speed
            if distance_closing and closing_speed > 0.1
            else math.inf
        )

        if self.collision_occurred or distance <= self.COLLISION_DISTANCE_M:
            self.collision_risk_level = 3
        elif ttc_s <= self.AEB_TTC_S:
            self.collision_risk_level = 3
        elif ttc_s <= self.FCW_TTC_S:
            self.collision_risk_level = 2
        elif distance <= self.OBSTACLE_DISTANCE_EMERGENCY_M:
            self.collision_risk_level = 3
        elif distance <= self.OBSTACLE_DISTANCE_WARNING_M:
            self.collision_risk_level = 2
        else:
            self.collision_risk_level = 1 if self.obstacle_detected else 0

        # Activation FCW si niveau >= 2
        self.fcw_active = self.collision_risk_level >= 2

    def _update_aeb_state(self) -> bool:
        """Met à jour l'état AEB.

        Returns:
            True si l'AEB vient de s'activer (front montant) : une commande de
            freinage est envoyée par activation, pas une par tick.
        """
        should_brake = self.collision_risk_level >= 3 and self.obstacle_detected
        activated = should_brake and not self.aeb_active
        self.aeb_active = should_brake
        return activated

    def _send_brake_command(self, emergency: bool = False) -> None:
        """
        Envoie une commande de freinage sur le bus CAN (trame BRAKE_COMMAND 0x201).

        Args:
            emergency: Si True, commande de freinage d'urgence
        """
        try:
            brake_force = self.AEB_BRAKE_FORCE_N if emergency else 4000  # Newton
            brake_duration = 250 if emergency else 200  # ms (max 255)

            signal_values = {
                "Brake_Request": 1,
                "Brake_Force_N": brake_force,
                "Brake_Duration_ms": brake_duration,
            }

            encoded = self.dbc_loader.encode_message(
                self.CAN_ID_BRAKE_COMMAND, signal_values
            )

            frame = CANFrame(
                id=self.CAN_ID_BRAKE_COMMAND,
                data=encoded,
                dlc=len(encoded),
                is_rtr=False,
            )
            self.can_bus.publish(frame)
            self._last_brake_command_ts = time.monotonic()
        except Exception as e:
            print(f"[ADAS_ECU_{self.ecus_id}] Erreur envoi BRAKE_COMMAND: {e}")

    def _send_brake_release(self) -> None:
        """Publie une commande de relâchement (Brake_Request = 0)."""
        try:
            signal_values = {
                "Brake_Request": 0,
                "Brake_Force_N": 0,
                "Brake_Duration_ms": 0,
            }
            encoded = self.dbc_loader.encode_message(
                self.CAN_ID_BRAKE_COMMAND, signal_values
            )
            frame = CANFrame(
                id=self.CAN_ID_BRAKE_COMMAND,
                data=encoded,
                dlc=len(encoded),
                is_rtr=False,
            )
            self.can_bus.publish(frame)
        except Exception as e:
            print(f"[ADAS_ECU_{self.ecus_id}] Erreur relâchement BRAKE_COMMAND: {e}")

    def publish_adas_status(self) -> None:
        """Publie la trame ADAS_STATUS (0x100) sur le bus CAN."""
        try:
            signal_values = {
                "ADAS_Active": 1 if self.is_active and self.adas_mode else 0,
                "ADAS_Mode": self.adas_mode,
                "Vehicle_Detected": 1 if self.obstacle_detected else 0,
                "Obstacle_Distance_m": min(655.35, max(0.0, round(self.obstacle_distance_m, 2))),
                "Relative_Speed_mps": max(-20.48, min(20.47, round(self.relative_speed_mps, 2))),
                "Collision_Risk_Level": self.collision_risk_level,
                "FCW_Active": 1 if self.fcw_active else 0,
                "AEB_Active": 1 if self.aeb_active else 0,
                "Reserved": 0,
            }

            encoded = self.dbc_loader.encode_message(
                self.CAN_ID_ADAS_STATUS, signal_values
            )

            frame = CANFrame(
                id=self.CAN_ID_ADAS_STATUS,
                data=encoded,
                dlc=len(encoded),
                is_rtr=False,
            )
            self.can_bus.publish(frame)

        except Exception as e:
            print(f"[ADAS_ECU_{self.ecus_id}] Erreur publication ADAS_STATUS: {e}")

    def publish_collision_warning(self) -> None:
        """Publie la trame COLLISION_WARNING (0x101) sur le bus CAN."""
        try:
            warning_level = min(self.collision_risk_level, 3)

            # TTC : celui de la perception vidéo s'il est fourni, sinon
            # calcul local à partir de la distance et de la vitesse relative.
            if self._vision_ttc_s is not None:
                ttc_s = max(0.0, min(self._vision_ttc_s, 40.95))
            elif self.relative_speed_mps < 0 and self.obstacle_distance_m > 0:
                ttc_s = self.obstacle_distance_m / abs(self.relative_speed_mps)
                ttc_s = min(ttc_s, 40.95)
            else:
                ttc_s = 0.0

            signal_values = {
                "Warning_Level": warning_level,
                "Time_To_Collision_s": round(ttc_s, 2),
                "Distance_At_Warning_m": min(655.35, max(0.0, round(self.obstacle_distance_m, 2))),
                "Closing_Speed_mps": max(-20.48, min(20.47, round(self.relative_speed_mps, 2))),
                "Warning_Type": 1 if self.fcw_active else 0,
                "Reserved": 0,
            }

            encoded = self.dbc_loader.encode_message(
                self.CAN_ID_COLLISION_WARNING, signal_values
            )

            frame = CANFrame(
                id=self.CAN_ID_COLLISION_WARNING,
                data=encoded,
                dlc=len(encoded),
                is_rtr=False,
            )
            self.can_bus.publish(frame)

        except Exception as e:
            print(f"[ADAS_ECU_{self.ecus_id}] Erreur publication COLLISION_WARNING: {e}")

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
        """Retourne le statut actuel de l'ECU ADAS."""
        return {
            "id": self.ecus_id,
            "type": "ADAS_ECU",
            "active": self.is_active,
            "connected": self.is_connected(),
            "last_message_time": self.last_message_time,
            "message_count": len(self.message_history),
            "obstacle_detected": self.obstacle_detected,
            "obstacle_distance_m": self.obstacle_distance_m,
            "relative_speed_mps": self.relative_speed_mps,
            "collision_risk_level": self.collision_risk_level,
            "fcw_active": self.fcw_active,
            "aeb_active": self.aeb_active,
            "collision_occurred": self.collision_occurred,
            "adas_mode": self.adas_mode,
            "priority": self._is_priority(),
            "priority_reason": self._priority_reason(),
            "priority_score": self._priority_score(),
            "priority_metric": "collision_risk_level" if self.collision_risk_level > 0 else "nominal",
        }

    def _is_priority(self) -> bool:
        return bool(self.aeb_active or self.fcw_active or self.collision_risk_level >= 2)

    def _priority_reason(self) -> str:
        if self.aeb_active:
            return "Freinage d'urgence (AEB) actif"
        if self.collision_risk_level >= 3:
            return "Risque de collision élevé"
        if self.fcw_active:
            return "Avertissement collision (FCW)"
        if self.collision_risk_level >= 2:
            return "Risque de collision moyen"
        return "Nominal"

    def _priority_score(self) -> int:
        if self.aeb_active:
            return 100
        if self.collision_risk_level >= 3:
            return 90
        if self.fcw_active:
            return 70
        if self.collision_risk_level >= 2:
            return 60
        if self.collision_risk_level == 1:
            return 30
        return 0

    def enable(self) -> None:
        """Active l'ECU ADAS."""
        self.is_active = True
        self.adas_mode = 1

    def disable(self) -> None:
        """Désactive l'ECU ADAS."""
        self.is_active = False
        self.adas_mode = 0
        self.fcw_active = False
        self.aeb_active = False