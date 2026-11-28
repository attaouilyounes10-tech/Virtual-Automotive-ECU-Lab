import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  getCanFrames: vi.fn(),
  getCanDiagnostics: vi.fn(),
  getDbcMessages: vi.fn(),
}))

vi.mock('../../services/apiService', () => ({ apiService: mocks }))

import CANAnalyzerPage from '../CANAnalyzerPage'

describe('Analyseur CAN — erreurs backend', () => {
  it('affiche une erreur visible au lieu de « aucune trame »', async () => {
    mocks.getCanFrames.mockRejectedValue(new Error('Network Error'))
    mocks.getDbcMessages.mockResolvedValue({ data: { messages: [] } })
    mocks.getCanDiagnostics.mockResolvedValue({ data: {} })

    render(<CANAnalyzerPage />)

    expect(await screen.findByText('Trames CAN indisponibles')).toBeInTheDocument()
    expect(screen.getByText('Network Error')).toBeInTheDocument()
    expect(screen.queryByText(/Aucune trame reçue/)).not.toBeInTheDocument()
  })
})
