import { useCallback, useEffect, useMemo, useState } from 'react'
import { apiService } from '../services/apiService'
import { useWebSocket } from '../hooks/useWebSocket'
import type { EcuStatus } from '../types/ecu'
import type { DbcMessage } from '../types/dbc'
import { Activity, AlertTriangle, CheckCircle, Cpu, Monitor, Radio, XCircle, RefreshCw, Zap, Crown, Stethoscope } from 'lucide-react'
import type { EcuPriorityResponse } from '../types/ecu'

const POLL_INTERVAL_MS = 2000

/** Icône par type d'ECU (présentation uniquement, la donnée vient de l'API). */
const TYPE_ICONS: Record<string, React.ElementType> = {
  ADAS_ECU: AlertTriangle,
  VCU: Activity,
  Dashboard_ECU: Monitor,
  Diagnostic_ECU: Stethoscope,
}

/** Libellés lisibles ; toute clé inconnue est humanisée automatiquement. */
const FIELD_LABELS: Record<string, string> = {
  adas_mode: 'Mode ADAS',
  obstacle_detected: 'Obstacle détecté',
  obstacle_distance_m: 'Distance obstacle',
  relative_speed_mps: 'Vitesse relative',
  collision_risk_level: 'Risque collision',
  fcw_active: 'FCW',
  aeb_active: 'AEB',
  vehicle_speed_kmh: 'Vitesse',
  target_speed_kmh: 'Vitesse cible',
  acceleration_mps2: 'Accélération',
  throttle_position_pct: 'Couple appliqué',
  effective_throttle_pct: 'Couple appliqué',
  driver_throttle_pct: 'Pédale conducteur',
  brake_pressure_bar: 'Pression frein',
  brake_force_n: 'Force de freinage',
  brake_request_active: 'Commande de frein',
  uptime_s: 'Disponibilité',
  error_count: 'Erreurs détectées',
  last_error_code: 'Dernier code défaut',
  frames_observed: 'Trames observées',
  published_count: 'Trames publiées',
  current_speed_kmh: 'Vitesse affichée',
  current_alert_type: "Type d'alerte",
  current_alert_level: "Niveau d'alerte",
  alert_count: 'Alertes enregistrées',
}

const UNIT_BY_SUFFIX: [string, string][] = [
  ['_kmh', 'km/h'],
  ['_mps2', 'm/s²'],
  ['_mps', 'm/s'],
  ['_bar', 'bar'],
  ['_pct', '%'],
  ['_m', 'm'],
  ['_s', 's'],
]

function fieldLabel(key: string): string {
  if (FIELD_LABELS[key]) return FIELD_LABELS[key]
  const words = key.replace(/_/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function unitFor(key: string): string {
  return UNIT_BY_SUFFIX.find(([suffix]) => key.endsWith(suffix))?.[1] ?? ''
}

function formatValue(value: unknown): string {
  if (typeof value === 'boolean') return value ? 'Oui' : 'Non'
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(2)
  return String(value)
}

function timeAgo(timestamp: number | null, nowMs: number): string {
  if (!timestamp) return 'aucun message'
  const seconds = Math.max(0, nowMs / 1000 - timestamp)
  if (seconds < 1) return "à l'instant"
  if (seconds < 60) return `il y a ${seconds.toFixed(0)} s`
  return `il y a ${(seconds / 60).toFixed(0)} min`
}

function hexId(id: number): string {
  return `0x${id.toString(16).toUpperCase().padStart(3, '0')}`
}

export default function ECUMonitoringPage() {
  const [ecus, setEcus] = useState<EcuStatus[]>([])
  const [messages, setMessages] = useState<DbcMessage[]>([])
  const [error, setError] = useState<string | null>(null)
  const [dbcError, setDbcError] = useState<string | null>(null)
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [lastFrameAt, setLastFrameAt] = useState<number | null>(null)
  const [priority, setPriority] = useState<EcuPriorityResponse | null>(null)

  // Même connexion WebSocket que les autres pages (aucune socket dédiée) :
  // elle sert ici uniquement d'indicateur de flux télémétrie en direct.
  const handleTelemetry = useCallback(() => setLastFrameAt(Date.now()), [])
  const { isConnected: wsConnected, isStale, reconnect } = useWebSocket(handleTelemetry)

  // Le DBC est statique : une seule lecture au montage, jamais dans la boucle
  // de rafraîchissement.
  useEffect(() => {
    apiService
      .getDbcMessages()
      .then((res) => {
        setMessages(res.data.messages ?? [])
        setDbcError(null)
      })
      .catch((e: unknown) => setDbcError(e instanceof Error ? e.message : 'DBC indisponible'))
  }, [])

  // Seul l'état des ECU (donnée vivante) est interrogé périodiquement.
  const loadStatus = useCallback(async () => {
    try {
      const res = await apiService.getEcuStatus()
      setEcus(res.data.ecus ?? [])
      setUpdatedAt(new Date())
      setError(null)
      try {
        const pres = await apiService.getEcuPriority()
        setPriority(pres.data)
      } catch {
        // Ne pas conserver un ECU prioritaire qui n'est plus confirmé.
        setPriority(null)
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'API injoignable')
    }
  }, [])

  useEffect(() => {
    loadStatus()
    const poll = window.setInterval(loadStatus, POLL_INTERVAL_MS)
    return () => window.clearInterval(poll)
  }, [loadStatus])

  useEffect(() => {
    const tick = window.setInterval(() => setNowMs(Date.now()), 1000)
    return () => window.clearInterval(tick)
  }, [])

  // Messages publiés par chaque ECU, lus dans le DBC (champ `sender`).
  const publishedByEcu = useMemo(() => {
    const map: Record<string, DbcMessage[]> = {}
    for (const message of messages) {
      const senders = message.sender.split(',').map((s) => s.trim()).filter(Boolean)
      for (const sender of senders) {
        if (!map[sender]) map[sender] = []
        map[sender].push(message)
      }
    }
    return map
  }, [messages])

  // Nœuds définis par le DBC mais sans ECU instanciée côté backend.
  const dbcSenders = useMemo(
    () =>
      Array.from(
        new Set(
          messages
            .flatMap((m) => m.sender.split(',').map((s) => s.trim()))
            .filter(Boolean)
        )
      ),
    [messages]
  )
  const simulatedTypes = new Set(ecus.map((ecu) => ecu.type))
  const notSimulated = dbcSenders.filter((sender) => !simulatedTypes.has(sender))

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap justify-between items-start gap-3">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-primary to-cyan-400 flex items-center justify-center shadow-md shadow-primary/25">
            <Cpu className="h-5 w-5 text-white" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-white tracking-tight">Monitoring ECU</h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              État des unités de contrôle embarquées — source : /api/ecus/status et DBC
            </p>
          </div>
        </div>
        <div className="text-right text-xs text-gray-500">
          {updatedAt ? `Mis à jour à ${updatedAt.toLocaleTimeString('fr-FR')}` : 'Chargement…'}
          <span className="block">Rafraîchi toutes les {POLL_INTERVAL_MS / 1000} s</span>
          <span className={`block ${isStale ? 'text-amber-400' : wsConnected ? 'text-green-400' : 'text-gray-600'}`}>
            Flux WebSocket partagé : {isStale ? 'flux gelé' : wsConnected ? 'connecté' : 'hors ligne'}
            {lastFrameAt !== null &&
              ` — dernière trame il y a ${Math.max(0, Math.round((nowMs - lastFrameAt) / 1000))} s`}
          </span>
          {isStale && (
            <button onClick={reconnect} className="inline-flex items-center gap-1 mt-1 text-xs text-gray-300 hover:text-white underline">
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              Reconnecter
            </button>
          )}
        </div>
      </div>

      {priority && (
        <div className="flex items-center gap-3 px-4 py-3 bg-amber-500/10 border border-amber-500/30 rounded-lg text-sm text-amber-200">
          <Crown className="h-5 w-5 text-amber-400 flex-shrink-0" aria-hidden="true" />
          <div className="flex-1">
            <span className="font-semibold">ECU prioritaire : {priority.priority_ecu}</span>
            <span className="text-amber-300/80 ml-2">— {priority.priority_reason}</span>
            <span className="text-amber-300/60 ml-2 text-xs">(score {priority.priority_score}, métrique {priority.metric})</span>
          </div>
          <Zap className="h-4 w-4 text-amber-400" aria-hidden="true" />
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 px-4 py-3 bg-red-900/20 border border-red-800 rounded-lg text-sm text-red-300">
          <XCircle className="h-4 w-4 flex-shrink-0" aria-hidden="true" />
          État des ECU indisponible : {error}
        </div>
      )}

      {dbcError && (
        <div className="flex items-center gap-2 px-4 py-3 bg-yellow-900/20 border border-yellow-800 rounded-lg text-sm text-yellow-300">
          <XCircle className="h-4 w-4 flex-shrink-0" aria-hidden="true" />
          DBC indisponible : {dbcError} — les trames publiées ne sont pas affichées.
        </div>
      )}

      {ecus.length === 0 && !error ? (
        <p className="text-sm text-gray-500 py-8 text-center">Aucune ECU rapportée par /api/ecus/status.</p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {ecus.map((ecu) => {
            const Icon = TYPE_ICONS[ecu.type] ?? Radio
            const published = publishedByEcu[ecu.type] ?? []
            const metrics = Object.entries(ecu.extra).filter(([, value]) => value !== null && value !== undefined)

            return (
              <div
                key={ecu.id}
                className={`bg-gray-900 border rounded-xl p-6 flex flex-col gap-4 ${
                  ecu.connected ? 'border-green-800' : 'border-red-800'
                }`}
              >
                <div className="flex items-start justify-between">
                  <div className="flex items-center gap-3">
                    <div className="h-10 w-10 rounded-lg bg-gray-800 flex items-center justify-center">
                      <Icon className={ecu.active ? 'h-5 w-5 text-green-400' : 'h-5 w-5 text-gray-500'} aria-hidden="true" />
                    </div>
                    <div>
                      <h2 className="font-bold text-white text-base leading-none">{ecu.id}</h2>
                      <p className="text-xs mt-0.5 text-gray-400">{ecu.type}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {ecu.priority && (
                      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-500/20 border border-amber-500/40 text-amber-300 text-[10px] font-bold uppercase tracking-wider">
                        <Crown className="h-3 w-3" aria-hidden="true" />
                        Prioritaire
                      </span>
                    )}
                    <div className="flex items-center gap-1">
                      {ecu.active ? (
                        <CheckCircle className="h-4 w-4 text-green-400" aria-label="ECU active" />
                      ) : (
                        <XCircle className="h-4 w-4 text-red-400" aria-label="ECU inactive" />
                      )}
                      <span className={`text-xs ${ecu.active ? 'text-green-400' : 'text-red-400'}`}>
                        {ecu.active ? 'Active' : 'Inactive'}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-500">
                  <span>{ecu.connected ? 'Connectée au bus' : 'Hors bus'}</span>
                  <span>{ecu.message_count} messages reçus</span>
                  <span>{timeAgo(ecu.last_message_time, nowMs)}</span>
                </div>

                {metrics.length > 0 && (
                  <div className="space-y-1.5">
                    {metrics.map(([key, value]) => {
                      const unit = unitFor(key)
                      const numeric = typeof value === 'number'
                      const isRisk = key === 'collision_risk_level' && numeric && value > 0
                      return (
                        <div key={key} className="flex justify-between items-center text-sm gap-3">
                          <span className="text-gray-400 truncate">{fieldLabel(key)}</span>
                          <span className={`font-medium tabular-nums ${isRisk ? 'text-red-400' : 'text-white'}`}>
                            {formatValue(value)}
                            {numeric && unit ? ` ${unit}` : ''}
                          </span>
                        </div>
                      )
                    })}
                  </div>
                )}

                <div className="border-t border-gray-800 pt-3 space-y-2">
                  <p className="text-xs text-gray-500 mb-1">Publie (DBC) :</p>
                  {published.length === 0 ? (
                    <p className="text-xs text-gray-600">Aucune trame déclarée dans le DBC</p>
                  ) : (
                    <div className="flex flex-wrap gap-1">
                      {published.map((message) => (
                        <span
                          key={message.frame_id}
                          className="px-1.5 py-0.5 bg-violet-900/30 border border-violet-800 rounded text-xs text-violet-300 font-mono"
                          title={`${message.name} — DLC ${message.dlc}`}
                        >
                          {message.name} ({hexId(message.frame_id)})
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      <div className="bg-gray-900 border border-gray-800 rounded-xl p-6">
        <h2 className="text-sm font-semibold text-gray-300 mb-4">Topologie du bus CAN</h2>
        <div className="flex flex-col sm:flex-row items-center justify-around gap-4 text-center text-xs relative">
          {ecus.map((ecu) => (
            <div key={ecu.id} className="flex flex-col items-center gap-2 relative">
              <div
                className={`h-12 w-12 rounded-full border-2 flex items-center justify-center font-bold text-xs transition-all ${
                  ecu.priority
                    ? 'bg-amber-500/20 border-amber-400 text-amber-300 shadow-lg shadow-amber-500/30 animate-pulse'
                    : ecu.connected
                      ? 'bg-violet-900/40 border-violet-700 text-violet-300'
                      : 'bg-gray-800 border-gray-700 text-gray-500'
                }`}
              >
                {ecu.priority ? <Crown className="h-5 w-5" aria-hidden="true" /> : 'ECU'}
              </div>
              <span className={ecu.connected ? 'text-gray-300' : 'text-gray-500'}>{ecu.type}</span>
              {ecu.priority && (
                <span className="text-[10px] text-amber-400 font-semibold">PRIORITAIRE</span>
              )}
            </div>
          ))}
          {notSimulated.map((sender) => (
            <div key={sender} className="flex flex-col items-center gap-2">
              <div className="h-10 w-10 rounded-full border border-dashed border-gray-600 flex items-center justify-center text-gray-500 font-bold text-xs">
                —
              </div>
              <span className="text-gray-500">{sender} (non simulée)</span>
            </div>
          ))}
        </div>
        <div className="mt-4 flex items-center justify-center">
          <div className="h-px w-full max-w-md bg-gradient-to-r from-transparent via-violet-600 to-transparent" aria-hidden="true" />
        </div>
        <p className="text-center text-xs text-gray-500 mt-2">
          Bus CAN virtuel — {ecus.filter((ecu) => ecu.connected).length}/{ecus.length} ECU connectées
        </p>
      </div>
    </div>
  )
}
