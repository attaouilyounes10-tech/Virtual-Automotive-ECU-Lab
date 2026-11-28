import type { TelemetryResponse } from './telemetry'

/** Message diffusé sur `/api/ws/live`. */
export interface WSMessage {
  type: 'telemetry'
  /** Identifiant de session du backend : change au redémarrage du processus. */
  session_id: string
  /** Compteur strictement croissant : un flux gelé stagne. */
  seq: number
  timestamp: string
  data: TelemetryResponse
}
