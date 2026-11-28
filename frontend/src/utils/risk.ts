export const RISK_COLORS = {
  green: '#22c55e',
  orange: '#f97316',
  red: '#ef4444',
} as const

/**
 * Colour of a detection box. Only the lead vehicle can turn orange/red:
 * neighbouring vehicles stay green so they never trigger a false alert.
 */
export function detectionColor(risk: number, isLead: boolean): string {
  if (!isLead) return RISK_COLORS.green
  if (risk >= 3) return RISK_COLORS.red
  if (risk >= 2) return RISK_COLORS.orange
  return RISK_COLORS.green
}
