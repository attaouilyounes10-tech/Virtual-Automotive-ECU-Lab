import axios from 'axios'

export interface MediaAsset {
  filename: string
  original_name: string
  url: string
  size_bytes: number
  content_type: string
  uploaded_at: string
}

const client = axios.create({
  baseURL: '/api',
  timeout: 10 * 60 * 1000,
})

export const mediaService = {
  uploadVideo: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return client.post<MediaAsset>('/media/upload', form)
  },
}
