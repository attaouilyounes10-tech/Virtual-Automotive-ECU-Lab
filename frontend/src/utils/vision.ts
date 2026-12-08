import type { VisionFrame } from '../types/vision'

/**
 * Trame la plus proche du temps de lecture, avec recherche binaire.
 *
 * Même règle que le backend (`_nearest_frame`) : en cas d'égalité, la trame
 * antérieure est retenue. La timeline est triée par `t`.
 */
export function nearestFrame<T extends { t: number }>(
  frames: readonly T[],
  target: number,
): T | null {
  if (frames.length === 0) return null

  let low = 0
  let high = frames.length - 1
  while (low < high) {
    const mid = (low + high) >> 1
    if (frames[mid].t < target) low = mid + 1
    else high = mid
  }

  const after = frames[low]
  if (low === 0) return after
  const before = frames[low - 1]
  const afterDelta = Math.abs(after.t - target)
  const beforeDelta = Math.abs(target - before.t)
  return afterDelta < beforeDelta ? after : before
}

export interface RiskEpisode {
  t_start: number
  t_end: number
  peak_risk: number
  first_aeb_t: number | null
  min_distance_m: number | null
}

// Deux alertes séparées de moins de 1,5 s (9 trames à 6 fps) appartiennent au
// même événement : le risque retombe parfois d'un niveau pendant un freinage.
export const EPISODE_GAP_S = 1.5
// Un seul passage au-dessus du seuil est une détection instable, pas un
// événement : il faut au moins deux trames actives.
const MIN_ACTIVE_FRAMES = 2
// Le saut démarre un peu avant le freinage pour laisser voir l'approche.
const SEEK_LEAD_S = 2

/** Épisodes de risque (≥ 2) d'une timeline, fusionnés sur 1,5 s d'écart. */
export function riskEpisodes(frames: readonly VisionFrame[]): RiskEpisode[] {
  const episodes: RiskEpisode[] = []
  let active: VisionFrame[] = []

  const flush = () => {
    if (active.length < MIN_ACTIVE_FRAMES) {
      active = []
      return
    }
    const first_aeb = active.find((frame) => frame.aeb)
    let minDistance: number | null = null
    for (const frame of active) {
      if (
        frame.lead_distance_m !== null &&
        (minDistance === null || frame.lead_distance_m < minDistance)
      ) {
        minDistance = frame.lead_distance_m
      }
    }
    episodes.push({
      t_start: active[0].t,
      t_end: active[active.length - 1].t,
      peak_risk: Math.max(...active.map((frame) => frame.risk)),
      first_aeb_t: first_aeb ? first_aeb.t : null,
      min_distance_m: minDistance,
    })
    active = []
  }

  for (const frame of frames) {
    if (frame.risk < 2) continue
    const previous = active[active.length - 1]
    if (previous && frame.t - previous.t > EPISODE_GAP_S) flush()
    active.push(frame)
  }
  flush()
  return episodes
}

/** Instant où démarrer la lecture : juste avant le premier AEB de l'épisode. */
export function episodeSeekTime(
  episode: RiskEpisode,
  leadSeconds = SEEK_LEAD_S,
): number {
  const anchor = episode.first_aeb_t ?? episode.t_start
  return Math.max(0, Math.round((anchor - leadSeconds) * 1000) / 1000)
}
