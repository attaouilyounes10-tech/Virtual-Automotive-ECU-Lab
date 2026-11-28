"""Endpoint WebSocket `/ws/live` pour la diffusion en temps réel de la simulation.

La diffusion est prise en charge par un broadcaster unique (voir
`websocket_manager.ConnectionManager`) : cet endpoint ne fait qu'enregistrer
puis retirer la connexion du gestionnaire.
"""

import uuid
from datetime import datetime, timezone
from itertools import count

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from ..api.dependencies import get_simulation_engine
from ..websocket_manager import manager
from ..simulation.simulation import SimulationEngine
from ..simulation.telemetry import build_telemetry_data

router = APIRouter()

# Identifiant de session : généré une fois au démarrage du processus. Un client
# qui reçoit un `session_id` différent sait que le backend a redémarré (et non
# qu'un flux est gelé) et peut réinitialiser ses compteurs et ses courbes.
SESSION_ID = str(uuid.uuid4())

# Compteur de messages : strictement croissant tant que le processus vit. Un
# client qui voit `seq` stagner sait que le flux est gelé, au lieu de recevoir
# des valeurs identiques sans pouvoir les distinguer d'un véhicule à l'arrêt.
_sequence = count(1)


def build_telemetry_payload(engine: SimulationEngine) -> dict:
    """Enveloppe WebSocket autour de la télémétrie du moteur."""
    return {
        "type": "telemetry",
        "session_id": SESSION_ID,
        "seq": next(_sequence),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": build_telemetry_data(engine).model_dump(),
    }


# Le singleton est résolu à chaque tick, pas à l'import : les tests qui
# réinitialisent le moteur obtiennent donc toujours l'instance courante.
manager.set_payload_factory(lambda: build_telemetry_payload(get_simulation_engine()))


@router.websocket("/ws/live")
async def websocket_endpoint(
    websocket: WebSocket,
    engine: SimulationEngine = Depends(get_simulation_engine)
):
    """Endpoint WebSocket `/ws/live`.

    Enregistre le client, puis attend la déconnexion : c'est le broadcaster
    partagé qui lui envoie la télémétrie (2 Hz).
    """
    await manager.connect(websocket)
    try:
        while True:
            # On ne traite aucun message entrant : cet appel sert uniquement
            # à garder la connexion ouverte et à détecter la déconnexion.
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)
