export type VisionBox = [number, number, number, number]

export interface VisionDetection {
  track_id: number
  class: string
  confidence: number
  box: VisionBox
}

export interface VisionLead {
  track_id: number
  class: string
  box: VisionBox
  distance_m: number
}

export interface VisionFrame {
  t: number
  detections: VisionDetection[]
  speed_kmh: number
  // Absent des caches écrits avant l'ajout du contrôle : validité inconnue.
  speed_valid?: boolean
  lead: VisionLead | null
  lead_distance_m: number | null
  relative_speed_mps: number
  ttc_s: number | null
  risk: number
  fcw: boolean
  aeb: boolean
}

export interface VisionTimeline {
  video: {
    filename: string
    url: string
    width: number
    height: number
    duration_s: number
    source_fps: number
    analysis_fps: number
  }
  model: string
  frames: VisionFrame[]
  summary: {
    frames: number
    detections: number
    max_speed_kmh: number
    min_lead_distance_m: number | null
    aeb_frames: number
    duration_s: number
  }
  // mtime du cache qui a produit cette timeline (détection de réanalyse).
  cache_mtime?: number | null
}

// Étapes d'une analyse en cours ; un échec est signalé par `error`.
export type VisionAnalysisStage = 'model' | 'detect' | 'speed' | 'write'

export interface VisionAnalysisProgress {
  progress: number
  stage?: VisionAnalysisStage
  error?: string
}

export interface VisionCacheState {
  mtime: number | null
  // Présent uniquement pendant une analyse CLI sur la source active, ou
  // pendant quelques minutes après son échec.
  analysis?: VisionAnalysisProgress
}

export type VisionAnalysisStatus =
  | 'ready'
  | 'error'
  | 'unavailable'
  // Le serveur n'analyse plus : le cache doit être produit par la CLI.
  | 'analysis_required'

export interface VisionSourceUnavailable {
  filename: string
}

// Pourquoi le serveur réclame une analyse : cache absent, ou présent mais
// inutilisable (ancien format, vidéo remplacée, réglages changés…).
export type VisionAnalysisReason =
  | 'missing'
  | 'outdated'
  | 'video_changed'
  | 'source_changed'
  | 'config_changed'
  | 'invalid'
  | 'unreadable'

export interface VisionStatus {
  status: VisionAnalysisStatus
  reason?: VisionAnalysisReason | null
  error: string | null
  source_unavailable?: VisionSourceUnavailable | null
  filename?: string | null
  command?: string | null
}

export interface VisionConfig {
  video: { filename: string } | null
  videos: { filename: string }[]
  model: { ready: boolean }
  source_unavailable?: VisionSourceUnavailable | null
}

export interface VisionSyncResult {
  vision_mode: boolean
  applied_t: number
  speed_kmh: number
  // Vitesse réellement appliquée au VCU : maintenue si l'image ne mesurait pas.
  speed_valid?: boolean
  speed_held?: boolean
  lead_distance_m: number | null
  risk: number
  fcw: boolean
  aeb: boolean
}
