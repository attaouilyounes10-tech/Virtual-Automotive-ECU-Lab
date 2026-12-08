"""Simulation globale du véhicule - Phase 4

Ce module gère la simulation globale du véhicule, y compris :
- Cycle de vie (start, stop, pause, reset)
- Simulation des données du véhicule (vitesse, accélération, obstacles)
- Communication via le bus CAN et la DBC
- Intégration des trois ECU existantes (ADAS, VCU, Dashboard)
- Scénarios normaux et collisions
- Gestion du temps de simulation
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Optional

from backend.app.canbus.bus import CANBus
from backend.app.canbus.dbc_loader import CANDbcLoader
from backend.app.ecus.adas_ecu import ADAS_Ecu
from backend.app.ecus.vcu import VCU_Ecu
from backend.app.ecus.dashboard_ecu import Dashboard_Ecu
from backend.app.ecus.diagnostic_ecu import Diagnostic_Ecu

# Configuration de logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("simulation")

# Horloge de simulation
LOOP_SLEEP_S = 0.02          # cadence visée : 50 Hz
MIN_DELTA_TIME = 0.001       # pas minimal (horloge trop fine)
MAX_DELTA_TIME = 0.1         # pas maximal : absorbe les rafales sans saut physique
SPEED_RAMP_KMH_PER_S = 5.0   # (hérité) rapprochement de la vitesse cible

# Scénario obstacle : quand un obstacle est activé sans distance exploitable,
# on le place à une distance initiale réaliste plutôt qu'à 0 m (collision
# immédiate). La distance évolue ensuite avec la vitesse relative.

# Champs pilotables par l'API de configuration. Ce sont des paramètres de
# scénario : ils sont conservés d'un démarrage à l'autre.
CONFIGURABLE_KEYS = (
    'target_speed_kmh',
    'throttle_position_pct',
    'obstacle_detected',
    'obstacle_distance_m',
    'relative_speed_mps',
)

# Sous-ensemble appartenant à l'ECU ADAS : ces valeurs lui sont transmises
# pour qu'elle recalcule le risque et publie ses trames.
OBSTACLE_KEYS = (
    'obstacle_detected',
    'obstacle_distance_m',
    'relative_speed_mps',
)

OBSTACLE_INITIAL_DISTANCE_M = 100.0
DEFAULT_CLOSING_SPEED_MPS = -20.0

DEFAULT_CONFIG = {
    'target_speed_kmh': 0.0,
    'throttle_position_pct': 0.0,
    'obstacle_detected': False,
    'obstacle_distance_m': 0.0,
    'relative_speed_mps': 0.0,
}

# Champs d'état instantané : remis à zéro à chaque démarrage.
DEFAULT_RUNTIME_STATE = {
    'speed_kmh': 0.0,
    'acceleration_mps2': 0.0,
    'brake_pressure_bar': 0.0,
    # Une seule semantique pour throttle_position_pct : le couple reellement
    # applique (0 quand l'AEB coupe le moteur). La pedale conducteur est
    # exposee separement dans driver_throttle_pct.
    'throttle_position_pct': 0.0,
    'effective_throttle_pct': 0.0,
    'driver_throttle_pct': 0.0,
    'collision_risk_level': 0,
    'fcw_active': False,
    'aeb_active': False,
    'collision_occurred': False,
}


class SimulationEngine:
    """Moteur de simulation globale du véhicule."""

    def __init__(self,
                 bus_name: str = "simulation_bus",
                 adas_id: str = "adas_001",
                 vcu_id: str = "vcu_001",
                 dash_id: str = "dash_001",
                 diag_id: str = "diag_001"):
        """
        Initialise le moteur de simulation.

        Args:
            bus_name: Nom du bus CAN pour la simulation
            adas_id: Identifiant de l'ECU ADAS
            vcu_id: Identifiant de l'ECU VCU
            dash_id: Identifiant de l'ECU Dashboard
        """
        self.bus = CANBus(bus_name)
        self.adas = ADAS_Ecu(adas_id, self.bus)
        self.vcu = VCU_Ecu(vcu_id, self.bus)
        self.dash = Dashboard_Ecu(dash_id, self.bus)
        self.diag = Diagnostic_Ecu(diag_id, self.bus)

        # Chargement de la base de données CAN
        self.dbc_loader = CANDbcLoader()
        self.dbc_loader.load()

        # État de la simulation
        self.is_running = False
        self.is_paused = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._simulated_time = 0.0

        # Verrou protégeant vehicle_state : la boucle de simulation et les
        # requêtes HTTP y accèdent depuis des threads différents. RLock car un
        # tick peut rappeler configure()/les callbacks CAN dans le même thread.
        self._state_lock = threading.RLock()

        # Configuration du scénario, conservée entre deux démarrages.
        self.config: Dict[str, Any] = dict(DEFAULT_CONFIG)
        # Dernier couple appliqué publié : sert à détecter une écriture directe
        # de la consigne (tests, API) sans confondre le couple avec la pédale.
        # 0.0 = état de repos initial, pour ne pas écraser la pédale mémorisée.
        self._last_effective_throttle: float = 0.0

        # Mode vision : la dynamique longitudinale et l'obstacle viennent de la
        # vidéo, la boucle ne fait que republier l'état appliqué.
        self.vision_mode = False
        self._vision_frame: Optional[Dict[str, Any]] = None
        # Dernière vitesse réellement mesurée : une image dont `speed_valid`
        # est faux ne doit pas la remplacer aux yeux du VCU.
        self._last_valid_speed_kmh: Optional[float] = None
        self._pre_vision_config: Optional[Dict[str, Any]] = None

        # Données de simulation (état instantané)
        with self._state_lock:
            self.vehicle_state: Dict[str, Any] = self._initial_vehicle_state()

        # Callback pour la simulation
        self.simulation_callback: Optional[Callable] = None

    def start(self) -> None:
        """Démarre la simulation."""
        if self.is_running:
            return

        self.is_running = True
        self.is_paused = False
        self._stop_event.clear()
        self._simulated_time = 0.0

        # Remise à zéro de l'état instantané, en conservant la configuration
        # de scénario envoyée avant le démarrage.
        with self._state_lock:
            self.vehicle_state = self._initial_vehicle_state()

        logger.info("Simulation démarrée")

        # Repartir d'ECU vierges, puis leur transmettre la configuration de
        # scénario (les ECU sont désormais la source de vérité de l'état).
        with self._state_lock:
            self.vcu.reset_state()
            self.dash.reset_state()
            self.diag.reset_state()
            if not self.vision_mode:
                self._last_effective_throttle = float(
                    self.vehicle_state.get('throttle_position_pct', 0.0)
                )
                self._apply_scenario_to_ecus()

        # Lancer le thread de simulation
        self._thread = threading.Thread(target=self._simulation_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Arrête la simulation."""
        if not self.is_running:
            return

        self.is_running = False
        self.is_paused = False
        self._stop_event.set()

        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None

        logger.info("Simulation arrêtée")

    def pause(self) -> None:
        """Met la simulation en pause."""
        if self.is_running and not self.is_paused:
            self.is_paused = True
            logger.info("Simulation en pause")

    def resume(self) -> None:
        """Reprend la simulation après pause."""
        if self.is_running and self.is_paused:
            self.is_paused = False
            logger.info("Simulation reprise")

    def reset(self) -> None:
        """Réinitialise la simulation à son état initial.

        L'état instantané est remis à zéro ; la configuration du scénario est
        conservée et réappliquée par `start()`. Le mode vision est quitté pour
        ne pas laisser la physique figée sur une vidéo arrêtée.
        """
        self.stop()
        self.enable_vision_mode(False)
        self.start()
        logger.info("Simulation réinitialisée")

    def _initial_vehicle_state(self) -> Dict[str, Any]:
        """État de départ : zéros pour l'instantané, config pour les paramètres."""
        state = dict(DEFAULT_RUNTIME_STATE)
        state.update(self.config)
        # Au repos, le couple appliqué est nul; la pédale demandée est exposée
        # séparément pour ne pas mélanger les deux grandeurs.
        state['driver_throttle_pct'] = self.config['throttle_position_pct']
        state['throttle_position_pct'] = 0.0
        state['effective_throttle_pct'] = 0.0
        return state

    def configure(self, **updates: Any) -> list[str]:
        """Applique une configuration de scénario et la mémorise.

        Les paramètres sont écrits sous verrou (donc jamais écrasés par un tick
        à moitié calculé) et conservés dans `self.config` pour être réappliqués
        au prochain `start()`.

        Returns:
            Liste lisible des paramètres effectivement mis à jour.
        """
        applied: list[str] = []
        scenario_changed = False
        with self._state_lock:
            for key, value in updates.items():
                if value is None or key not in CONFIGURABLE_KEYS:
                    continue
                self.config[key] = value
                self.vehicle_state[key] = value
                if key == 'throttle_position_pct':
                    # La consigne conducteur est mémorisée à part du couple
                    # appliqué exposé par la télémétrie.
                    self.vehicle_state['driver_throttle_pct'] = value
                applied.append(f"{key}={value}")
                if key in OBSTACLE_KEYS:
                    scenario_changed = True

            # Un obstacle activé sans distance exploitable démarre à une
            # distance réaliste (100 m) : sinon la collision est déjà effective.
            if self.config['obstacle_detected']:
                if self.config['obstacle_distance_m'] <= 0.0:
                    self.config['obstacle_distance_m'] = OBSTACLE_INITIAL_DISTANCE_M
                    self.vehicle_state['obstacle_distance_m'] = OBSTACLE_INITIAL_DISTANCE_M
                    applied.append(
                        f"obstacle_distance_m={OBSTACLE_INITIAL_DISTANCE_M}"
                    )
                    scenario_changed = True
                # Sans vitesse d'approche fournie, l'obstacle se rapproche :
                # sans cela le TTC resterait infini et aucun freinage n'aurait lieu.
                if (
                    updates.get('relative_speed_mps') is None
                    and self.config['relative_speed_mps'] == 0.0
                ):
                    self.config['relative_speed_mps'] = DEFAULT_CLOSING_SPEED_MPS
                    self.vehicle_state['relative_speed_mps'] = DEFAULT_CLOSING_SPEED_MPS
                    applied.append(
                        f"relative_speed_mps={DEFAULT_CLOSING_SPEED_MPS}"
                    )
                    scenario_changed = True

            # Les paramètres obstacle appartiennent à l'ADAS : on lui transmet la
            # configuration pour qu'elle agisse réellement sur la simulation.
            if scenario_changed:
                self._apply_scenario_to_ecus()
        return applied

    def set_simulation_callback(self, callback: Callable) -> None:
        """Définit une fonction de rappel appelée à chaque cycle de simulation."""
        self.simulation_callback = callback

    def _apply_scenario_to_ecus(self) -> None:
        """Pousse la configuration de scénario vers les ECU propriétaires.

        Les paramètres véhicule restent dans `vehicle_state` (modèle véhicule) ;
        l'état obstacle appartient à l'ECU ADAS et lui est transmis par son API,
        qui recalcule le risque et publie ses trames.
        """
        self.adas.update_obstacle_data(
            obstacle_detected=self.config['obstacle_detected'],
            obstacle_distance_m=self.config['obstacle_distance_m'],
            relative_speed_mps=self.config['relative_speed_mps'],
        )

    def enable_vision_mode(self, enabled: bool) -> None:
        """Active ou désactive le pilotage par la perception vidéo.

        À l'activation, la configuration de scénario courante est mémorisée
        pour être restaurée au retour à la physique.
        """
        with self._state_lock:
            enabled = bool(enabled)
            if enabled == self.vision_mode:
                return
            if enabled:
                self._enter_vision_mode_locked()
                return

            self.vision_mode = False
            self._vision_frame = None
            self._last_valid_speed_kmh = None
            self.adas.clear_vision_state()
            if self._pre_vision_config is not None:
                self.config.update(self._pre_vision_config)
                self._pre_vision_config = None
            self.vcu.reset_controller()
            self.vcu.target_speed_kmh = self.config['target_speed_kmh']
            self._apply_scenario_to_ecus()
            # Sans tick de simulation (serveur à l'arrêt), la télémétrie
            # continuerait sinon d'afficher le FCW et la distance de la
            # dernière trame vidéo alors que l'ADAS les a effacés.
            self._sync_vehicle_state_from_ecus()
            self._last_effective_throttle = 0.0
            self.vehicle_state['target_speed_kmh'] = self.config['target_speed_kmh']
            self.vehicle_state['driver_throttle_pct'] = self.config['throttle_position_pct']
            self.vehicle_state['throttle_position_pct'] = 0.0
            self.vehicle_state['effective_throttle_pct'] = 0.0
            self.vehicle_state['vision_mode'] = False
            self.vehicle_state['speed_valid'] = True
            self.vehicle_state['speed_held'] = False

    def _enter_vision_mode_locked(self) -> None:
        """Entre en mode vision en mémorisant la configuration physique."""
        if self._pre_vision_config is None:
            self._pre_vision_config = dict(self.config)
        self.vision_mode = True
        self.adas.collision_occurred = False

    def apply_vision_frame(self, frame: Dict[str, Any]) -> Dict[str, Any]:
        """Applique une image de la timeline vidéo au VCU et à l'ADAS.

        La vitesse et l'accélération viennent de la perception ; l'accélération
        est dérivée entre deux images successives (la timeline est à 6 fps).
        """
        with self._state_lock:
            self._enter_vision_mode_locked()

            t = max(0.0, float(frame.get('t', 0.0)))
            measured = max(0.0, min(300.0, float(frame.get('speed_kmh', 0.0))))
            # Champ absent = cache écrit avant le contrôle de validité : on le
            # croit, pour ne pas bloquer une analyse qui n'a pas ce défaut.
            speed_valid = frame.get('speed_valid') is not False
            speed_held = False
            if speed_valid:
                self._last_valid_speed_kmh = measured
                speed = measured
            elif self._last_valid_speed_kmh is not None:
                # Une interpolation (ou le repli à 90 km/h) ne pilote pas le
                # VCU : on conserve la dernière mesure connue.
                speed = self._last_valid_speed_kmh
                speed_held = True
            else:
                # Aucune mesure depuis l'activation : on ne peut que reprendre
                # l'image, en la signalant comme non valide.
                speed = measured
            previous = self._vision_frame
            acceleration = 0.0
            if not speed_held and previous is not None and t > float(previous['t']):
                acceleration = (speed - float(previous['speed_kmh'])) / (
                    t - float(previous['t'])
                )
            acceleration = max(-20.0, min(20.0, acceleration))

            distance = frame.get('lead_distance_m')
            ttc = frame.get('ttc_s')
            payload: Dict[str, Any] = {
                't': t,
                'speed_kmh': round(speed, 1),
                'speed_valid': speed_valid,
                'speed_held': speed_held,
                'acceleration_mps2': round(acceleration, 2),
                'lead_distance_m': float(distance) if distance is not None else None,
                'relative_speed_mps': float(frame.get('relative_speed_mps', 0.0)),
                'ttc_s': float(ttc) if ttc is not None else None,
                'risk': max(0, min(3, int(frame.get('risk', 0)))),
                'fcw': bool(frame.get('fcw')),
                'aeb': bool(frame.get('aeb')),
            }
            self._vision_frame = payload
            self._apply_vision_to_ecus()
            self._sync_vehicle_state_from_ecus()
            self.vehicle_state['target_speed_kmh'] = self.vcu.target_speed_kmh
            self.vehicle_state['vision_mode'] = True
            self.vehicle_state['vision_t'] = payload['t']
            self.vehicle_state['speed_valid'] = speed_valid
            self.vehicle_state['speed_held'] = speed_held
            return payload

    def _apply_vision_to_ecus(self) -> None:
        """Pousse l'image vidéo courante aux ECU propriétaires."""
        frame = self._vision_frame
        if frame is None:
            return
        distance = frame['lead_distance_m']
        self.adas.apply_vision_state(
            obstacle_detected=distance is not None,
            obstacle_distance_m=distance if distance is not None else 0.0,
            relative_speed_mps=frame['relative_speed_mps'],
            risk=frame['risk'],
            fcw=frame['fcw'],
            aeb=frame['aeb'],
            ttc_s=frame['ttc_s'],
        )
        self.vcu.apply_vision_state(
            speed_kmh=frame['speed_kmh'],
            acceleration_mps2=frame['acceleration_mps2'],
            aeb_active=frame['aeb'],
        )
        self._last_effective_throttle = self.vcu.effective_throttle_pct

    def _update_simulation_state(self, delta_time: float) -> None:
        """Fait avancer la dynamique véhicule dans le VCU.

        Le moteur ne calcule plus la vitesse : il transmet les entrées
        conducteur au VCU, qui régule et intègre (source de vérité unique).
        En mode vision, la vitesse vient de la vidéo et la physique est figée.
        """
        if self.vision_mode:
            self._apply_vision_to_ecus()
            return

        # `throttle_position_pct` exposé est le couple appliqué. Une valeur qui
        # diffère du dernier couple publié est une nouvelle consigne (API ou
        # écriture directe) : on l'adopte comme pédale conducteur.
        reported = float(self.vehicle_state.get('throttle_position_pct', 0.0))
        if (
            self._last_effective_throttle is None
            or abs(reported - self._last_effective_throttle) > 1e-6
        ):
            self.config['throttle_position_pct'] = reported

        driver_throttle = float(self.config['throttle_position_pct'])
        self.vehicle_state['driver_throttle_pct'] = driver_throttle

        self.vcu.set_driver_inputs(
            target_speed_kmh=self.vehicle_state['target_speed_kmh'],
            throttle_position_pct=driver_throttle,
        )
        self.vcu.step(delta_time)
        self._last_effective_throttle = self.vcu.effective_throttle_pct

    def _simulation_loop(self) -> None:
        """Boucle principale de simulation.

        Le pas de temps est mesuré sur l'horloge monotone, donc une seconde
        réelle vaut une seconde simulée. Il est borné à MAX_DELTA_TIME pour
        absorber les rafales (GC, charge CPU) sans faire sauter la physique.
        """
        last_tick = time.monotonic()

        while not self._stop_event.is_set():
            if self.is_paused:
                # La pause ne consomme pas de temps simulé : on réaligne
                # l'horloge à chaque réveil.
                time.sleep(LOOP_SLEEP_S)
                last_tick = time.monotonic()
                continue

            now = time.monotonic()
            delta_time = min(max(now - last_tick, MIN_DELTA_TIME), MAX_DELTA_TIME)
            last_tick = now

            # Un tick complet (horloge, physique, publication) est atomique du
            # point de vue des requêtes HTTP : une configuration appliquée entre
            # deux ticks n'est jamais perdue, et un lecteur ne voit jamais un
            # état à moitié calculé.
            with self._state_lock:
                # Temps simulé = somme des pas effectivement simulés
                self._simulated_time += delta_time

                # 1) L'ADAS avance le scénario obstacle et publie ses trames
                #    (dont BRAKE_COMMAND pendant l'AEB). En mode vision, la
                #    perception remplace le scénario : pas d'intégration.
                if not self.vision_mode:
                    self.adas.step(delta_time)
                # 2) Le VCU applique les entrées conducteur et le freinage reçu
                #    via le bus, intègre la dynamique puis publie VEHICLE_STATUS.
                self._update_simulation_state(delta_time)
                # 3) Le modèle exposé par l'API reflète l'état des ECU.
                self._sync_vehicle_state_from_ecus()
                # 4) Le Diagnostic_ECU supervise le bus et publie 0x700.
                self.diag.step(delta_time)

                # Publication des données (optionnel)
                if self.simulation_callback:
                    self.simulation_callback()

            time.sleep(LOOP_SLEEP_S)  # cadence visée : 50 Hz

    def _sync_vehicle_state_from_ecus(self) -> None:
        """Recopie l'état des ECU dans le modèle exposé par l'API.

        Sens unique ECU -> vehicle_state : le moteur ne modifie plus les champs
        internes des ECU.
        """
        self.vehicle_state['obstacle_detected'] = self.adas.obstacle_detected
        self.vehicle_state['obstacle_distance_m'] = self.adas.obstacle_distance_m
        self.vehicle_state['relative_speed_mps'] = self.adas.relative_speed_mps
        self.vehicle_state['collision_risk_level'] = self.adas.collision_risk_level
        self.vehicle_state['fcw_active'] = self.adas.fcw_active
        self.vehicle_state['aeb_active'] = self.adas.aeb_active
        self.vehicle_state['collision_occurred'] = self.adas.collision_occurred

        # Le VCU est la source de vérité de la dynamique longitudinale.
        self.vehicle_state['speed_kmh'] = self.vcu.vehicle_speed_kmh
        self.vehicle_state['acceleration_mps2'] = self.vcu.acceleration_mps2
        self.vehicle_state['brake_pressure_bar'] = self.vcu.brake_pressure_bar
        # Sémantique unique : throttle_position_pct = couple appliqué.
        self.vehicle_state['throttle_position_pct'] = self.vcu.effective_throttle_pct
        self.vehicle_state['effective_throttle_pct'] = self.vcu.effective_throttle_pct
        self.vehicle_state['driver_throttle_pct'] = self.config['throttle_position_pct']
        self.vehicle_state['target_speed_kmh'] = self.vcu.target_speed_kmh

    def get_simulation_state(self) -> Dict[str, Any]:
        """Retourne un instantané cohérent de l'état de la simulation."""
        with self._state_lock:
            return {
                'is_running': self.is_running,
                'is_paused': self.is_paused,
                'vision_mode': self.vision_mode,
                'current_time': self._simulated_time,
                'elapsed_time': self._simulated_time,
                'vehicle_state': self.vehicle_state.copy()
            }
