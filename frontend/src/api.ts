import type { Asset, Clip, ClipData, Cue, Job, Language, Model, Project, ProjectSummary, Range, RankingMode, RemoteSelection, RenderOptions, Storage } from './types'

async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const options: RequestInit = {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  }
  const response = await fetch(`/api${path}`, options).catch(() => {
    throw new Error('Koneksi ke server Clipper terputus. Coba lagi setelah server berjalan.')
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.detail ?? `Permintaan gagal (${response.status}).`)
  }
  return response.json() as Promise<T>
}

export function projectPath(id: string) { return `/projects/${id}` }

export const api = {
  health: () => request<{ models: Record<string, boolean> }>('/health'),
  storage: () => request<Storage>('/storage'),
  clean: () => request<{ removed: number }>('/storage/cache', 'DELETE'),
  projects: () => request<ProjectSummary[]>('/projects'),
  project: (id: string) => request<Project>(projectPath(id)),
  create: (title: string, youtube_url: string | null, remote?: RemoteSelection) =>
    request<Project>('/projects', 'POST', { title, youtube_url, remote }),
  reuseYoutubeSource: (id: string, asset_id: string, reuse: boolean) =>
    request<Project>(`${projectPath(id)}/youtube-source`, 'PUT', { asset_id, reuse }),
  detachSource: (id: string, assetId: string) =>
    request<Project>(`${projectPath(id)}/media/source?${new URLSearchParams({ asset_id: assetId })}`, 'DELETE'),
  restoreSource: (id: string, asset_id: string, previous_asset_id: string | null) =>
    request<Project>(`${projectPath(id)}/media/source/restore`, 'PUT', { asset_id, previous_asset_id }),
  analyze: (id: string, model: Model, language: Language) => request<Job>(`${projectPath(id)}/analysis`, 'POST', { model, language }),
  rank: (id: string, mode: RankingMode, model: Model, language: Language) =>
    request<Job>(`${projectPath(id)}/${mode}`, 'POST', { model, language }),
  jobs: (id: string) => request<Job[]>(`${projectPath(id)}/jobs`),
  job: (id: string, action: 'cancel' | 'retry') => request<Job>(`/jobs/${id}/${action}`, 'POST'),
  addClip: (id: string, clip: ClipData) => request<Clip>(`${projectPath(id)}/clips`, 'POST', clip),
  saveClip: (id: string, clip: Clip) => {
    const { id: clipId, position: _position, ...body } = clip
    return request<Clip>(`${projectPath(id)}/clips/${clipId}`, 'PUT', body)
  },
  removeClip: (id: string, clipId: string) => request(`${projectPath(id)}/clips/${clipId}`, 'DELETE'),
  order: (id: string, clip_ids: string[]) => request(`${projectPath(id)}/clip-order`, 'PUT', { clip_ids }),
  captions: (id: string, clipId: string) => request<Cue[]>(`${projectPath(id)}/clips/${clipId}/auto-captions`),
  transcribeClip: (id: string, clipId: string, model: Model, language: Language) =>
    request<Job>(`${projectPath(id)}/clips/${clipId}/auto-captions`, 'POST', { model, language }),
  captionResult: (id: string) => request<Cue[]>(`/jobs/${id}/captions`),
  shortCaptions: (id: string, range: Range, words = false) =>
    request<Cue[]>(`${projectPath(id)}/auto-captions?start_ms=${range.start_ms}&end_ms=${range.end_ms}${words ? '&mode=words' : ''}`),
  detectSpeakers: (id: string, clipId: string, person?: number) =>
    request<Job>(`${projectPath(id)}/clips/${clipId}/speakers${person === undefined ? '' : `?follow_person=${person}`}`, 'POST'),
  translate: (id: string, clipId: string, source: 'id' | 'en', target: 'id' | 'en', replace: boolean) =>
    request<Job>(`${projectPath(id)}/clips/${clipId}/translation`, 'POST', { source, target, replace }),
  render: (id: string, kind: 'preview' | 'export', options: RenderOptions) =>
    request<Job>(`${projectPath(id)}/renders/${kind}`, 'POST', options),
}

export function uploadMedia(
  id: string, role: 'source' | 'camera' | 'split', file: File, progress: (value: number) => void,
  options?: { model: Model; language: Language },
  previousAssetId?: string,
) {
  const query = new URLSearchParams({ filename: file.name })
  if (previousAssetId) query.set('previous_asset_id', previousAssetId)
  if (options) {
    query.set('analyze', 'true')
    query.set('model', options.model)
    query.set('language', options.language)
  }
  return new Promise<{ project: Project; job: Job | null; asset_id: string }>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('PUT', `/api${projectPath(id)}/media/${role}?${query}`)
    xhr.responseType = 'json'
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) progress(event.loaded / event.total)
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response)
      else reject(new Error(xhr.response?.detail ?? `Unggahan gagal (${xhr.status}).`))
    }
    xhr.onerror = () => reject(new Error('Unggahan terputus. Periksa koneksi dan coba lagi.'))
    xhr.send(file)
  })
}

export function durationLabel(asset: Asset) {
  return `${clock(asset.duration_ms, false)} · ${asset.width}×${asset.height}`
}

export function clock(ms: number, precise = true) {
  const total = Math.floor(ms / 1000)
  const part = (value: number, digits = 2) => String(value).padStart(digits, '0')
  const minutes = Math.floor(total / 60)
  const time = `${part(minutes)}:${part(total % 60)}`
  return precise ? `${time}.${part(Math.floor(ms % 1000), 3)}` : time
}

export function bytes(value: number) {
  if (value < 1024 ** 2) return `${Math.round(value / 1024)} KB`
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`
  return `${(value / 1024 ** 3).toFixed(1)} GB`
}
