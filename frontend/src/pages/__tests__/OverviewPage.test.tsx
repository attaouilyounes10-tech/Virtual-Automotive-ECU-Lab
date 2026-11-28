import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ getTelemetry: vi.fn() }))

vi.mock('../../services/apiService', () => ({ apiService: mocks }))

vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ isConnected: true, isStale: false, reconnect: vi.fn() }),
}))

vi.mock('../../components/ui/DashcamPanel', () => ({
  default: () => <div>Dashcam</div>,
}))

import OverviewPage from '../OverviewPage'

describe('Vue d’ensemble', () => {
  beforeEach(() => {
    mocks.getTelemetry.mockResolvedValue({ data: {} })
  })

  it('affiche la vidéo dashcam comme unique source de données', async () => {
    render(<OverviewPage />)

    expect(await screen.findByText('Dashcam')).toBeInTheDocument()
    expect(screen.getByText('Vidéo dashcam importée')).toBeInTheDocument()
    expect(screen.queryByText(/Simulation/i)).not.toBeInTheDocument()
  })

  it('affiche une erreur si la télémétrie initiale échoue', async () => {
    mocks.getTelemetry.mockRejectedValue(new Error('HTTP 500'))

    render(<OverviewPage />)

    expect(await screen.findByText('Télémétrie indisponible')).toBeInTheDocument()
    expect(screen.getByText('HTTP 500')).toBeInTheDocument()
  })
})
