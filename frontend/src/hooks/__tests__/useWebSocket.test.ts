import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, renderHook } from '@testing-library/react'
import { useWebSocket, WATCHDOG_MS } from '../useWebSocket'

vi.mock('../../services/websocketService', () => ({
  createWebSocket: vi.fn() as any,
})) as any

import { createWebSocket } from '../../services/websocketService'
import { telemetrySocket } from '../../services/telemetrySocket'

const telemetryMessage = (seq: number, sessionId = 'session-1') => ({
  type: 'telemetry' as const,
  session_id: sessionId,
  seq,
  timestamp: '2026-01-01T00:00:00+00:00',
  data: {},
})

describe('useWebSocket', () => {
  beforeEach(async () => {
    vi.clearAllMocks()
    // La socket partagée est un singleton : le démontage du test précédent
    // programme sa fermeture au tick suivant. On le laisse se vider pour que
    // chaque test reparte d'une connexion neuve.
    await new Promise((resolve) => setTimeout(resolve, 0))
  })

  it('should return isConnected false initially', () => {
    const mockSocket = { readyState: 1, close: vi.fn() } as any
    vi.mocked(createWebSocket).mockReturnValue(mockSocket)

    const { result } = renderHook(() => useWebSocket(() => {}, () => {}))

    expect(createWebSocket).toHaveBeenCalled()
    expect(result.current.isConnected).toBe(false)
    expect(result.current.isStale).toBe(false)
  })

  it('should return a reconnect function', () => {
    const mockSocket = { readyState: 1, close: vi.fn() } as any
    vi.mocked(createWebSocket).mockReturnValue(mockSocket)

    const { result } = renderHook(() => useWebSocket(() => {}, () => {}))

    expect(typeof result.current.reconnect).toBe('function')
  })

  it('should pass onError callback when error occurs', () => {
    const mockSocket = { readyState: 1, close: vi.fn() } as any
    let capturedErrorCallback: any

    vi.mocked(createWebSocket).mockImplementation((_onMsg, onErr, _onOpen, _onClose) => {
      capturedErrorCallback = onErr
      return mockSocket
    })

    const onError = vi.fn()
    renderHook(() => useWebSocket(() => {}, onError))

    expect(typeof capturedErrorCallback).toBe('function')

    act(() => {
      capturedErrorCallback({ message: 'Connection failed' })
    })

    expect(onError).toHaveBeenCalledWith({ message: 'Connection failed' })
  })

  it('should flag a stalled stream when seq stops increasing', () => {
    const mockSocket = { readyState: 1, close: vi.fn() } as any
    let emitted: (data: any) => void = () => {}

    vi.mocked(createWebSocket).mockImplementation((onMessage) => {
      emitted = onMessage
      return mockSocket
    })

    const onMessage = vi.fn()
    const { result } = renderHook(() => useWebSocket(onMessage))

    // Premier message : rien à comparer, le flux est frais.
    act(() => emitted(telemetryMessage(1)))
    expect(result.current.isStale).toBe(false)

    // Le compteur progresse : toujours frais.
    act(() => emitted(telemetryMessage(2)))
    expect(result.current.isStale).toBe(false)

    // Le compteur stagne : les données ne sont plus rafraîchies.
    act(() => emitted(telemetryMessage(2)))
    expect(result.current.isStale).toBe(true)
    expect(onMessage).toHaveBeenCalledTimes(3)

    // Il repart : le flux est de nouveau frais.
    act(() => emitted(telemetryMessage(3)))
    expect(result.current.isStale).toBe(false)
  })

  it('should ignore messages without a valid seq', () => {
    const mockSocket = { readyState: 1, close: vi.fn() } as any
    let emitted: (data: any) => void = () => {}

    vi.mocked(createWebSocket).mockImplementation((onMessage) => {
      emitted = onMessage
      return mockSocket
    })

    const onMessage = vi.fn()
    const { result } = renderHook(() => useWebSocket(onMessage))

    act(() => emitted(telemetryMessage(1)))
    act(() => emitted(telemetryMessage(2)))
    expect(result.current.isStale).toBe(false)

    // Message sans seq : pas de comparaison, pas de gel, pas de corruption du
    // dernier seq connu.
    act(() => emitted({ type: 'telemetry', session_id: 'session-1', timestamp: '2026-01-01T00:00:00+00:00', data: {} }))
    expect(result.current.isStale).toBe(false)
    expect(onMessage).toHaveBeenCalledTimes(3)

    // Le dernier seq valide reste 2 : un message qui stagne déclenche le gel.
    act(() => emitted(telemetryMessage(2)))
    expect(result.current.isStale).toBe(true)
  })

  it('should reset stale state on reconnect', () => {
    const mockSocket = { readyState: 1, close: vi.fn() } as any
    let emitted: (data: any) => void = () => {}

    vi.mocked(createWebSocket).mockImplementation((onMessage) => {
      emitted = onMessage
      return mockSocket
    })

    const onMessage = vi.fn()
    const { result } = renderHook(() => useWebSocket(onMessage))

    act(() => emitted(telemetryMessage(1)))
    act(() => emitted(telemetryMessage(2)))
    act(() => emitted(telemetryMessage(2)))
    expect(result.current.isStale).toBe(true)

    // Reconnexion : le compteur backend repart, le gel doit disparaître.
    act(() => {
      telemetrySocket.reconnect()
    })

    // Un message sur la nouvelle socket remet le flux à zéro.
    act(() => emitted(telemetryMessage(1)))
    expect(result.current.isStale).toBe(false)
  })

  it('should flag stale after WATCHDOG_MS without a frame and reset on next frame', () => {
    vi.useFakeTimers()
    try {
      const mockSocket = { readyState: 1, close: vi.fn() } as any
      let emitted: (data: any) => void = () => {}

      vi.mocked(createWebSocket).mockImplementation((onMessage) => {
        emitted = onMessage
        return mockSocket
      })

      const onMessage = vi.fn()
      const { result } = renderHook(() => useWebSocket(onMessage))

      // Première trame : flux frais, watchdog armé.
      act(() => emitted(telemetryMessage(1)))
      expect(result.current.isStale).toBe(false)

      // Aucune trame pendant WATCHDOG_MS : le flux est gelé.
      act(() => {
        vi.advanceTimersByTime(WATCHDOG_MS)
      })
      expect(result.current.isStale).toBe(true)

      // Une nouvelle trame fait repartir le flux.
      act(() => emitted(telemetryMessage(2)))
      expect(result.current.isStale).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('should reset lastSeq when session_id changes (backend restart)', () => {
    const mockSocket = { readyState: 1, close: vi.fn() } as any
    let emitted: (data: any) => void = () => {}

    vi.mocked(createWebSocket).mockImplementation((onMessage) => {
      emitted = onMessage
      return mockSocket
    })

    const onMessage = vi.fn()
    const { result } = renderHook(() => useWebSocket(onMessage))

    act(() => emitted(telemetryMessage(1)))
    act(() => emitted(telemetryMessage(2)))
    act(() => emitted(telemetryMessage(2)))
    expect(result.current.isStale).toBe(true)

    // Redémarrage backend : nouveau session_id, compteur repart de 1.
    act(() => emitted(telemetryMessage(1, 'session-2')))
    expect(result.current.isStale).toBe(false)
    expect(result.current.sessionId).toBe('session-2')
  })
})
