import axios from 'axios'
import type { AllEcuStatusResponse, EcuPriorityResponse } from '../types/ecu'
import type { DbcMessagesResponse } from '../types/dbc'
import type { TelemetryResponse } from '../types/telemetry'

const API_BASE = '/api'

const apiClient = axios.create({
  baseURL: API_BASE,
  timeout: 5000,
  headers: { 'Content-Type': 'application/json' }
})

export const apiService = {
  getHealth: () => apiClient.get('/health'),
  getHealthDetailed: () => apiClient.get('/health/detailed'),
  getStatus: () => apiClient.get('/status'),
  getTelemetry: () => apiClient.get<TelemetryResponse>('/telemetry'),
  getCanFrames: (limit?: number) => apiClient.get('/can/frames', { params: { limit } }),
  getEcuStatus: () => apiClient.get<AllEcuStatusResponse>('/ecus/status'),
  getEcuPriority: () => apiClient.get<EcuPriorityResponse>('/ecus/priority'),
  getDbcMessages: () => apiClient.get<DbcMessagesResponse>('/ecus/can/messages'),
  getCanDiagnostics: () => apiClient.get('/can/diagnostics'),
}
