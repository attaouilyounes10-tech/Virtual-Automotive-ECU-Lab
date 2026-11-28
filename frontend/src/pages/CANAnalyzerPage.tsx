import { useEffect, useMemo, useState } from 'react'
import { apiService } from '../services/apiService'
import type { CANFrameResponse } from '../types/canFrame'
import type { DbcMessage } from '../types/dbc'
import { AlertCircle, RefreshCw } from 'lucide-react'

const ID_COLORS = [
  'text-yellow-400',
  'text-orange-400',
  'text-blue-400',
  'text-red-400',
  'text-purple-400',
  'text-emerald-400',
  'text-cyan-400',
  'text-pink-400',
]

function colorFor(frameId: number): string {
  return ID_COLORS[frameId % ID_COLORS.length]
}

function formatHex(data: string): string {
  return (data ?? '').match(/.{1,2}/g)?.join(' ') ?? data
}

function hexId(id: number): string {
  return `0x${id.toString(16).toUpperCase().padStart(3, '0')}`
}

interface CanDiagnostics {
  total_frames: number
  frames_last_second: number
  bus_load_percent: number
  subscriber_count: number
}

export default function CANAnalyzerPage() {
  const [frames, setFrames] = useState<CANFrameResponse[]>([])
  const [dbcMessages, setDbcMessages] = useState<DbcMessage[]>([])
  const [loading, setLoading] = useState(false)
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [filterId, setFilterId] = useState<number | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [diagnostics, setDiagnostics] = useState<CanDiagnostics | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [diagnosticsError, setDiagnosticsError] = useState<string | null>(null)
  const [dbcError, setDbcError] = useState<string | null>(null)
  const [totalFrames, setTotalFrames] = useState(0)

  const fetchFrames = async () => {
    try {
      setLoading(true)
      const res = await apiService.getCanFrames(300)
      const raw: CANFrameResponse[] = res.data.frames ?? []
      // tri : plus récentes d'abord
      setFrames([...raw].reverse())
      setTotalFrames(res.data.total ?? raw.length)
      setError(null)
      try {
        const dres = await apiService.getCanDiagnostics()
        setDiagnostics(dres.data as CanDiagnostics)
        setDiagnosticsError(null)
      } catch (e: unknown) {
        setDiagnosticsError(
          e instanceof Error ? e.message : 'Diagnostics CAN indisponibles'
        )
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Trames CAN indisponibles')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchFrames()
    apiService
      .getDbcMessages()
      .then((res) => {
        setDbcMessages(res.data.messages ?? [])
        setDbcError(null)
      })
      .catch((e: unknown) => {
        setDbcError(e instanceof Error ? e.message : 'DBC indisponible')
      })
  }, [])

  useEffect(() => {
    if (!autoRefresh) return
    const interval = window.setInterval(fetchFrames, 1500)
    return () => window.clearInterval(interval)
  }, [autoRefresh])

  // Définitions DBC indexées par identifiant de trame
  const dbcById = useMemo(() => {
    const map = new Map<number, DbcMessage>()
    for (const message of dbcMessages) map.set(message.frame_id, message)
    return map
  }, [dbcMessages])

  const filtered = filterId === null ? frames : frames.filter((f) => f.id === filterId)

  // Une carte par message du DBC (même sans trame reçue), complétée par les
  // identifiants observés qui ne seraient pas dans le DBC.
  const observedUnknown = useMemo(() => {
    const ids = new Set(frames.map((f) => f.id))
    return Array.from(ids).filter((id) => !dbcById.has(id)).sort((a, b) => a - b)
  }, [frames, dbcById])

  const selectedMessage = selectedId !== null ? dbcById.get(selectedId) ?? null : null

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap justify-between items-start gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Analyseur Bus CAN</h1>
          <p className="text-sm text-gray-400 mt-1">
            Trames en temps réel — noms et signaux issus du DBC ({dbcMessages.length} messages définis)
          </p>
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-gray-400 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="accent-violet-500"
            />
            Rafraîchissement auto
          </label>
          <button
            onClick={fetchFrames}
            disabled={loading}
            className="flex items-center gap-1.5 px-3 py-1.5 bg-gray-800 hover:bg-gray-700 border border-gray-700 text-white text-xs rounded-lg transition-colors disabled:opacity-50"
            aria-label="Rafraîchir les trames"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} aria-hidden="true" />
            Actualiser
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-2 px-4 py-3 bg-red-900/20 border border-red-800 rounded-lg text-sm text-red-300">
          <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0" aria-hidden="true" />
          <div>
            <p className="font-medium">Trames CAN indisponibles</p>
            <p className="text-xs text-red-400/80 mt-0.5">{error}</p>
          </div>
        </div>
      )}

      {dbcError && (
        <div className="flex items-start gap-2 px-4 py-3 bg-yellow-900/20 border border-yellow-800 rounded-lg text-sm text-yellow-300">
          <AlertCircle className="h-4 w-4 mt-0.5 flex-shrink-0" aria-hidden="true" />
          <div>
            <p className="font-medium">Définitions DBC indisponibles</p>
            <p className="text-xs text-yellow-400/80 mt-0.5">{dbcError}</p>
          </div>
        </div>
      )}

      {diagnosticsError && (
        <div className="flex items-center gap-2 px-4 py-2 bg-yellow-900/10 border border-yellow-900 rounded-lg text-xs text-yellow-300">
          <AlertCircle className="h-3.5 w-3.5 flex-shrink-0" aria-hidden="true" />
          Diagnostics CAN indisponibles : {diagnosticsError}
        </div>
      )}

      {diagnostics && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider">Trames totales</p>
            <p className="text-lg font-bold text-white tabular-nums">{diagnostics.total_frames}</p>
          </div>
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider">Trames / s</p>
            <p className="text-lg font-bold text-white tabular-nums">{diagnostics.frames_last_second}</p>
          </div>
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider">Charge bus</p>
            <p className="text-lg font-bold text-white tabular-nums">{diagnostics.bus_load_percent}%</p>
          </div>
          <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
            <p className="text-[10px] text-gray-500 uppercase tracking-wider">Abonnés</p>
            <p className="text-lg font-bold text-white tabular-nums">{diagnostics.subscriber_count}</p>
          </div>
        </div>
      )}

      {/* Stats row : une carte par message du DBC + identifiants inconnus */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        {dbcMessages.map((message) => {
          const count = frames.filter((f) => f.id === message.frame_id).length
          const active = filterId === message.frame_id
          return (
            <button
              key={message.frame_id}
              onClick={() => setFilterId(active ? null : message.frame_id)}
              className={`bg-gray-900 border rounded-lg p-3 text-left transition-colors hover:border-gray-600 ${
                active ? 'border-violet-600 bg-violet-900/20' : 'border-gray-800'
              }`}
              aria-pressed={active}
            >
              <p className={`text-xs font-mono font-bold ${colorFor(message.frame_id)}`}>
                {hexId(message.frame_id)}
              </p>
              <p className="text-xs text-gray-400 mt-0.5 truncate" title={message.name}>
                {message.name}
              </p>
              <p className="text-lg font-bold text-white mt-1 tabular-nums">{count}</p>
            </button>
          )
        })}
        {observedUnknown.map((id) => (
          <button
            key={`unknown-${id}`}
            onClick={() => setFilterId(filterId === id ? null : id)}
            className="bg-gray-900 border border-gray-800 rounded-lg p-3 text-left"
            aria-pressed={filterId === id}
          >
            <p className="text-xs font-mono font-bold text-gray-400">{hexId(id)}</p>
            <p className="text-xs text-gray-500 mt-0.5">hors DBC</p>
            <p className="text-lg font-bold text-white mt-1 tabular-nums">
              {frames.filter((f) => f.id === id).length}
            </p>
          </button>
        ))}
      </div>

      {/* Filtre actif */}
      {filterId !== null && (
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-400">Filtre actif :</span>
          <span className="px-2 py-0.5 bg-violet-900/30 border border-violet-700 rounded text-xs font-mono text-violet-300">
            {hexId(filterId)} {dbcById.get(filterId)?.name ?? ''}
          </span>
          <button
            onClick={() => setFilterId(null)}
            className="text-xs text-gray-500 hover:text-white transition-colors"
          >
            Effacer
          </button>
        </div>
      )}

      {/* Table */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl overflow-hidden">
        <div className="overflow-x-auto max-h-[500px] overflow-y-auto">
          <table className="w-full text-left text-sm border-collapse">
            <thead className="bg-gray-800/80 text-gray-400 text-xs uppercase tracking-wider sticky top-0 z-10">
              <tr>
                <th className="px-4 py-3 font-medium">ID</th>
                <th className="px-4 py-3 font-medium">Message</th>
                <th className="px-4 py-3 font-medium">Émetteur</th>
                <th className="px-4 py-3 font-medium text-center">DLC</th>
                <th className="px-4 py-3 font-medium">Données (hex)</th>
                <th className="px-4 py-3 font-medium">Horodatage</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/50">
              {filtered.map((frame, i) => {
                const meta = dbcById.get(frame.id)
                const selected = selectedId === frame.id
                return (
                  <tr
                    key={`${frame.id}-${frame.timestamp}-${i}`}
                    onClick={() => setSelectedId(selected ? null : frame.id)}
                    className={`cursor-pointer transition-colors ${selected ? 'bg-violet-900/20' : 'hover:bg-gray-800/40'}`}
                  >
                    <td className="px-4 py-2 font-mono font-bold text-white">{hexId(frame.id)}</td>
                    <td className={`px-4 py-2 font-medium ${meta ? colorFor(frame.id) : 'text-gray-500'}`}>
                      {meta?.name ?? 'hors DBC'}
                    </td>
                    <td className="px-4 py-2 text-gray-400 text-xs">{meta?.sender ?? '—'}</td>
                    <td className="px-4 py-2 text-center text-gray-300">{frame.dlc}</td>
                    <td className="px-4 py-2 font-mono text-green-400 text-xs tracking-wider">
                      {formatHex(frame.data)}
                    </td>
                    <td className="px-4 py-2 text-gray-500 text-xs tabular-nums">
                      {frame.timestamp != null
                        ? new Date(frame.timestamp * 1000).toLocaleTimeString('fr-FR', {
                            hour: '2-digit',
                            minute: '2-digit',
                            second: '2-digit',
                          })
                        : '—'}
                    </td>
                  </tr>
                )
              })}
              {filtered.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-gray-500">
                    {loading
                      ? 'Chargement…'
                      : error
                        ? 'Trames CAN indisponibles — vérifiez la connexion au backend.'
                        : 'Aucune trame reçue, importez une séquence dashcam pour alimenter le bus CAN'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="px-4 py-2 border-t border-gray-800 flex justify-between items-center text-xs text-gray-500">
          <span>
            {filtered.length} trame{filtered.length > 1 ? 's' : ''} affichée{filtered.length > 1 ? 's' : ''}
          </span>
          <span>Historique : {totalFrames} / 1000 trames</span>
        </div>
      </div>

      {/* Définition DBC du message sélectionné */}
      <div className="bg-gray-900 border border-gray-800 rounded-xl p-5">
        <h2 className="text-sm font-semibold text-gray-300 mb-3">
          {selectedMessage
            ? `Signaux DBC — ${selectedMessage.name} (${hexId(selectedMessage.frame_id)})`
            : 'Signaux DBC — cliquez sur une trame ou un message'}
        </h2>
        {selectedMessage ? (
          <>
            <p className="text-xs text-gray-500 mb-3">
              Émetteur : {selectedMessage.sender || '—'} · DLC : {selectedMessage.dlc}
              {selectedMessage.cycle_time ? ` · cycle : ${selectedMessage.cycle_time} ms` : ''}
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="text-gray-400 uppercase tracking-wider">
                  <tr>
                    <th className="px-3 py-2 font-medium">Signal</th>
                    <th className="px-3 py-2 font-medium text-center">Bit</th>
                    <th className="px-3 py-2 font-medium text-center">Long.</th>
                    <th className="px-3 py-2 font-medium text-center">Échelle</th>
                    <th className="px-3 py-2 font-medium text-center">Offset</th>
                    <th className="px-3 py-2 font-medium">Plage</th>
                    <th className="px-3 py-2 font-medium">Unité</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-800/50">
                  {selectedMessage.signals.map((signal) => (
                    <tr key={signal.name}>
                      <td className="px-3 py-1.5 font-mono text-gray-200">{signal.name}</td>
                      <td className="px-3 py-1.5 text-center text-gray-400">{signal.start_bit}</td>
                      <td className="px-3 py-1.5 text-center text-gray-400">{signal.length}</td>
                      <td className="px-3 py-1.5 text-center text-gray-400">{signal.scale}</td>
                      <td className="px-3 py-1.5 text-center text-gray-400">{signal.offset}</td>
                      <td className="px-3 py-1.5 text-gray-400 tabular-nums">
                        {signal.min ?? '—'} … {signal.max ?? '—'}
                      </td>
                      <td className="px-3 py-1.5 text-gray-400">{signal.unit || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {(() => {
              const latest = frames.find((f) => f.id === selectedId)
              const decoded = latest?.decoded
              if (!decoded || Object.keys(decoded).length === 0) return null
              return (
                <div className="mt-4">
                  <p className="text-xs text-gray-400 mb-2 font-semibold uppercase tracking-wider">
                    Dernières valeurs décodées (trame la plus récente)
                  </p>
                  <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-2">
                    {Object.entries(decoded).map(([k, v]) => (
                      <div
                        key={k}
                        className="bg-gray-800/60 border border-gray-700 rounded-lg px-3 py-2"
                      >
                        <p className="text-[10px] text-gray-500 truncate" title={k}>{k}</p>
                        <p className="text-sm font-mono text-green-400 tabular-nums">
                          {typeof v === 'number' ? (Number.isInteger(v) ? v : v.toFixed(2)) : String(v)}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )
            })()}
          </>
        ) : (
          <p className="text-xs text-gray-500">
            Les noms, émetteurs et signaux affichés proviennent de /api/ecus/can/messages (DBC vael_can).
          </p>
        )}
      </div>
    </div>
  )
}
