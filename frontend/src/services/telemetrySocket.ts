import { createWebSocket } from './websocketService'
import type { WSMessage } from '../types/websocket'

type MessageListener = (data: WSMessage) => void
type ErrorListener = (err: any) => void
type StatusListener = (connected: boolean) => void

// Reconnexion automatique avec backoff exponentiel : 1 s, 2 s, 4 s, 8 s,
// plafonné à 15 s. Le compteur repart à zéro dès qu'une connexion revit.
const RECONNECT_BASE_DELAY_MS = 1000
const RECONNECT_MAX_DELAY_MS = 15000

/**
 * Connexion WebSocket unique de l'application : une seule socket est ouverte
 * quel que soit le nombre de pages abonnées, et elle est libérée quand la
 * dernière se désabonne.
 *
 * La fermeture est différée d'un tick : en développement, React StrictMode
 * démonte puis remonte immédiatement les effets, et ce remontage réutilise la
 * socket au lieu d'en ouvrir une seconde.
 */
class SharedTelemetrySocket {
  private socket: WebSocket | null = null
  private reconnectTimer: number | null = null
  private closeTimer: number | null = null
  private messageListeners = new Set<MessageListener>()
  private errorListeners = new Set<ErrorListener>()
  private statusListeners = new Set<StatusListener>()
  private connected = false
  /** Version de la socket courante : ignore les événements d'une socket remplacée. */
  private generation = 0
  /** Nombre de tentatives de reconnexion consécutives (backoff). */
  private reconnectAttempt = 0

  subscribe(onMessage: MessageListener, onError?: ErrorListener): () => void {
    // Un remontage immédiat annule la fermeture en attente et garde la socket.
    this.cancelPendingClose()
    this.messageListeners.add(onMessage)
    if (onError) this.errorListeners.add(onError)
    this.ensureConnection()

    return () => {
      this.messageListeners.delete(onMessage)
      if (onError) this.errorListeners.delete(onError)
      if (this.messageListeners.size === 0) this.scheduleClose()
    }
  }

  onStatus(listener: StatusListener): () => void {
    this.statusListeners.add(listener)
    listener(this.connected)
    return () => {
      this.statusListeners.delete(listener)
    }
  }

  isConnected(): boolean {
    return this.connected
  }

  reconnect(): void {
    // On garde la connexion : une fermeture déjà programmée ne doit pas
    // atteindre la socket qu'on va ouvrir.
    this.cancelPendingClose()
    this.reconnectAttempt = 0
    this.closeSocket()
    this.connect()
  }

  private setConnected(value: boolean): void {
    if (this.connected === value) return
    this.connected = value
    this.statusListeners.forEach((listener) => listener(value))
  }

  private isStale(generation: number): boolean {
    return generation !== this.generation
  }

  private ensureConnection(): void {
    // 0 = CONNECTING, 1 = OPEN : cette socket convient déjà.
    if (this.socket && (this.socket.readyState === 0 || this.socket.readyState === 1)) return
    this.connect()
  }

  private connect(): void {
    // Toute nouvelle socket rend obsolète une reconnexion déjà programmée :
    // sinon un abonné arrivé pendant l'attente laisserait le minuteur ouvrir
    // une seconde connexion vivante.
    this.clearReconnectTimer()
    const generation = ++this.generation

    this.socket = createWebSocket(
      // Le transport livre du JSON non typé ; le contrat des clés est garanti
      // par les tests de contrat, pas par cette conversion.
      (data: WSMessage) => {
        if (this.isStale(generation)) return
        // Un message prouve que la connexion est saine : le backoff repart.
        this.reconnectAttempt = 0
        this.setConnected(true)
        this.messageListeners.forEach((listener) => listener(data))
      },
      (err) => {
        if (this.isStale(generation)) return
        this.errorListeners.forEach((listener) => listener(err))
        this.handleDisconnect(generation)
      },
      () => {
        if (!this.isStale(generation)) {
          this.reconnectAttempt = 0
          this.setConnected(true)
        }
      },
      () => this.handleDisconnect(generation)
    )
  }

  private handleDisconnect(generation: number): void {
    if (this.isStale(generation)) return
    this.setConnected(false)
    this.scheduleReconnect()
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer !== null || this.messageListeners.size === 0) return
    const delay = Math.min(
      RECONNECT_BASE_DELAY_MS * 2 ** this.reconnectAttempt,
      RECONNECT_MAX_DELAY_MS
    )
    this.reconnectAttempt += 1
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null
      if (this.messageListeners.size > 0) this.connect()
    }, delay)
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer === null) return
    window.clearTimeout(this.reconnectTimer)
    this.reconnectTimer = null
  }

  /**
   * Un minuteur de fermeture ne peut exister que sans abonné : tout nouvel
   * abonné l'annule (`subscribe`), et avec un abonné aucune nouvelle socket
   * n'est créée sans passer par `reconnect` qui l'annule aussi. Il ne peut donc
   * pas fermer une socket réutilisée.
   */
  private scheduleClose(): void {
    this.clearReconnectTimer()
    if (this.closeTimer !== null) return
    this.closeTimer = window.setTimeout(() => {
      this.closeTimer = null
      if (this.messageListeners.size === 0) this.closeSocket()
    }, 0)
  }

  private cancelPendingClose(): void {
    if (this.closeTimer === null) return
    window.clearTimeout(this.closeTimer)
    this.closeTimer = null
  }

  private closeSocket(): void {
    if (!this.socket) return
    const socket = this.socket
    this.socket = null
    // Invalide les callbacks de la socket qu'on vient de fermer.
    this.generation += 1
    socket.close()
    this.setConnected(false)
  }
}

export const telemetrySocket = new SharedTelemetrySocket()
