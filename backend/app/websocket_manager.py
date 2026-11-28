"""Gestionnaire de connexions WebSocket et broadcaster global."""

from __future__ import annotations

import asyncio
import logging
from typing import Callable, Dict, Optional, Set

from fastapi import WebSocket

logger = logging.getLogger("websocket")


class ConnectionManager:
    """Gestionnaire de connexions WebSocket actives.

    La diffusion télémétrie est assurée par *une seule* tâche de fond par
    boucle d'événements : tous les clients connectés partagent cette tâche,
    au lieu d'entretenir chacun sa propre boucle de diffusion (qui envoyait
    N messages par tick à N clients).
    """

    def __init__(self, interval: float = 0.5) -> None:
        self.interval = interval
        self.active_connections: Set[WebSocket] = set()
        self._connection_loops: Dict[WebSocket, asyncio.AbstractEventLoop] = {}
        self._broadcasters: Dict[asyncio.AbstractEventLoop, "asyncio.Task[None]"] = {}
        self._payload_factory: Optional[Callable[[], dict]] = None

    # ------------------------------------------------------------------
    # Configuration du broadcaster
    # ------------------------------------------------------------------

    def set_payload_factory(self, factory: Callable[[], dict]) -> None:
        """Définit la fonction produisant le payload diffusé à chaque tick."""
        self._payload_factory = factory

    # ------------------------------------------------------------------
    # Connexions
    # ------------------------------------------------------------------

    async def connect(self, websocket: WebSocket) -> None:
        """Accepte la connexion WebSocket et l'ajoute au gestionnaire."""
        await websocket.accept()
        loop = asyncio.get_running_loop()
        self.active_connections.add(websocket)
        self._connection_loops[websocket] = loop
        self._ensure_broadcaster(loop)

    def disconnect(self, websocket: WebSocket) -> None:
        """Retire la connexion du gestionnaire.

        Le broadcaster de la boucle s'arrête de lui-même quand plus aucun
        client n'y est rattaché.
        """
        self.active_connections.discard(websocket)
        self._connection_loops.pop(websocket, None)

    def connection_count(self) -> int:
        """Retourne le nombre de connexions actives."""
        return len(self.active_connections)

    # ------------------------------------------------------------------
    # Diffusion
    # ------------------------------------------------------------------

    def _connections_on(self, loop: asyncio.AbstractEventLoop) -> list:
        """Connexions appartenant à une boucle d'événements donnée."""
        return [c for c in self.active_connections if self._connection_loops.get(c) is loop]

    def _ensure_broadcaster(self, loop: asyncio.AbstractEventLoop) -> None:
        """Démarre le broadcaster de cette boucle s'il ne tourne pas déjà."""
        task = self._broadcasters.get(loop)
        if task is not None and not task.done():
            return
        self._broadcasters[loop] = loop.create_task(self._broadcast_loop(loop))

    async def _broadcast_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Diffuse le payload à toutes les connexions de la boucle, à intervalle fixe."""
        try:
            while True:
                await asyncio.sleep(self.interval)

                connections = self._connections_on(loop)
                if not connections:
                    break

                if self._payload_factory is None:
                    continue

                try:
                    payload = self._payload_factory()
                except Exception as exc:
                    # Une erreur de production ne doit pas tuer la diffusion
                    # ni déconnecter les clients, mais elle ne doit pas non
                    # plus geler le flux en silence : on la journalise.
                    logger.warning("Échec de construction du payload télémétrie: %s", exc)
                    continue

                await self._send(connections, payload)
        except asyncio.CancelledError:
            raise
        finally:
            self._broadcasters.pop(loop, None)
            # Une connexion a pu arriver pendant la sortie de la boucle :
            # on relance un broadcaster si nécessaire.
            if not loop.is_closed() and self._connections_on(loop):
                self._ensure_broadcaster(loop)

    async def _send(self, connections: list, payload: dict) -> None:
        """Envoie le payload en parallèle, en retirant les connexions mortes.

        Un client lent ne doit pas retarder les autres ni bloquer le
        broadcaster : chaque envoi est borné dans le temps.
        """
        if not connections:
            return
        await asyncio.gather(
            *(self._send_one(connection, payload) for connection in connections)
        )

    async def _send_one(self, connection: WebSocket, payload: dict) -> None:
        try:
            await asyncio.wait_for(connection.send_json(payload), timeout=2.0)
        except Exception:
            logger.warning("WebSocket send failed; dropping client", exc_info=True)
            self.disconnect(connection)


# Instance globale du gestionnaire
manager = ConnectionManager()
