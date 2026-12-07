import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  getConfig: vi.fn(),
  getTimeline: vi.fn(),
  setSource: vi.fn(),
  setMode: vi.fn(() => Promise.resolve({ data: { vision_mode: false } })),
  sync: vi.fn(() => Promise.resolve({ data: {} })),
}))

vi.mock('../../../services/visionService', () => ({ visionService: mocks }))

vi.mock('../../../services/mediaService', () => ({
  mediaService: { uploadVideo: vi.fn() },
}))

vi.mock('../../../contexts/VideoSourceContext', () => {
  // Setters stables, comme les setState du vrai provider.
  const setters = {
    setHasVideo: vi.fn(),
    setPlaying: vi.fn(),
    notifyVideoChanged: vi.fn(),
  }
  return {
    useVideoSource: () => ({
      hasVideo: false,
      playing: false,
      videoVersion: 0,
      ...setters,
    }),
  }
})

import DashcamPanel from '../DashcamPanel'

describe('DashcamPanel — source supprimée', () => {
  it('affiche un état explicite quand la vidéo référencée n’existe plus', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: null,
        videos: [],
        model: { ready: true },
        source_unavailable: { filename: 'disparue.mp4' },
      },
    })
    mocks.getTimeline.mockResolvedValue({
      status: 404,
      data: {
        status: 'unavailable',
        progress: 0,
        error: "La vidéo source « disparue.mp4 » n'existe plus.",
        source_unavailable: { filename: 'disparue.mp4' },
      },
    })

    render(<DashcamPanel />)

    expect(await screen.findByText('Source vidéo indisponible')).toBeInTheDocument()
    expect(screen.getByText(/disparue\.mp4/)).toBeInTheDocument()
    expect(screen.queryByText(/Analyse de la vidéo en cours/)).not.toBeInTheDocument()
    expect(mocks.getTimeline).toHaveBeenCalledTimes(1)
  })
})

describe('DashcamPanel — analyse hors serveur', () => {
  it('affiche la commande CLI quand aucun cache n’existe', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    mocks.getTimeline.mockResolvedValue({
      status: 202,
      data: {
        status: 'analysis_required',
        progress: 0,
        error: null,
        filename: 'clip.mp4',
        command: 'python -m backend.app.vision.cli "clip.mp4"',
      },
    })

    render(<DashcamPanel />)

    expect(await screen.findByText('Analyse vidéo requise')).toBeInTheDocument()
    expect(
      screen.getByText(/backend\.app\.vision\.cli/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Analyse de la vidéo en cours/)).not.toBeInTheDocument()
  })
})
