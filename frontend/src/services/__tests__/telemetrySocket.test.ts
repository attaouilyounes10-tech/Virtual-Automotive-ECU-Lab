import { describe, it, expect, vi, beforeEach } from 'vitest'

vi.mock('../../services/websocketService', () => ({
  createWebSocket: vi.fn() as any,
}))

import { createWebSocket } from '../../services/websocketService'
import { telemetrySocket } from '../telemetrySocket'

const nextTick = () => new Promise((resolve) => setTimeout(resolve, 0))

describe('telemetrySocket', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('partage une seule socket entre deux abonnés et la ferme au dernier désabonnement', async () => {
    const socket = { readyState: 0, close: vi.fn() } as unknown as WebSocket
    let onMessage: (data: any) => void = () => {}
    vi.mocked(createWebSocket).mockImplementation((msg) => {
      onMessage = msg
      return socket
    })

    const receivedA: any[] = []
    const receivedB: any[] = []

    const unsubscribeA = telemetrySocket.subscribe((data) => receivedA.push(data))
    const unsubscribeB = telemetrySocket.subscribe((data) => receivedB.push(data))

    // Deux abonnés, une seule connexion ouverte.
    expect(createWebSocket).toHaveBeenCalledTimes(1)

    // Les deux reçoivent les messages de la socket commune.
    onMessage({ speed_kmh: 42 })
    expect(receivedA).toEqual([{ speed_kmh: 42 }])
    expect(receivedB).toEqual([{ speed_kmh: 42 }])

    // Le premier parti ne ferme pas la socket : le second est encore abonné.
    unsubscribeA()
    expect(socket.close).not.toHaveBeenCalled()

    // Le dernier parti libère la connexion, avec un tick de retard.
    unsubscribeB()
    expect(socket.close).not.toHaveBeenCalled()
    await nextTick()
    expect(socket.close).toHaveBeenCalledTimes(1)
    expect(telemetrySocket.isConnected()).toBe(false)
  })

  it("réutilise la même socket lors d'un remontage immédiat", async () => {
    const socket = { readyState: 0, close: vi.fn() } as unknown as WebSocket
    vi.mocked(createWebSocket).mockReturnValue(socket)

    // StrictMode : montage, démontage, puis remontage dans le même tick.
    telemetrySocket.subscribe(() => {})()
    const unsubscribe = telemetrySocket.subscribe(() => {})

    expect(createWebSocket).toHaveBeenCalledTimes(1)
    expect(socket.close).not.toHaveBeenCalled()

    // La fermeture en attente a bien été annulée, pas seulement retardée.
    await new Promise((resolve) => setTimeout(resolve, 5))
    expect(createWebSocket).toHaveBeenCalledTimes(1)
    expect(socket.close).not.toHaveBeenCalled()

    // Sans nouvel abonné, la fermeture finit par avoir lieu.
    unsubscribe()
    await nextTick()
    expect(socket.close).toHaveBeenCalledTimes(1)
  })

  it("n'ouvre pas de seconde connexion quand un abonné arrive pendant l'attente de reconnexion", () => {
    vi.useFakeTimers()
    // La socket courante est déjà fermée par le serveur (readyState 3).
    const sockets = [
      { readyState: 3, close: vi.fn() } as unknown as WebSocket,
      { readyState: 0, close: vi.fn() } as unknown as WebSocket,
      { readyState: 0, close: vi.fn() } as unknown as WebSocket,
    ]
    const handlers: Array<{ onOpen: () => void; onClose: () => void }> = []

    vi.mocked(createWebSocket).mockImplementation((_onMessage, _onError, onOpen, onClose) => {
      const index = handlers.length
      handlers.push({
        onOpen: (onOpen ?? (() => {})) as any,
        onClose: (onClose ?? (() => {})) as any,
      })
      return sockets[index] ?? sockets[2]
    })

    // Nettoyés dans `finally` : un échec ne doit pas laisser le singleton abonné
    // et faire échouer les tests suivants.
    const cleanups: Array<() => void> = []

    try {
      cleanups.push(telemetrySocket.subscribe(() => {}))
      handlers[0].onClose() // la connexion meurt : une reconnexion est programmée
      expect(createWebSocket).toHaveBeenCalledTimes(1)

      // Un abonné arrive pendant l'attente : la reconnexion est immédiate...
      cleanups.push(telemetrySocket.subscribe(() => {}))
      expect(createWebSocket).toHaveBeenCalledTimes(2)

      // ...et l'ancien minuteur ne doit pas ouvrir une seconde socket vivante.
      vi.advanceTimersByTime(10000)
      expect(createWebSocket).toHaveBeenCalledTimes(2)
      expect(sockets[1].close).not.toHaveBeenCalled()

      handlers[1].onOpen()
      expect(telemetrySocket.isConnected()).toBe(true)
    } finally {
      cleanups.forEach((cleanup) => cleanup())
      vi.advanceTimersByTime(0)
      vi.useRealTimers()
    }
  })

  it("ignore les événements d'une socket déjà remplacée et ne programme qu'une reconnexion par erreur", () => {
    vi.useFakeTimers()
    const sockets = [
      { readyState: 0, close: vi.fn() } as unknown as WebSocket,
      { readyState: 0, close: vi.fn() } as unknown as WebSocket,
    ]
    const handlers: Array<{
      onMessage: (data: any) => void
      onError: (err: any) => void
      onOpen: () => void
      onClose: () => void
    }> = []

    vi.mocked(createWebSocket).mockImplementation((onMessage, onError, onOpen, onClose) => {
      const index = handlers.length
      handlers.push({
        onMessage: onMessage as any,
        onError: (onError ?? (() => {})) as any,
        onOpen: (onOpen ?? (() => {})) as any,
        onClose: (onClose ?? (() => {})) as any,
      })
      return sockets[index] ?? sockets[1]
    })

    try {
      // Première socket, remplacée après le départ du seul consommateur.
      const unsubscribeFirst = telemetrySocket.subscribe(() => {})
      unsubscribeFirst()
      vi.advanceTimersByTime(0)
      expect(sockets[0].close).toHaveBeenCalledTimes(1)

      // Nouveau consommateur : une seule nouvelle connexion.
      const received: any[] = []
      const errors: any[] = []
      const unsubscribeSecond = telemetrySocket.subscribe(
        (data) => received.push(data),
        (err) => errors.push(err)
      )
      expect(createWebSocket).toHaveBeenCalledTimes(2)

      // Événements tardifs de la socket remplacée : ni notification, ni reconnexion.
      handlers[0].onMessage({ late: true })
      handlers[0].onError({ message: 'late error' })
      expect(received).toEqual([])
      expect(errors).toEqual([])

      vi.advanceTimersByTime(10000)
      expect(createWebSocket).toHaveBeenCalledTimes(2)

      // Une vraie erreur de la socket courante : une notification et une reconnexion.
      handlers[1].onError({ message: 'boom' })
      expect(errors).toEqual([{ message: 'boom' }])
      expect(createWebSocket).toHaveBeenCalledTimes(2)

      vi.advanceTimersByTime(3000)
      expect(createWebSocket).toHaveBeenCalledTimes(3)

      // Une seule reconnexion : le minuteur n'est pas réarmé une seconde fois.
      vi.advanceTimersByTime(10000)
      expect(createWebSocket).toHaveBeenCalledTimes(3)

      // Laisse la fermeture différée se vider avant de rendre les vrais minuteurs.
      unsubscribeSecond()
      vi.advanceTimersByTime(0)
    } finally {
      vi.useRealTimers()
    }
  })
})
