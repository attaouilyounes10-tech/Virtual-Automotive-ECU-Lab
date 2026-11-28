import { describe, expect, it } from 'vitest'
import { detectionColor, RISK_COLORS } from '../risk'

describe('couleur des cadres selon le risque', () => {
  it('garde les véhicules voisins en vert même en alerte', () => {
    expect(detectionColor(3, false)).toBe(RISK_COLORS.green)
    expect(detectionColor(2, false)).toBe(RISK_COLORS.green)
  })

  it('passe le leader du vert à l’orange puis au rouge', () => {
    expect(detectionColor(0, true)).toBe(RISK_COLORS.green)
    expect(detectionColor(1, true)).toBe(RISK_COLORS.green)
    expect(detectionColor(2, true)).toBe(RISK_COLORS.orange)
    expect(detectionColor(3, true)).toBe(RISK_COLORS.red)
  })
})
