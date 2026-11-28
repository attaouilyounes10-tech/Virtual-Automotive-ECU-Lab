import { describe, expect, it } from 'vitest'
import { nearestFrame } from '../vision'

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
