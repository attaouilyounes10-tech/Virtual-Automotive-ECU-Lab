import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  getConfig: vi.fn(),
  getTimeline: vi.fn(),
  getCacheState: vi.fn(),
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

// Les mocks sont partagés par le fichier : sans remise à zéro, les appels d'un
// test précédent (panneau encore monté) s'ajoutent à ceux du suivant et
// masquent une double requête.
beforeEach(() => {
  vi.clearAllMocks()
})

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

  it('explique pourquoi le cache existant ne convient plus', async () => {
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
        reason: 'outdated',
        error: null,
        filename: 'clip.mp4',
        command: 'python -m backend.app.vision.cli clip.mp4',
      },
    })

    render(<DashcamPanel />)

    expect(await screen.findByText(/ancien format d'analyse/)).toBeInTheDocument()
    expect(screen.queryByText(/Aucune analyse en cache/)).not.toBeInTheDocument()
  })

  it('affiche l’étape que la CLI est en train d’exécuter', async () => {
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
        reason: 'missing',
        error: null,
        filename: 'clip.mp4',
        command: 'python -m backend.app.vision.cli clip.mp4',
      },
    })
    mocks.getCacheState.mockResolvedValue({
      status: 200,
      data: { mtime: null, analysis: { progress: 0.42, stage: 'detect' } },
    })

    render(<DashcamPanel />)

    expect(
      await screen.findByText(/42 %/, {}, { timeout: 6000 }),
    ).toBeInTheDocument()
    expect(screen.getByText('Détection des véhicules')).toBeInTheDocument()
  }, 10000)

  it('affiche le motif d’échec publié par la CLI', async () => {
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
        reason: 'missing',
        error: null,
        filename: 'clip.mp4',
        command: 'python -m backend.app.vision.cli clip.mp4',
      },
    })
    mocks.getCacheState.mockResolvedValue({
      status: 200,
      data: {
        mtime: null,
        analysis: {
          progress: 0.9,
          error: 'Modèle ONNX introuvable',
        },
      },
    })

    render(<DashcamPanel />)

    expect(
      await screen.findByText("L'analyse a échoué", {}, { timeout: 6000 }),
    ).toBeInTheDocument()
    expect(screen.getByText('Modèle ONNX introuvable')).toBeInTheDocument()
    // Pas de barre de progression pour un échec : elle suggérerait que
    // l'analyse continue.
    expect(screen.queryByText(/Analyse en cours/)).not.toBeInTheDocument()
  }, 10000)
})

describe('DashcamPanel — cache réécrit', () => {
  const timeline = (frameCount: number, mtime: number) => ({
    video: {
      filename: 'clip.mp4',
      url: '/api/media/videos/clip.mp4',
      width: 960,
      height: 540,
      duration_s: 10,
      source_fps: 30,
      analysis_fps: 6,
    },
    model: 'yolov8n',
    frames: Array.from({ length: frameCount }, (_, index) => ({
      t: index * 0.5,
      detections: [],
      speed_kmh: 90,
      speed_valid: true,
      lead: null,
      lead_distance_m: null,
      relative_speed_mps: 0,
      ttc_s: null,
      risk: 0,
      fcw: false,
      aeb: false,
    })),
    summary: {
      frames: frameCount,
      detections: 0,
      max_speed_kmh: 90,
      min_lead_distance_m: null,
      aeb_frames: 0,
      duration_s: 10,
    },
    cache_mtime: mtime,
  })

  it('recharge la timeline quand la CLI réécrit le cache, sans recharger la page', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    mocks.getTimeline
      .mockResolvedValueOnce({ status: 200, data: timeline(2, 1) })
      .mockResolvedValue({ status: 200, data: timeline(3, 2) })
    mocks.getCacheState.mockResolvedValue({ status: 200, data: { mtime: 2 } })

    render(<DashcamPanel />)

    expect(await screen.findByText('2 images analysées')).toBeInTheDocument()
    expect(mocks.getTimeline).toHaveBeenCalledTimes(1)
    // La sonde voit la nouvelle mtime et redemande la timeline complète.
    expect(
      await screen.findByText('3 images analysées', {}, { timeout: 8000 }),
    ).toBeInTheDocument()
    // Une seule sonde et une seule requête supplémentaire : pas de double
    // chargement caché derrière la mise à jour à chaud.
    expect(mocks.getCacheState).toHaveBeenCalledTimes(1)
    expect(mocks.getTimeline).toHaveBeenCalledTimes(2)
  }, 15000)

  it('retire la timeline quand le cache disparaît pendant la lecture', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    mocks.getTimeline
      .mockResolvedValueOnce({ status: 200, data: timeline(2, 1) })
      .mockResolvedValue({
        status: 202,
        data: {
          status: 'analysis_required',
          error: null,
          filename: 'clip.mp4',
          command: 'python -m backend.app.vision.cli clip.mp4',
        },
      })
    mocks.getCacheState.mockResolvedValue({ status: 200, data: { mtime: null } })

    render(<DashcamPanel />)

    expect(await screen.findByText('2 images analysées')).toBeInTheDocument()
    expect(
      await screen.findByText('Analyse vidéo requise', {}, { timeout: 8000 }),
    ).toBeInTheDocument()
    // La timeline du cache disparu ne doit plus rester affichée.
    expect(screen.queryByText('2 images analysées')).not.toBeInTheDocument()
  }, 15000)

  it('affiche la vitesse réellement appliquée quand le VCU la maintient', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    const data = timeline(2, 1)
    // La trame n'est pas valide : le VCU garde la mesure précédente.
    data.frames = data.frames.map((frame, index) =>
      index === 0 ? { ...frame, speed_kmh: 117, speed_valid: false } : frame,
    )
    mocks.getTimeline.mockResolvedValue({ status: 200, data })
    mocks.getCacheState.mockResolvedValue({ status: 200, data: { mtime: 1 } })
    mocks.sync.mockResolvedValue({
      data: { speed_kmh: 63.8, speed_valid: false, speed_held: true },
    })

    render(<DashcamPanel />)

    expect(await screen.findByText('2 images analysées')).toBeInTheDocument()
    // La synchronisation est déclenchée par la lecture ; en jsdom, un
    // `timeupdate` suffit à faire répondre `/vision/sync`.
    const video = document.querySelector('video')
    expect(video).not.toBeNull()
    fireEvent.timeUpdate(video!)

    expect(await screen.findByText('Vitesse maintenue')).toBeInTheDocument()
    // Superposition et carte des métriques affichent la valeur appliquée.
    expect(screen.getAllByText(/63\.8/)).toHaveLength(2)
    expect(screen.queryByText(/117\.0/)).not.toBeInTheDocument()
  })

  it('oublie la vitesse appliquée quand une nouvelle timeline arrive', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    mocks.getTimeline
      .mockResolvedValueOnce({ status: 200, data: timeline(2, 1) })
      .mockResolvedValue({ status: 200, data: timeline(3, 2) })
    mocks.getCacheState.mockResolvedValue({ status: 200, data: { mtime: 2 } })
    mocks.sync.mockResolvedValue({
      data: { speed_kmh: 63.8, speed_valid: false, speed_held: true },
    })

    render(<DashcamPanel />)

    expect(await screen.findByText('2 images analysées')).toBeInTheDocument()
    fireEvent.timeUpdate(document.querySelector('video')!)
    expect(await screen.findByText('Vitesse maintenue')).toBeInTheDocument()

    // La CLI a réécrit le cache : la valeur de l'ancienne analyse disparaît.
    expect(
      await screen.findByText('3 images analysées', {}, { timeout: 8000 }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Vitesse maintenue')).not.toBeInTheDocument()
    expect(screen.queryByText(/63\.8/)).not.toBeInTheDocument()
    expect(screen.getAllByText(/90\.0/).length).toBeGreaterThan(0)
  }, 15000)

  it("oublie la vitesse appliquée quand on change de source", async () => {
    const config = {
      video: { filename: 'clip.mp4' },
      videos: [{ filename: 'clip.mp4' }, { filename: 'autre.mp4' }],
      model: { ready: true },
      source_unavailable: null,
    }
    mocks.getConfig.mockResolvedValue({ data: config })
    mocks.setSource.mockResolvedValue({
      data: { ...config, video: { filename: 'autre.mp4' } },
    })
    mocks.getTimeline
      .mockResolvedValueOnce({ status: 200, data: timeline(2, 1) })
      .mockResolvedValue({ status: 200, data: timeline(3, 2) })
    mocks.getCacheState.mockResolvedValue({ status: 200, data: { mtime: 2 } })
    mocks.sync.mockResolvedValue({
      data: { speed_kmh: 63.8, speed_valid: false, speed_held: true },
    })

    render(<DashcamPanel />)

    expect(await screen.findByText('2 images analysées')).toBeInTheDocument()
    fireEvent.timeUpdate(document.querySelector('video')!)
    expect(await screen.findByText('Vitesse maintenue')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Vidéo source'), {
      target: { value: 'autre.mp4' },
    })

    expect(mocks.setSource).toHaveBeenCalledWith('autre.mp4')
    expect(
      await screen.findByText('3 images analysées', {}, { timeout: 8000 }),
    ).toBeInTheDocument()
    expect(screen.queryByText('Vitesse maintenue')).not.toBeInTheDocument()
    expect(screen.queryByText(/63\.8/)).not.toBeInTheDocument()
  }, 15000)

  it('signale une vitesse estimée douteuse', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    const data = timeline(2, 1)
    data.frames = data.frames.map((frame, index) =>
      index === 0 ? { ...frame, speed_valid: false } : frame,
    )
    mocks.getTimeline.mockResolvedValue({ status: 200, data })
    mocks.getCacheState.mockResolvedValue({ status: 200, data: { mtime: 1 } })

    render(<DashcamPanel />)

    expect(
      await screen.findByText(/Vitesse estimée peu fiable/),
    ).toBeInTheDocument()
  })

  it('saute un peu avant le premier AEB de l’épisode cliqué', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    const data = timeline(60, 1)
    // Trames à 0,5 s : alerte de 8,0 à 8,5 s puis freinage dès 9,0 s ;
    // seconde alerte isolée à 25,0 s, sans freinage.
    data.frames = data.frames.map((frame, index) => {
      if (index >= 16 && index <= 20) {
        return { ...frame, risk: index >= 18 ? 3 : 2, aeb: index >= 18 }
      }
      if (index === 50 || index === 51) return { ...frame, risk: 2 }
      return frame
    })
    mocks.getTimeline.mockResolvedValue({ status: 200, data })
    mocks.getCacheState.mockResolvedValue({ status: 200, data: { mtime: 1 } })

    render(<DashcamPanel />)

    // Seuls les freinages sont cliquables ; l'alerte isolée est comptée.
    expect(
      await screen.findByRole('button', { name: /freinage/ }),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /alerte/ }),
    ).not.toBeInTheDocument()
    expect(screen.getByText(/\+ 1 alerte/)).toBeInTheDocument()

    const video = document.querySelector('video')
    expect(video).not.toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /freinage/ }))

    expect(video!.currentTime).toBeCloseTo(7)
    expect(mocks.sync).toHaveBeenCalledWith(7)
  })

  it('affiche la progression de la CLI puis recharge la timeline', async () => {
    mocks.getConfig.mockResolvedValue({
      data: {
        video: { filename: 'clip.mp4' },
        videos: [{ filename: 'clip.mp4' }],
        model: { ready: true },
        source_unavailable: null,
      },
    })
    mocks.getTimeline
      .mockResolvedValueOnce({
        status: 202,
        data: {
          status: 'analysis_required',
          reason: 'missing',
          error: null,
          filename: 'clip.mp4',
          command: 'python -m backend.app.vision.cli clip.mp4',
        },
      })
      .mockResolvedValue({ status: 200, data: timeline(2, 5) })
    mocks.getCacheState
      .mockResolvedValueOnce({
        status: 200,
        data: { mtime: null, analysis: { progress: 0.42 } },
      })
      .mockResolvedValue({ status: 200, data: { mtime: 5 } })

    render(<DashcamPanel />)

    expect(await screen.findByText('Analyse vidéo requise')).toBeInTheDocument()
    expect(
      await screen.findByText(/42 %/, {}, { timeout: 6000 }),
    ).toBeInTheDocument()
    // Le cache apparaît : la sonde déclenche le rechargement, la barre s'efface.
    expect(
      await screen.findByText('2 images analysées', {}, { timeout: 8000 }),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Analyse en cours/)).not.toBeInTheDocument()
  }, 20000)
})
