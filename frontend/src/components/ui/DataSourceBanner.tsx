import { useRef, useState } from 'react'
import { Loader2, Upload, Video } from 'lucide-react'
import { mediaService } from '../../services/mediaService'
import { visionService } from '../../services/visionService'
import { useVideoSource } from '../../contexts/VideoSourceContext'

export default function DataSourceBanner() {
  const { hasVideo, setHasVideo, notifyVideoChanged } = useVideoSource()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  if (hasVideo) return null

  const importVideo = async (file: File) => {
    setBusy(true)
    setError(null)
    try {
      const uploaded = await mediaService.uploadVideo(file)
      await visionService.setSource(uploaded.data.filename)
      setHasVideo(true)
      notifyVideoChanged()
    } catch {
      setError("Impossible d'importer la vidéo.")
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3 px-4 py-3 bg-gray-900 border border-gray-800 rounded-lg">
      <Video className="h-4 w-4 text-cyan-400 flex-shrink-0" aria-hidden="true" />
      <p className="flex-1 text-sm text-gray-300">
        Aucune vidéo chargée, importez une séquence dashcam
      </p>
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={busy}
        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-green-700 hover:bg-green-600 text-xs font-medium text-white disabled:opacity-50"
      >
        {busy ? (
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
        ) : (
          <Upload className="h-3.5 w-3.5" aria-hidden="true" />
        )}
        Importer une vidéo
      </button>
      <input
        ref={inputRef}
        type="file"
        className="hidden"
        accept="video/mp4,video/quicktime,video/x-msvideo,video/x-matroska,video/webm"
        onChange={(event) => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (file) void importVideo(file)
        }}
      />
      {error && <p className="w-full text-xs text-red-400">{error}</p>}
    </div>
  )
}
