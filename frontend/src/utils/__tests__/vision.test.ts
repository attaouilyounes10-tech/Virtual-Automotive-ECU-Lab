import { describe, expect, it } from 'vitest'
import type { VisionFrame } from '../../types/vision'
import { episodeSeekTime, nearestFrame, riskEpisodes } from '../vision'

describe('nearestFrame', () => {
  const frames = [{ t: 0 }, { t: 1 }, { t: 2 }]

  it('retourne la trame la plus proche', () => {
    expect(nearestFrame(frames, 0)).toBe(frames[0])
    expect(nearestFrame(frames, 1.4)).toBe(frames[1])
    expect(nearestFrame(frames, 1.6)).toBe(frames[2])
    expect(nearestFrame(frames, 99)).toBe(frames[2])
  })

  it('privilégie la trame antérieure en cas d’égalité', () => {
    expect(nearestFrame(frames, 1.5)).toBe(frames[1])
  })

  it('retourne null sans trame', () => {
    expect(nearestFrame([], 1)).toBeNull()
  })
})

function frame(
  t: number,
  risk = 0,
  extra: Partial<VisionFrame> = {},
): VisionFrame {
  return {
    t,
    detections: [],
    speed_kmh: 90,
    lead: null,
    lead_distance_m: null,
    relative_speed_mps: 0,
    ttc_s: null,
    risk,
    fcw: risk >= 2,
    aeb: risk >= 3,
    ...extra,
  }
}

describe('riskEpisodes', () => {
  it('retourne aucun épisode sans trame à risque', () => {
    expect(riskEpisodes([frame(0), frame(0.5, 1)])).toEqual([])
  })

  it('ignore un pic isolé d’une seule trame', () => {
    expect(riskEpisodes([frame(0), frame(1, 2), frame(2)])).toEqual([])
  })

  it('regroupe deux alertes proches en un événement', () => {
    const episodes = riskEpisodes([
      frame(0),
      frame(1, 2, { lead_distance_m: 30 }),
      frame(1.5, 2, { lead_distance_m: 24 }),
      frame(2),
    ])

    expect(episodes).toEqual([
      {
        t_start: 1,
        t_end: 1.5,
        peak_risk: 2,
        first_aeb_t: null,
        min_distance_m: 24,
      },
    ])
  })

  it('sépare deux épisodes éloignés de plus de 1,5 s', () => {
    const episodes = riskEpisodes([
      frame(1, 2),
      frame(1.5, 2),
      frame(5, 2),
      frame(5.5, 2),
    ])

    expect(episodes.map((episode) => episode.t_start)).toEqual([1, 5])
  })

  it('relève le pic de risque et le premier AEB', () => {
    const episodes = riskEpisodes([
      frame(8, 2),
      frame(8.5, 2),
      frame(9, 3, { lead_distance_m: 12 }),
      frame(9.5, 3, { lead_distance_m: 9 }),
    ])

    expect(episodes).toHaveLength(1)
    expect(episodes[0]).toMatchObject({ peak_risk: 3, first_aeb_t: 9 })
    expect(episodes[0].min_distance_m).toBe(9)
  })
})

describe('episodeSeekTime', () => {
  const episode = {
    t_start: 8,
    t_end: 10,
    peak_risk: 3,
    first_aeb_t: 9,
    min_distance_m: 9,
  }

  it('démarre deux secondes avant le premier AEB', () => {
    expect(episodeSeekTime(episode)).toBe(7)
  })

  it('ne descend pas sous zéro', () => {
    expect(episodeSeekTime({ ...episode, first_aeb_t: 1 })).toBe(0)
  })

  it('se rabat sur le début de l’épisode sans AEB', () => {
    expect(episodeSeekTime({ ...episode, first_aeb_t: null })).toBe(6)
  })
})
