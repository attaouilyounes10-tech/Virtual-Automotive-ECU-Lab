import axios from 'axios'
import type {
  VisionCacheState,
  VisionConfig,
  VisionStatus,
  VisionSyncResult,
  VisionTimeline,
} from '../types/vision'

const client = axios.create({
  baseURL: '/api',
  timeout: 20000,
  validateStatus: (status) => status < 500,
})

export const visionService = {
  getTimeline: () => client.get<VisionTimeline | VisionStatus>('/vision/timeline'),
  getCacheState: () => client.get<VisionCacheState>('/vision/cache'),
  getConfig: () => client.get<VisionConfig>('/vision/config'),
  setSource: (videoFilename: string) =>
    client.post<VisionConfig>('/vision/config', { video_filename: videoFilename }),
  setMode: (enabled: boolean) =>
    client.post<{ vision_mode: boolean }>('/vision/mode', { enabled }),
  sync: (t: number) => client.post<VisionSyncResult>('/vision/sync', { t }),
}
