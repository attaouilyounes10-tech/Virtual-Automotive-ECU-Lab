import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Car, Gauge, Loader2, Play, Ruler, Timer, Upload, Video } from 'lucide-react'
import { mediaService } from '../../services/mediaService'
import { visionService } from '../../services/visionService'
import { useVideoSource } from '../../contexts/VideoSourceContext'
import { detectionColor } from '../../utils/risk'
import { episodeSeekTime, nearestFrame, riskEpisodes } from '../../utils/vision'
import type { RiskEpisode } from '../../utils/vision'
import type {
  VisionAnalysisProgress,
  VisionAnalysisReason,
  VisionAnalysisStage,
  VisionConfig,
  VisionFrame,
  VisionStatus,
  VisionTimeline,
} from '../../types/vision'

// Pourquoi le panneau réclame une analyse : absence de cache ou cache présent
// mais inutilisable (ancien format, vidéo remplacée, réglages changés…).
const ANALYSIS_REASONS: Record<VisionAnalysisReason, string> = {
  missing: 'Aucune analyse en cache pour cette vidéo.',
  outdated:
    "Le cache de cette vidéo a été écrit par un ancien format d'analyse : il ne permet plus de vérifier qu'il décrit bien le fichier.",
  video_changed:
    'La vidéo a changé depuis son analyse (taille ou date de modification) : le cache décrit d’autres images.',
  source_changed: 'Le cache présent décrit une autre vidéo.',
  config_changed:
    'Les réglages de perception ont changé depuis la dernière analyse : le cache ne correspond plus au modèle actuel.',
  invalid: 'Le cache de cette vidéo est incohérent (trames illisibles ou non triées).',
  unreadable: 'Le cache de cette vidéo est illisible (fichier tronqué ou JSON invalide).',
}

// Étape en cours de l'analyse hors serveur, telle que la CLI la publie.
const ANALYSIS_STAGE_LABELS: Record<VisionAnalysisStage, string> = {
  model: 'Préparation du modèle',
  detect: 'Détection des véhicules',
  speed: 'Estimation de la vitesse',
  write: 'Écriture du cache',
}

const RISK_LEVELS = [
  {
    label: 'Aucun',
    color: 'text-emerald-400',
    bg: 'bg-emerald-500/10 border-emerald-500/25',
  },
  {
    label: 'Faible',
    color: 'text-yellow-400',
    bg: 'bg-yellow-500/10 border-yellow-500/25',
  },
  {
    label: 'Modéré',
    color: 'text-orange-400',
    bg: 'bg-orange-500/10 border-orange-500/25',
  },
  {
    label: 'Élevé',
    color: 'text-red-400',
    bg: 'bg-red-500/10 border-red-500/30',
  },
]

function formatValue(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined ? '—' : value.toFixed(digits)
}

function formatSeconds(value: number): string {
  return `${value.toFixed(1).replace('.', ',')} s`
}

// Rend la main à la physique : le backend cesse d'appliquer la dernière image.
function releaseVisionMode() {
  visionService.setMode(false).catch(() => undefined)
}

function Metric({
  icon: Icon,
  label,
  value,
  unit,
}: {
  icon: React.ElementType
  label: string
  value: string
  unit: string
}) {
  return (
    <div className="bg-gray-950/60 border border-gray-800 rounded-xl p-3">
      <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-gray-500">
        <Icon className="h-3 w-3" aria-hidden="true" />
        {label}
      </div>
      <p className="mt-1 text-xl font-bold text-white leading-none">
        {value} <span className="text-[11px] font-normal text-gray-500">{unit}</span>
      </p>
    </div>
  )
}

function Chip({ active, label }: { active: boolean; label: string }) {
  return (
    <span
      className={`inline-flex items-center justify-center gap-1.5 rounded-lg border px-2 py-1.5 text-[11px] font-medium ${
        active
          ? 'bg-red-500/20 border-red-500/40 text-red-300'
          : 'bg-gray-800/60 border-gray-700 text-gray-500'
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${active ? 'bg-red-400 animate-pulse' : 'bg-gray-600'}`} />
      {label} {active ? 'actif' : 'inactif'}
    </span>
  )
}

function SourceBar({
  config,
  uploading,
  onSelect,
  onUpload,
}: {
  config: VisionConfig | null
  uploading: boolean
  onSelect: (filename: string) => void
  onUpload: (file: File) => void
}) {
  const modelLabel = config?.model.ready
    ? 'Modèle prêt'
    : 'Modèle : téléchargement auto'

  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
      <span className="text-gray-500">Source</span>
      <select
        value={config?.video?.filename ?? ''}
        onChange={(event) => onSelect(event.target.value)}
        disabled={uploading || !config || config.videos.length === 0}
        className="bg-gray-950 border border-gray-700 rounded-lg px-2 py-1.5 text-xs text-gray-200 disabled:opacity-50"
        aria-label="Vidéo source"
      >
        {!config?.video && <option value="">Aucune vidéo</option>}
        {config?.videos.map((video) => (
          <option key={video.filename} value={video.filename}>
            {video.filename}
          </option>
        ))}
      </select>
      <label
        className={`inline-flex items-center gap-1.5 rounded-lg border border-gray-700 bg-gray-950 px-2 py-1.5 text-xs text-gray-300 ${
          uploading ? 'opacity-60' : 'cursor-pointer hover:border-primary/60 hover:text-white'
        }`}
      >
        {uploading ? (
          <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
        ) : (
          <Upload className="h-3 w-3" aria-hidden="true" />
        )}
        {uploading ? 'Import…' : 'Importer'}
        <input
          type="file"
          className="hidden"
          accept="video/mp4,video/quicktime,video/x-msvideo,video/x-matroska,video/webm"
          disabled={uploading}
          onChange={(event) => {
            const file = event.target.files?.[0]
            event.target.value = ''
            if (file) onUpload(file)
          }}
        />
      </label>
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-1 text-[10px] uppercase tracking-wider ${
          config?.model.ready
            ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
            : 'border-cyan-500/30 bg-cyan-500/10 text-cyan-300'
        }`}
      >
        {modelLabel}
      </span>
    </div>
  )
}

export default function DashcamPanel() {
  const [timeline, setTimeline] = useState<VisionTimeline | null>(null)
  const [status, setStatus] = useState<VisionStatus | null>(null)
  const [frame, setFrame] = useState<VisionFrame | null>(null)
  // Vitesse réellement appliquée au VCU par `/vision/sync`, rangée avec la
  // timeline qui l'a produite : changer de source ou recharger l'analyse
  // invalide la valeur sans avoir à la remettre à zéro partout.
  const [appliedSpeed, setAppliedSpeed] = useState<{
    speed_kmh: number
    speed_held: boolean
    timeline: VisionTimeline
  } | null>(null)
  const [config, setConfig] = useState<VisionConfig | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [analysis, setAnalysis] = useState<VisionAnalysisProgress | null>(null)
  const [sourceUnavailable, setSourceUnavailable] = useState<{ filename: string } | null>(null)
  const [uploading, setUploading] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [autoplayBlocked, setAutoplayBlocked] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const videoRef = useRef<HTMLVideoElement>(null)
  const lastSync = useRef(-1)
  const retriedVideoError = useRef(false)
  const { setHasVideo, setPlaying: setVideoPlaying, videoVersion } = useVideoSource()
  const lastVideoVersion = useRef(videoVersion)

  const refreshConfig = useCallback(async () => {
    try {
      const response = await visionService.getConfig()
      setConfig(response.data)
      setSourceUnavailable(response.data.source_unavailable ?? null)
      setHasVideo(Boolean(response.data.video))
    } catch {
      setConfig(null)
    }
  }, [setHasVideo])

  useEffect(() => {
    void refreshConfig()
  }, [refreshConfig])

  // Un import effectué hors du panneau (bandeau global) doit relancer la
  // vérification : sinon un panneau en état « source indisponible » resterait
  // figé alors que le backend vient d'adopter la nouvelle vidéo.
  useEffect(() => {
    if (lastVideoVersion.current === videoVersion) return
    lastVideoVersion.current = videoVersion
    setLoadError(null)
    setSourceUnavailable(null)
    setTimeline(null)
    setFrame(null)
    setPlaying(false)
    setAutoplayBlocked(false)
    setStatus(null)
    lastSync.current = -1
    setRefreshKey((value) => value + 1)
    void refreshConfig()
  }, [videoVersion, refreshConfig])

  // Mode auto : c'est la lecture de la vidéo qui pilote le VCU et l'ADAS, donc
  // la fermeture du panneau relâche le mode et arrête l'état « en lecture ».
  useEffect(() => {
    return () => {
      releaseVisionMode()
      setVideoPlaying(false)
    }
  }, [setVideoPlaying])

  // Publie l'état de lecture pour les autres pages (Diagnostics).
  useEffect(() => {
    setVideoPlaying(playing)
  }, [playing, setVideoPlaying])

  useEffect(() => {
    let cancelled = false
    let timer: number | undefined
    // mtime du cache qui a produit la timeline affichée : une valeur
    // différente signifie que la CLI l'a réécrit pendant la lecture.
    let shownMtime: number | null = null
    // mtime vu à l'entrée en `analysis_required` : un cache périmé existe
    // déjà, il ne faut donc recharger que lorsque la CLI en écrit un autre.
    let waitingMtime: number | null | undefined

    async function watch() {
      if (cancelled) return
      try {
        const { data } = await visionService.getCacheState()
        if (cancelled) return
        if (data.mtime !== shownMtime) {
          // Réanalyse hors serveur : la timeline affichée est périmée.
          void poll()
          return
        }
        timer = window.setTimeout(watch, 5000)
      } catch {
        if (!cancelled) timer = window.setTimeout(watch, 8000)
      }
    }

    // Sans analyse utilisable, la commande CLI est affichée pendant des
    // minutes : on sonde sa progression et on recharge dès qu'un cache neuf
    // apparaît, plutôt que d'attendre la timeline suivante.
    async function probeAnalysis() {
      if (cancelled) return
      try {
        const { data } = await visionService.getCacheState()
        if (cancelled) return
        setAnalysis(data.analysis ?? null)
        if (waitingMtime === undefined) {
          waitingMtime = data.mtime
        } else if (data.mtime !== waitingMtime) {
          waitingMtime = undefined
          await poll()
          return
        }
      } catch {
        // Sonde injoignable : on réessaiera, la commande reste affichée.
      }
      if (!cancelled) timer = window.setTimeout(probeAnalysis, 2000)
    }

    async function poll() {
      try {
        const response = await visionService.getTimeline()
        if (cancelled) return
        const data = response.data
        const pending = data as VisionStatus
        if (pending.status === 'unavailable') {
          // La source a été supprimée : inutile de réessayer, l'utilisateur
          // doit sélectionner ou importer une autre vidéo.
          setSourceUnavailable(pending.source_unavailable ?? null)
          setStatus(null)
          setTimeline(null)
          setFrame(null)
          setPlaying(false)
          setLoadError(null)
          setAnalysis(null)
          return
        }
        if (pending.status === 'analysis_required') {
          // Le serveur n'analyse plus lui-même : la commande CLI est affichée
          // et le panneau recharge dès que le cache existe. La timeline
          // précédente doit disparaître, sinon elle reste affichée alors que
          // le cache qui l'a produite n'existe plus.
          setStatus(pending)
          setTimeline(null)
          setFrame(null)
          setPlaying(false)
          shownMtime = null
          waitingMtime = undefined
          timer = window.setTimeout(probeAnalysis, 2000)
          return
        }
        if (!('frames' in data)) {
          setStatus(pending)
          timer = window.setTimeout(poll, 1500)
          return
        }
        const next = data as VisionTimeline
        setTimeline(next)
        shownMtime = next.cache_mtime ?? null
        setStatus({ status: 'ready', error: null })
        setAnalysis(null)
        setLoadError(null)
        retriedVideoError.current = false
        void refreshConfig()
        timer = window.setTimeout(watch, 5000)
      } catch {
        if (cancelled) return
        setLoadError("Impossible de charger l'analyse vision.")
        timer = window.setTimeout(poll, 3000)
      }
    }

    void poll()
    return () => {
      cancelled = true
      if (timer) window.clearTimeout(timer)
    }
  }, [refreshKey, refreshConfig])

  const syncFrame = useCallback(() => {
    const video = videoRef.current
    if (!video || !timeline) return
    // Même règle que le backend : la trame appliquée au VCU/ADAS est la plus
    // proche du temps de lecture, pas nécessairement la précédente.
    const next = nearestFrame(timeline.frames, video.currentTime)
    if (!next) return
    setFrame((previous) => (previous && previous.t === next.t ? previous : next))
  }, [timeline])

  // Envoie le temps de lecture au backend : c'est lui qui applique les
  // métriques au VCU/ADAS, le client ne fournit aucune valeur.
  const syncBackend = useCallback(
    (force = false) => {
      const video = videoRef.current
      if (!video || !timeline) return
      const current = video.currentTime
      if (!force && Math.abs(current - lastSync.current) < 0.12) return
      lastSync.current = current
      visionService
        .sync(current)
        .then(({ data }) => {
          if (typeof data?.speed_kmh !== 'number') return
          setAppliedSpeed({
            speed_kmh: data.speed_kmh,
            speed_held: data.speed_held === true,
            timeline,
          })
        })
        .catch(() => undefined)
    },
    [timeline],
  )

  // Index des épisodes de risque, calculé depuis la timeline déjà chargée :
  // aucun cache à régénérer, et il suit une réanalyse à chaud.
  const episodes = useMemo(
    () => (timeline ? riskEpisodes(timeline.frames) : []),
    [timeline],
  )

  // Saut direct au freinage, un peu avant le premier AEB de l'épisode.
  const jumpToEpisode = useCallback(
    (episode: RiskEpisode) => {
      const video = videoRef.current
      if (!video) return
      video.currentTime = episodeSeekTime(episode)
      lastSync.current = -1
      syncBackend(true)
    },
    [syncBackend],
  )

  useEffect(() => {
    if (!timeline) return
    // Affiche immédiatement la première image, même si rAF est throttlé.
    setFrame(timeline.frames[0] ?? null)
    let raf = 0
    const loop = () => {
      syncFrame()
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [timeline, syncFrame])

  // Lance la lecture. Si le navigateur refuse l'autoplay, ou si la lecture est
  // acceptée mais ne progresse pas dans la seconde, l'overlay propose de
  // démarrer le mode auto d'un geste (un play() accepté puis stoppé ne doit
  // pas laisser la vidéo figée sans recours).
  const startPlayback = useCallback(() => {
    const video = videoRef.current
    if (!video) return
    const startT = video.currentTime
    let progressed = false
    const markProgressed = () => {
      progressed = true
    }
    const onPlaying = () => markProgressed()
    const onTimeUpdate = () => {
      if (video.currentTime > startT + 0.05) markProgressed()
    }
    let timer = 0
    const onPause = () => {
      window.clearTimeout(timer)
      video.removeEventListener('timeupdate', onTimeUpdate)
      if (!progressed) setAutoplayBlocked(true)
    }
    video.addEventListener('playing', onPlaying, { once: true })
    video.addEventListener('timeupdate', onTimeUpdate)
    video.addEventListener('pause', onPause, { once: true })
    timer = window.setTimeout(() => {
      video.removeEventListener('timeupdate', onTimeUpdate)
      if (!progressed) setAutoplayBlocked(true)
    }, 1000)
    void video.play().catch(() => {
      window.clearTimeout(timer)
      video.removeEventListener('playing', onPlaying)
      video.removeEventListener('timeupdate', onTimeUpdate)
      video.removeEventListener('pause', onPause)
      setAutoplayBlocked(true)
    })
  }, [])

  const changeSource = useCallback(async (filename: string) => {
    if (!filename) return
    setLoadError(null)
    setSourceUnavailable(null)
    retriedVideoError.current = false
    setTimeline(null)
    setFrame(null)
    setPlaying(false)
    setAutoplayBlocked(false)
    lastSync.current = -1
    // Pendant la nouvelle analyse, la physique reprend la main plutôt que de
    // rejouer en boucle la dernière image de l'ancienne source.
    releaseVisionMode()
    setStatus(null)
    try {
      const response = await visionService.setSource(filename)
      setConfig(response.data)
      setSourceUnavailable(response.data.source_unavailable ?? null)
      setRefreshKey((value) => value + 1)
    } catch {
      setLoadError('Impossible de sélectionner cette vidéo.')
      setStatus({ status: 'error', error: null })
      void refreshConfig()
    }
  }, [refreshConfig])

  const uploadFile = useCallback(
    async (file: File) => {
      setUploading(true)
      setLoadError(null)
      try {
        const response = await mediaService.uploadVideo(file)
        await changeSource(response.data.filename)
      } catch {
        setLoadError("Échec de l'import de la vidéo.")
      } finally {
        setUploading(false)
      }
    },
    [changeSource],
  )

  // Filet de sécurité : une vidéo supprimée après le chargement de la timeline
  // fait échouer le lecteur. On relance une vérification, une seule fois, pour
  // laisser le backend répondre « source indisponible » sans boucle.
  const handleVideoError = useCallback(() => {
    setPlaying(false)
    releaseVisionMode()
    if (retriedVideoError.current) {
      setLoadError('Impossible de lire la vidéo source. Vérifiez le fichier dans media/.')
      return
    }
    retriedVideoError.current = true
    setTimeline(null)
    setFrame(null)
    setStatus(null)
    setRefreshKey((value) => value + 1)
  }, [])

  const sourceBar = (
    <SourceBar
      config={config}
      uploading={uploading}
      onSelect={changeSource}
      onUpload={uploadFile}
    />
  )

  if (!timeline) {
    const failed = status?.status === 'error' || loadError
    const analysisRequired = status?.status === 'analysis_required'
    const empty = config !== null && !config.video && config.videos.length === 0
    return (
      <section className="bg-gray-900 border border-gray-800 rounded-2xl p-5 space-y-3">
        <div className="flex items-center gap-2">
          <Video className="h-4 w-4 text-primary" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-gray-200">
            Dashcam — perception temps réel
          </h2>
        </div>
        {sourceBar}
        {sourceUnavailable ? (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3"
          >
            <AlertTriangle
              className="mt-0.5 h-4 w-4 shrink-0 text-amber-400"
              aria-hidden="true"
            />
            <div className="space-y-1">
              <p className="text-sm font-semibold text-amber-300">
                Source vidéo indisponible
              </p>
              <p className="text-xs text-gray-400">
                « {sourceUnavailable.filename} » n'existe plus dans le dossier{' '}
                <code className="text-gray-300">media/</code>. Sélectionnez une autre
                vidéo ou importez une séquence dashcam.
              </p>
            </div>
          </div>
        ) : analysisRequired ? (
          <div className="space-y-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3">
            <p className="text-sm font-semibold text-amber-300">
              Analyse vidéo requise
            </p>
            <p className="text-xs text-gray-400">
              {ANALYSIS_REASONS[status?.reason ?? 'missing']} Le serveur ne lance
              plus YOLO : exécutez cette commande dans un terminal, le panneau se
              rechargera ensuite automatiquement.
            </p>
            {analysis?.error ? (
              <div
                role="alert"
                className="space-y-1 rounded-lg border border-red-500/30 bg-red-500/10 p-2"
              >
                <p className="text-xs font-semibold text-red-300">
                  L'analyse a échoué
                </p>
                <p className="break-words text-xs text-red-200/90">{analysis.error}</p>
                <p className="text-[11px] text-gray-400">
                  Corrigez la cause puis relancez la commande ci-dessous.
                </p>
              </div>
            ) : analysis ? (
              <div className="space-y-1">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="text-gray-300">
                    Analyse en cours… {Math.round(analysis.progress * 100)} %
                  </span>
                  <span className="text-gray-500">
                    {ANALYSIS_STAGE_LABELS[analysis.stage ?? 'model']}
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-gray-800">
                  <div
                    className="h-full bg-gradient-to-r from-primary to-cyan-400 transition-all"
                    style={{ width: `${Math.round(analysis.progress * 100)}%` }}
                  />
                </div>
              </div>
            ) : null}
            <code className="block break-all rounded-lg border border-gray-800 bg-gray-950 p-2 text-xs text-cyan-300">
              {status?.command ?? 'python -m backend.app.vision.cli <vidéo>'}
            </code>
            {status?.error ? (
              <p className="text-xs text-red-400">{status.error}</p>
            ) : null}
          </div>
        ) : failed ? (
          <p className="text-sm text-red-400">
            {loadError ?? status?.error ?? 'Analyse vidéo indisponible.'}
          </p>
        ) : empty ? (
          <p className="text-sm text-gray-400">
            Aucune vidéo chargée, importez une séquence dashcam.
          </p>
        ) : (
          <p className="text-sm text-gray-400">Chargement de l'analyse vidéo…</p>
        )}
      </section>
    )
  }

  const lead = frame?.lead ?? null
  const risk = RISK_LEVELS[frame?.risk ?? 0] ?? RISK_LEVELS[0]
  // Le VCU suit la vitesse appliquée, pas celle de la trame : on affiche la
  // même valeur que lui, avec la mention « maintenue » quand elle vient d'une
  // mesure antérieure.
  const applied = appliedSpeed?.timeline === timeline ? appliedSpeed : null
  const shownSpeed = applied?.speed_kmh ?? frame?.speed_kmh
  const speedHeld = applied?.speed_held === true
  const detectionCount = frame?.detections.length ?? 0
  // Seuls les freinages méritent un saut ; les alertes sans AEB sont comptées.
  const brakingEpisodes = episodes.filter(
    (episode) => episode.first_aeb_t !== null,
  )
  const alertCount = episodes.length - brakingEpisodes.length

  return (
    <section className="bg-gray-900 border border-gray-800 rounded-2xl p-4 md:p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Video className="h-4 w-4 text-primary" aria-hidden="true" />
          <h2 className="text-sm font-semibold text-gray-200">
            Dashcam — perception temps réel
          </h2>
          <span className="text-[10px] uppercase tracking-wider px-2 py-0.5 rounded-full bg-primary/15 text-primary border border-primary/30">
            YOLOv8n + tracking
          </span>
          <span
            className={`text-[10px] uppercase tracking-wider px-2 py-0.5 rounded-full border ${
              playing
                ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                : 'bg-gray-800/60 text-gray-400 border-gray-700'
            }`}
          >
            {playing ? 'Mode auto actif' : 'Mode auto en pause'}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
          <span>{timeline.frames.length} images analysées</span>
          <span>{timeline.video.duration_s.toFixed(1)} s</span>
          <span className="inline-flex items-center gap-1.5">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                detectionCount > 0 ? 'bg-emerald-400' : 'bg-gray-500'
              }`}
            />
            {detectionCount} véhicule{detectionCount > 1 ? 's' : ''} détecté
            {detectionCount > 1 ? 's' : ''}
          </span>
        </div>
      </div>

      {sourceBar}

      {loadError && (
        <p role="alert" className="text-xs text-red-400">
          {loadError}
        </p>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <div className="xl:col-span-2 relative aspect-video bg-black rounded-xl overflow-hidden border border-gray-800">
          <video
            ref={videoRef}
            src={timeline.video.url}
            className="w-full h-full object-cover"
            controls
            muted
            loop
            playsInline
            preload="metadata"
            onTimeUpdate={() => syncBackend()}
            onLoadedMetadata={() => {
              syncBackend(true)
              startPlayback()
            }}
            onSeeked={() => syncBackend(true)}
            onPlay={() => {
              setPlaying(true)
              setAutoplayBlocked(false)
              syncBackend(true)
            }}
            onPause={() => setPlaying(false)}
            onError={handleVideoError}
          />

          {autoplayBlocked && (
            <button
              type="button"
              onClick={startPlayback}
              className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-black/60 text-white"
            >
              <span className="h-12 w-12 rounded-full bg-primary flex items-center justify-center shadow-lg shadow-primary/30">
                <Play className="h-6 w-6" aria-hidden="true" />
              </span>
              <span className="text-sm font-medium">Démarrer le mode auto</span>
            </button>
          )}

          {frame?.risk === 3 && (
            <div className="absolute top-3 left-1/2 -translate-x-1/2 z-20 pointer-events-none px-3 py-1.5 rounded-lg bg-red-600/90 text-white text-xs font-bold shadow-lg shadow-red-900/40">
              Véhicule proche
            </div>
          )}

          <svg
            viewBox={`0 0 ${timeline.video.width} ${timeline.video.height}`}
            className="absolute inset-0 h-full w-full pointer-events-none"
            aria-hidden="true"
          >
            {frame?.detections.map((detection) => {
              const isLead = lead?.track_id === detection.track_id
              const color = detectionColor(frame?.risk ?? 0, isLead)
              const [x1, y1, x2, y2] = detection.box
              const label = `${detection.class} #${detection.track_id}`
              const labelWidth = Math.max(96, label.length * 8.5)
              return (
                <g key={`${detection.track_id}-${x1}`}>
                  <rect
                    x={x1}
                    y={y1}
                    width={x2 - x1}
                    height={y2 - y1}
                    fill="none"
                    stroke={color}
                    strokeWidth={3}
                    rx={4}
                  />
                  <rect
                    x={x1}
                    y={Math.max(0, y1 - 24)}
                    width={labelWidth}
                    height={22}
                    fill="rgba(0,0,0,0.72)"
                    rx={3}
                  />
                  <text
                    x={x1 + 5}
                    y={Math.max(15, y1 - 8)}
                    fill={color}
                    fontSize={14}
                    fontFamily="monospace"
                  >
                    {label}
                  </text>
                </g>
              )
            })}
          </svg>

          <div className="absolute top-3 left-3 pointer-events-none">
            <div className="bg-black/65 backdrop-blur rounded-lg px-2.5 py-1.5 border border-white/10">
              <p className="text-[9px] uppercase tracking-wider text-gray-400">
                Vitesse appliquée
              </p>
              <p className="text-lg font-bold text-white leading-none">
                {formatValue(shownSpeed)}{' '}
                <span className="text-xs font-normal text-gray-400">km/h</span>
                {speedHeld && (
                  <span className="ml-1 text-[9px] font-semibold uppercase tracking-wider text-amber-300">
                    maintenue
                  </span>
                )}
              </p>
            </div>
          </div>

          <div className="absolute top-3 right-3 pointer-events-none">
            <div className="bg-black/65 backdrop-blur rounded-lg px-2.5 py-1.5 border border-white/10 text-right">
              <p className="text-[9px] uppercase tracking-wider text-gray-400">TTC</p>
              <p className="text-lg font-bold text-white leading-none">
                {formatValue(frame?.ttc_s, 2)}{' '}
                <span className="text-xs font-normal text-gray-400">s</span>
              </p>
            </div>
          </div>

          <div className="absolute bottom-14 left-3 pointer-events-none">
            <div className="bg-black/65 backdrop-blur rounded-lg px-2.5 py-1.5 border border-white/10">
              <p className="text-[9px] uppercase tracking-wider text-gray-400">
                Leader
              </p>
              <p className="text-sm font-bold text-white leading-none">
                {formatValue(lead?.distance_m)} m
              </p>
            </div>
          </div>

          <div className="absolute bottom-14 right-3 pointer-events-none">
            <div className="bg-black/65 backdrop-blur rounded-lg px-2.5 py-1.5 border border-white/10 text-right">
              <p className="text-[9px] uppercase tracking-wider text-gray-400">
                Véhicules
              </p>
              <p className="text-sm font-bold text-white leading-none">{detectionCount}</p>
            </div>
          </div>
        </div>

        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <Metric
              icon={Gauge}
              label={speedHeld ? 'Vitesse maintenue' : 'Vitesse'}
              value={formatValue(shownSpeed)}
              unit="km/h"
            />
            <Metric
              icon={Ruler}
              label="Distance leader"
              value={formatValue(lead?.distance_m)}
              unit="m"
            />
            <Metric
              icon={Timer}
              label="TTC"
              value={formatValue(frame?.ttc_s, 2)}
              unit="s"
            />
            <Metric
              icon={Car}
              label="Véhicules détectés"
              value={String(detectionCount)}
              unit=""
            />
          </div>

          {frame?.speed_valid === false && (
            <p className="flex items-start gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2 py-1.5 text-[11px] text-amber-300">
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" aria-hidden="true" />
              Vitesse estimée peu fiable : bandes de voie non mesurées à cet
              instant.
            </p>
          )}

          <div className={`rounded-xl border p-3 ${risk.bg}`}>
            <div className="flex items-center justify-between">
              <span className="text-[10px] text-gray-400 uppercase tracking-wider">
                Risque collision
              </span>
              <span className={`text-sm font-bold ${risk.color}`}>{risk.label}</span>
              {frame?.risk === 3 && (
                <span className="ml-2 text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-red-600/90 text-white">
                  Véhicule proche
                </span>
              )}
            </div>
            <div className="grid grid-cols-2 gap-2 mt-3">
              <Chip active={frame?.fcw ?? false} label="FCW" />
              <Chip active={frame?.aeb ?? false} label="AEB" />
            </div>
          </div>

          <p className="text-[11px] leading-relaxed text-gray-500">
            Vitesse estimée par la période des bandes de voie (13 m) ; distance et
            TTC par largeur de boîte et suivi du véhicule leader. Ce sont des
            estimations vision, pas une mesure GPS. En mode auto, la lecture
            pilote le VCU et l'ADAS ; une pause fige la dernière image appliquée.
          </p>
        </div>
      </div>

      {episodes.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[10px] uppercase tracking-wider text-gray-500">
            Événements
          </span>
          {brakingEpisodes.map((episode, index) => (
            <button
              key={`${episode.t_start}-${index}`}
              type="button"
              onClick={() => jumpToEpisode(episode)}
              className="rounded-lg border border-red-500/40 bg-red-500/15 px-2 py-1 text-[11px] font-medium text-red-300 hover:bg-red-500/25"
              title={`Freinage de ${formatSeconds(episode.t_start)} à ${formatSeconds(
                episode.t_end,
              )}`}
            >
              {formatSeconds(episode.t_start)} · freinage
            </button>
          ))}
          {alertCount > 0 && (
            <span
              className="rounded-lg border border-gray-700 bg-gray-800/40 px-2 py-1 text-[11px] text-gray-400"
              title="Alertes de collision sans freinage"
            >
              + {alertCount} alerte{alertCount > 1 ? 's' : ''}
            </span>
          )}
        </div>
      )}
    </section>
  )
}
