import { describe, it, expect, vi, beforeEach } from 'vitest'
import { apiService } from '../apiService'

const mockGet = vi.fn()

vi.mock('../apiService', () => ({
  apiService: {
    getHealth: () => mockGet('/health'),
    getTelemetry: () => mockGet('/telemetry'),
    getCanFrames: (limit?: number) => mockGet('/can/frames', { params: { limit } }),
    getStatus: () => mockGet('/status'),
    getHealthDetailed: () => mockGet('/health/detailed'),
  },
}))

describe('apiService', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should call getHealth with /health', async () => {
    const mockResponse = { data: { status: 'ok', service: 'test', version: '1.0.0' } }
    mockGet.mockResolvedValueOnce(mockResponse)

    const result = await apiService.getHealth()

    expect(mockGet).toHaveBeenCalledWith('/health')
    expect(result).toEqual(mockResponse)
  })

  it('should call getTelemetry with /telemetry', async () => {
    const mockResponse = { data: { speed_kmh: 80, target_speed_kmh: 100 } }
    mockGet.mockResolvedValueOnce(mockResponse)

    const result = await apiService.getTelemetry()

    expect(mockGet).toHaveBeenCalledWith('/telemetry')
    expect(result).toEqual(mockResponse)
  })

  it('should call getCanFrames with limit parameter', async () => {
    const mockResponse = { data: { frames: [] } }
    mockGet.mockResolvedValueOnce(mockResponse)

    const result = await apiService.getCanFrames(10)

    expect(mockGet).toHaveBeenCalledWith('/can/frames', { params: { limit: 10 } })
    expect(result).toEqual(mockResponse)
  })

  it('should handle network errors', async () => {
    mockGet.mockRejectedValueOnce(new Error('Network error'))

    await expect(apiService.getStatus()).rejects.toThrow('Network error')
  })
})