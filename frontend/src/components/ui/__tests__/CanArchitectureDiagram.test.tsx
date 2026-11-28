import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import CanArchitectureDiagram from '../CanArchitectureDiagram'

describe('schéma d’architecture', () => {
  it('affiche la vidéo dashcam comme unique source de données', () => {
    render(<CanArchitectureDiagram />)

    expect(screen.getByText('Vidéo dashcam importée')).toBeInTheDocument()
    expect(screen.getByText('Vidéo dashcam')).toBeInTheDocument()
    expect(
      screen.getByText('Vidéo dashcam → Perception → Bus CAN → ECU → Actionneur'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Vidéo dashcam → Perception → Bus CAN (DBC) → ECU → Actionneur'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Simulation/i)).not.toBeInTheDocument()
  })
})
