import { describe, it, expect } from 'vitest'
import contract from '../../../../contracts/telemetry_payload.json'
import type { TelemetryResponse } from '../telemetry'
import type { WSMessage } from '../websocket'

// `Record<keyof T, true>` oblige à lister chaque champ exactement une fois :
// un champ retiré ou renommé dans le type casse la compilation, un champ
// ajouté au contrat partagé casse le test.
describe('contrat du payload télémétrie', () => {
  it('expose exactement les champs définis dans le contrat partagé', () => {
    const dataKeys: Record<keyof TelemetryResponse, true> = {
      speed_kmh: true,
      target_speed_kmh: true,
      acceleration_mps2: true,
      throttle_position_pct: true,
      brake_pressure_bar: true,
      obstacle_detected: true,
      obstacle_distance_m: true,
      relative_speed_mps: true,
      collision_risk_level: true,
      fcw_active: true,
      aeb_active: true,
    }

    expect(Object.keys(dataKeys).sort()).toEqual([...contract.data_keys].sort())
  })

  it("l'enveloppe WebSocket correspond au contrat", () => {
    const envelopeKeys: Record<keyof WSMessage, true> = {
      type: true,
      session_id: true,
      seq: true,
      timestamp: true,
      data: true,
    }

    expect(Object.keys(envelopeKeys).sort()).toEqual([...contract.envelope_keys].sort())
  })
})
