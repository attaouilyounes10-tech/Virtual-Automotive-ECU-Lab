import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../../components/ui/DashcamPanel', () => ({
  default: () => <div>Panneau vidéo</div>,
}))

vi.mock('../../hooks/useWebSocket', () => ({
  useWebSocket: () => ({ isConnected: true, isStale: false, reconnect: vi.fn() }),
}))

vi.mock('../../services/apiService', () => ({
  apiService: {
    getTelemetry: vi.fn(() => Promise.resolve({ data: {} })),
  },
}))

import VehicleTelemetryPage from '../VehicleTelemetryPage'

describe('page véhicule pilotée par la vidéo', () => {
  it('affiche la vidéo et aucun contrôle de simulation', async () => {
    render(<VehicleTelemetryPage />)

    expect(await screen.findByText('Panneau vidéo')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Démarrer la simulation' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText(/Simulation/i)).not.toBeInTheDocument()
  })
})
