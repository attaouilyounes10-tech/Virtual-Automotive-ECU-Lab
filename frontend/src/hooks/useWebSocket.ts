import { useCallback, useEffect, useRef, useState } from 'react'
import { telemetrySocket } from '../services/telemetrySocket'
import type { WSMessage } from '../types/websocket'

/** Délai sans trame après lequel le flux est considéré gelé (ms). */
export const WATCHDOG_MS = 3000

export function useWebSocket(
  onMessage: (data: WSMessage) => void,
  onError?: (err: any) => void
) {
  const [isConnected, setIsConnected] = useState(() => telemetrySocket.isConnected())
  const [isStale, setIsStale] = useState(false)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [lastMessageAt, setLastMessageAt] = useState<number | null>(null)
  const lastSeqRef = useRef<number | null>(null)
  const sessionIdRef = useRef<string | null>(null)
  const onMessageRef = useRef(onMessage)
  const onErrorRef = useRef(onError)
  onMessageRef.current = onMessage
  onErrorRef.current = onError

  useEffect(() => {
    let watchdog: number | null = null
    const clearWatchdog = () => {
      if (watchdog !== null) {
        window.clearTimeout(watchdog)
        watchdog = null
      }
    }
    const armWatchdog = () => {
      clearWatchdog()
      watchdog = window.setTimeout(() => setIsStale(true), WATCHDOG_MS)
    }

    const unsubscribeStatus = telemetrySocket.onStatus((connected) => {
      if (connected) {
        lastSeqRef.current = null
        setIsStale(false)
        armWatchdog()
      } else {
        clearWatchdog()
      }
      setIsConnected(connected)
    })

    const handleMessage = (data: WSMessage) => {
      // Horodatage local de réception : sert d'indicateur « dernier message »
      // et distingue un flux réellement muet d'un simple manque de données.
      setLastMessageAt(Date.now())
      // Un nouveau session_id signale un redémarrage du backend : on réinitialise
      // le dernier seq (et donc la détection de gel) pour éviter un faux positif.
      if (data.session_id !== sessionIdRef.current) {
        sessionIdRef.current = data.session_id
        setSessionId(data.session_id)
        lastSeqRef.current = null
        setIsStale(false)
      }

      const seq = data.seq
      if (Number.isFinite(seq)) {
        setIsStale(lastSeqRef.current !== null && seq <= lastSeqRef.current)
        lastSeqRef.current = seq
      }
      onMessageRef.current(data)
      armWatchdog()
    }

    const unsubscribe = telemetrySocket.subscribe(handleMessage, (err) => onErrorRef.current?.(err))
    return () => {
      clearWatchdog()
      unsubscribe()
      unsubscribeStatus()
    }
  }, [])

  const reconnect = useCallback(() => telemetrySocket.reconnect(), [])

  return { isConnected, isStale, reconnect, sessionId, lastMessageAt }
}