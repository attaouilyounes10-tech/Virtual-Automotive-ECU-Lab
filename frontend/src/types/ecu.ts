export interface EcuStatus {
  id: string
  type: string
  active: boolean
  connected: boolean
  last_message_time: number | null
  message_count: number
  priority: boolean
  priority_reason: string
  priority_score: number
  extra: Record<string, unknown>
}

export interface EcuPriorityResponse {
  priority_ecu: string
  priority_type: string
  priority_reason: string
  priority_score: number
  metric: string
}

export interface AllEcuStatusResponse {
  ecus: EcuStatus[]
}
