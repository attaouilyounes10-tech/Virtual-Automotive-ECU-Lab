/**
 * Payload télémétrie du backend, partagé par `/api/telemetry` et `/api/ws/live`.
 *
 * Les noms sont ceux du backend (snake_case) et sont figés dans
 * `contracts/telemetry_payload.json` : le backend compare ses payloads réels à
 * ce fichier (`backend/tests/test_telemetry_contract.py`, fixture
 * `telemetry_contract`) et le frontend compare le même fichier à ce type
 * (`types/__tests__/telemetryContract.test.ts`). Un renommage côté backend
 * casse donc un test au lieu de casser silencieusement les pages.
 */
export interface TelemetryResponse {
  speed_kmh: number
  target_speed_kmh: number
  acceleration_mps2: number
  throttle_position_pct: number
  brake_pressure_bar: number
  obstacle_detected: boolean
  obstacle_distance_m: number
  relative_speed_mps: number
  collision_risk_level: number
  fcw_active: boolean
  aeb_active: boolean
}
