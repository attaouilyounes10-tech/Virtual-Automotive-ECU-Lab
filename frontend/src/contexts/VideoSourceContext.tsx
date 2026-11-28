import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { visionService } from '../services/visionService'

interface VideoSourceContextValue {
  /** Une séquence dashcam est chargée côté backend. */
  hasVideo: boolean
  /** La vidéo dashcam est en cours de lecture (perception active). */
  playing: boolean
  /** Incrémenté après un import/sélection hors du panneau dashcam. */
  videoVersion: number
  setHasVideo: (hasVideo: boolean) => void
  setPlaying: (playing: boolean) => void
  /** Force les vues qui affichent la source à recharger config et timeline. */
  notifyVideoChanged: () => void
}

const fallback: VideoSourceContextValue = {
  hasVideo: false,
  playing: false,
  videoVersion: 0,
  setHasVideo: () => undefined,
  setPlaying: () => undefined,
  notifyVideoChanged: () => undefined,
}

const VideoSourceContext = createContext<VideoSourceContextValue>(fallback)

/** Source de données unique du laboratoire : la vidéo dashcam. */
export function VideoSourceProvider({ children }: { children: React.ReactNode }) {
  const [hasVideo, setHasVideo] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [videoVersion, setVideoVersion] = useState(0)

  const refresh = useCallback(async () => {
    try {
      const { data } = await visionService.getConfig()
      setHasVideo(Boolean(data.video))
    } catch {
      // Backend indisponible : on conserve le dernier état connu.
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  const notifyVideoChanged = useCallback(() => {
    setVideoVersion((version) => version + 1)
    void refresh()
  }, [refresh])

  return (
    <VideoSourceContext.Provider
      value={{
        hasVideo,
        playing,
        videoVersion,
        setHasVideo,
        setPlaying,
        notifyVideoChanged,
      }}
    >
      {children}
    </VideoSourceContext.Provider>
  )
}

export function useVideoSource(): VideoSourceContextValue {
  return useContext(VideoSourceContext)
}
