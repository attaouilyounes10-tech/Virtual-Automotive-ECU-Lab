import { useState, useEffect, useCallback, useRef } from 'react'
import { apiService } from '../services/apiService'
import { useWebSocket } from '../hooks/useWebSocket'
import type { TelemetryResponse } from '../types/telemetry'
import type { WSMessage } from '../types/websocket'
import MetricCard from '../components/ui/MetricCard'
import DashcamPanel from '../components/ui/DashcamPanel'
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from 'recharts'
import {
  Activity,
  AlertTriangle,
  Gauge,
  RefreshCw,
  ShieldAlert,
  Video,
  Wind,
  Zap,
} from 'lucide-react'

interface SpeedPoint { t: number; speed: number; target: number }
const MAX_PTS = 90

export default function VehicleTelemetryPage() {
  const [telemetry, setTelemetry] = useState<TelemetryResponse | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [history, setHistory] = useState<SpeedPoint[]>([])
  const tickRef = useRef(0)

  useEffect(() => {
    apiService
      .getTelemetry()
      .then((r) => {
        setTelemetry(r.data)
        setLoadError(null)
      })
      .catch((e: unknown) =>
        setLoadError(e instanceof Error ? e.message : 'Télémétrie indisponible')
      )
  }, [])

  const handleMessage = useCallback((data: WSMessage) => {
    const d = data?.data
    if (!d) return
    setTelemetry(d)
    setLoadError(null)
    tickRef.current += 1
    setHistory((prev) =>
      [...prev, { t: tickRef.current, speed: d.speed_kmh ?? 0, target: d.target_speed_kmh ?? 0 }].slice(-MAX_PTS)
    )
  }, [])

  const { isConnected, isStale, reconnect } = useWebSocket(handleMessage)

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex justify-between items-start flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-primary to-cyan-400 flex items-center justify-center shadow-md shadow-primary/25">
            <Gauge className="h-5 w-5 text-white" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-white tracking-tight">Télémétrie Véhicule</h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              Pilotage et télémétrie temps réel par la vidéo dashcam
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`h-2 w-2 rounded-full ${
              isStale ? 'bg-amber-400' : isConnected ? 'bg-cyan-400 animate-pulse' : 'bg-gray-500'
            }`}
            aria-hidden="true"
          />
          <span
            className={`text-sm font-medium ${
              isStale ? 'text-amber-400' : isConnected ? 'text-cyan-300' : 'text-gray-400'
            }`}
          >
            {isStale ? 'Flux gelé' : isConnected ? 'Pilotage vidéo' : 'En attente de la vidéo'}
          </span>
          {isStale && (
            <button
              onClick={reconnect}
              className="ml-2 flex items-center gap-1 text-xs text-gray-300 hover:text-white underline"
            >
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              Reconnecter
            </button>
          )}
        </div>
      </div>

      {loadError && (
        <div
          role="alert"
          className="flex items-start gap-2 px-4 py-3 bg-red-900/20 border border-red-800 rounded-lg text-sm text-red-300"
        >
          <AlertTriangle className="h-4 w-4 mt-0.5 flex-shrink-0" aria-hidden="true" />
          <div>
            <p className="font-medium">Télémétrie indisponible</p>
            <p className="text-xs text-red-400/80 mt-0.5">{loadError}</p>
          </div>
        </div>
      )}

      {/* Source unique : la vidéo dashcam */}
      <DashcamPanel />

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
        <div className="lg:col-span-1 space-y-4">
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
            <div className="flex items-center gap-2">
              <Video className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              <p className="text-sm font-semibold text-cyan-300">Pilotage vidéo</p>
            </div>
            <p className="text-xs text-gray-400 mt-2">
              La perception de la séquence dashcam alimente le VCU, l'ADAS et le bus
              CAN. Utilisez le panneau vidéo ci-dessus pour importer, lire, mettre
              en pause ou redémarrer la séquence.
            </p>
          </div>

          {telemetry && (
            <div className="bg-gray-900 border border-gray-800 rounded-xl p-4 text-xs space-y-2">
              <div className="flex justify-between">
                <span className="text-gray-400">Flux CAN</span>
                <span className={isStale ? 'text-amber-400' : isConnected ? 'text-green-400' : 'text-red-400'}>
                  {isStale ? 'Gelé' : isConnected ? 'Connecté' : 'Déconnecté'}
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Right: telemetry + chart */}
        <div className="lg:col-span-3 space-y-5">
          {/* KPI row */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-3 gap-4">
            <MetricCard
              title="Vitesse"
              value={telemetry?.speed_kmh ?? 0}
              unit="km/h"
              icon={Wind}
              status={(telemetry?.speed_kmh ?? 0) > 130 ? 'error' : (telemetry?.speed_kmh ?? 0) > 100 ? 'warning' : 'neutral'}
            />
            <MetricCard
              title="Vitesse cible"
              value={telemetry?.target_speed_kmh ?? 0}
              unit="km/h"
              icon={Gauge}
              status="neutral"
            />
            <MetricCard
              title="Accélération"
              value={telemetry?.acceleration_mps2 ?? 0}
              unit="m/s²"
              icon={Activity}
              status={Math.abs(telemetry?.acceleration_mps2 ?? 0) > 3 ? 'warning' : 'neutral'}
            />
            <MetricCard
              title="Accélérateur"
              value={telemetry?.throttle_position_pct ?? 0}
              unit="%"
              icon={Wind}
              status="neutral"
            />
            <MetricCard
              title="Frein"
              value={telemetry?.brake_pressure_bar ?? 0}
              unit="bar"
              icon={ShieldAlert}
              status={(telemetry?.brake_pressure_bar ?? 0) > 10 ? 'warning' : 'neutral'}
            />
            <MetricCard
              title="Obstacle"
              value={telemetry?.obstacle_distance_m ?? 0}
              unit="m"
              icon={AlertTriangle}
              status={telemetry?.obstacle_detected ? 'error' : 'neutral'}
            />
          </div>

          {/* ADAS row */}
          <div className="grid grid-cols-2 gap-4">
            <MetricCard
              title="FCW"
              value={telemetry?.fcw_active ? 'Actif' : 'Inactif'}
              unit=""
              icon={ShieldAlert}
              status={telemetry?.fcw_active ? 'warning' : 'neutral'}
            />
            <MetricCard
              title="AEB"
              value={telemetry?.aeb_active ? 'Actif 🛑' : 'Inactif'}
              unit=""
              icon={Zap}
              status={telemetry?.aeb_active ? 'error' : 'neutral'}
            />
          </div>

          {/* Speed chart */}
          <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
            <h2 className="text-sm font-semibold text-gray-300 mb-3">
              Évolution de la vitesse
            </h2>
            <ResponsiveContainer width="100%" height={180}>
              <AreaChart data={history} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
                <defs>
                  <linearGradient id="gSpeed" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#22c55e" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="#22c55e" stopOpacity={0} />
                  </linearGradient>
                  <linearGradient id="gTarget" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#7c3aed" stopOpacity={0.2} />
                    <stop offset="95%" stopColor="#7c3aed" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
                <XAxis dataKey="t" hide />
                <YAxis
                  domain={[0, 'auto']}
                  tick={{ fill: '#6b7280', fontSize: 11 }}
                  tickLine={false}
                  axisLine={false}
                />
                <Tooltip
                  contentStyle={{ background: '#111827', border: '1px solid #374151', fontSize: 12 }}
                  labelFormatter={() => ''}
                  formatter={(v: number, name: string) => [
                    `${v.toFixed(1)} km/h`,
                    name === 'speed' ? 'Vitesse' : 'Cible',
                  ]}
                />
                <Area
                  type="monotone"
                  dataKey="target"
                  stroke="#7c3aed"
                  strokeDasharray="4 4"
                  strokeWidth={1.5}
                  fill="url(#gTarget)"
                  dot={false}
                  isAnimationActive={false}
                />
                <Area
                  type="monotone"
                  dataKey="speed"
                  stroke="#22c55e"
                  strokeWidth={2}
                  fill="url(#gSpeed)"
                  dot={false}
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  )
}
