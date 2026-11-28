import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const state = vi.hoisted(() => ({ hasVideo: false }))
const mocks = vi.hoisted(() => ({
  setHasVideo: vi.fn(),
  setPlaying: vi.fn(),
  notifyVideoChanged: vi.fn(),
  uploadVideo: vi.fn(),
  setSource: vi.fn(),
}))

vi.mock('../../../contexts/VideoSourceContext', () => ({
  useVideoSource: () => ({
    hasVideo: state.hasVideo,
    playing: false,
    videoVersion: 0,
    setHasVideo: mocks.setHasVideo,
    setPlaying: mocks.setPlaying,
    notifyVideoChanged: mocks.notifyVideoChanged,
  }),
}))

vi.mock('../../../services/mediaService', () => ({
  mediaService: { uploadVideo: mocks.uploadVideo },
}))

vi.mock('../../../services/visionService', () => ({
  visionService: { setSource: mocks.setSource },
}))

import DataSourceBanner from '../DataSourceBanner'

describe('bannière vidéo dashcam', () => {
  beforeEach(() => {
    state.hasVideo = false
    vi.clearAllMocks()
  })

  it('demande une séquence dashcam quand aucune vidéo n’est chargée', () => {
    render(<DataSourceBanner />)

    expect(
      screen.getByText('Aucune vidéo chargée, importez une séquence dashcam'),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Importer une vidéo' })).toBeInTheDocument()
    expect(screen.queryByText(/Simulation/i)).not.toBeInTheDocument()
  })

  it('disparaît dès qu’une vidéo est chargée', () => {
    state.hasVideo = true
    const { container } = render(<DataSourceBanner />)

    expect(container).toBeEmptyDOMElement()
  })

  it('notifie le panneau dashcam après un import réussi', async () => {
    mocks.uploadVideo.mockResolvedValue({ data: { filename: 'clip.mp4' } })
    mocks.setSource.mockResolvedValue({
      data: { video: { filename: 'clip.mp4' }, videos: [], model: { ready: true } },
    })
    const { container } = render(<DataSourceBanner />)
    const input = container.querySelector('input[type="file"]') as HTMLInputElement

    fireEvent.change(input, {
      target: { files: [new File(['video'], 'clip.mp4', { type: 'video/mp4' })] },
    })

    await waitFor(() => expect(mocks.notifyVideoChanged).toHaveBeenCalledTimes(1))
    expect(mocks.setHasVideo).toHaveBeenCalledWith(true)
    expect(mocks.setSource).toHaveBeenCalledWith('clip.mp4')
  })

  it('affiche l’échec et ne notifie pas si l’import échoue', async () => {
    mocks.uploadVideo.mockRejectedValue(new Error('upload refusé'))
    const { container } = render(<DataSourceBanner />)
    const input = container.querySelector('input[type="file"]') as HTMLInputElement

    fireEvent.change(input, {
      target: { files: [new File(['video'], 'clip.mp4', { type: 'video/mp4' })] },
    })

    expect(await screen.findByText("Impossible d'importer la vidéo.")).toBeInTheDocument()
    expect(mocks.notifyVideoChanged).not.toHaveBeenCalled()
  })
})
