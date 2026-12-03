import { DEFAULT_ASPECT, type AspectRatio } from './aspect'

export type Language = 'auto' | 'id' | 'en'
export type Model = 'base' | 'small'
export type Track = 'original' | 'id' | 'en'
export type Layout = 'crop' | 'fit' | 'split' | 'pip'

export interface Range {
  start_ms: number
  end_ms: number
}

export interface RemoteSelection extends Range {
  url: string
}

export type ImportSource =
  | { method: 'file'; file: File }
  | { method: 'youtube'; url: string }
  | { method: 'remote'; selection: RemoteSelection }

export interface Cue extends Range {
  text: string
}

export interface Crop {
  x: number
  y: number
  w: number
  h: number
}

export interface SplitPanel {
  source: string
  offset_ms: number
  zoom: number
  focus_x: number
  focus_y: number
}

export interface Composition {
  mode: Layout
  aspect_ratio: AspectRatio
  main: Crop
  fit_backdrop?: boolean
  camera: Crop
  split: number
  split_top?: SplitPanel | null
  split_bottom?: SplitPanel | null
  pip_x: number
  pip_y: number
  pip_width: number
  offset_ms: number
  audio: 'source' | 'camera' | 'none'
}

export interface CaptionPlacement { x: number; y: number }

export interface CaptionStyle {
  size: number
  color: 'white' | 'yellow'
  position: 'bottom' | 'middle' | 'top'
  background: boolean
  bold?: boolean
  placement?: CaptionPlacement | null
}

export interface Watermark {
  text: string
  position: 'top-left' | 'top-right'
}

export interface SpeakerLocation { x: number; y: number }
export interface SpeakerFrame { at_ms: number; point: SpeakerLocation | null }
export interface SpeakerPoint extends SpeakerLocation {
  frame_ms?: number | null
  adjustments?: SpeakerFrame[]
  tracking?: SpeakerFrame[]
}
export interface SpeakerBubble { size: number; x: number | null; y: number | null }
export interface SpeakerCut { at_ms: number; person: number | null }

export interface SpeakerStyle {
  enabled: boolean
  people: SpeakerPoint[]
  size: number
  cuts: SpeakerCut[]
  locked_person?: number | null
  bubble?: SpeakerBubble
}

export interface RankingStyle { title: string; rank: number; label: string; total?: number }

export interface ClipData extends Range {
  title: string
  composition: Composition
  tracks: Partial<Record<Track, Cue[]>>
  track: Track
  style: CaptionStyle
  watermark?: Watermark | null
  speaker?: SpeakerStyle | null
  ranking?: RankingStyle | null
}

export interface Clip extends ClipData {
  id: string
  revision: number
  position: number
}

export type EditableClip = Clip | (ClipData & { id: null })

export interface Asset {
  id: string
  name: string
  url: string | null
  duration_ms: number
  width: number
  height: number
  bytes: number
  audio_stream: number | null
}

export interface ArchivedSource {
  id: string
  name: string
  clip_count: number
}

export interface Candidate extends Range {
  excerpt: string
  reason: string
}

export interface ProjectSummary {
  id: string
  title: string
  youtube_id: string | null
  updated: number
}

export interface Project extends ProjectSummary {
  source: Asset | null
  archived_sources: ArchivedSource[]
  camera: Asset | null
  split_assets: Asset[]
  camera_missing: boolean
  needs_source: boolean
  youtube_source_reusable: boolean
  clips: Clip[]
  analysis: { language: string | null; message: string; candidates: Candidate[] } | null
}

export interface ResultFile {
  id: string
  name: string
  url: string
}

export type RankingMode = 'funny' | 'random'

export interface Job {
  id: string
  asset_id?: string
  clip_id?: string
  range?: Range
  kind: 'analysis' | 'caption' | 'translation' | 'speaker' | 'preview' | 'export' | 'proxy' | 'remote' | 'youtube' | RankingMode
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
  stage: string
  progress: number | null
  error: string | null
  cancel_requested: boolean
  created: number
  result: {
    message?: string
    cue_count?: number
    files?: { mp4: ResultFile; srt?: ResultFile }
    clip_id?: string
    clip_ids?: string[]
    track?: Track
    downloaded_bytes?: number
    source_bytes?: number
  } | null
}

export interface Storage {
  used: number
  free: number
  total: number
  categories: Record<string, number>
}

export interface RenderOptions {
  clip_ids: string[]
  resolution: 720 | 1080
  aspect_ratio?: AspectRatio
  burn: boolean
  srt: boolean
  ranking?: { title: string }
}

export const DEFAULT_COMPOSITION: Composition = {
  mode: 'crop', aspect_ratio: DEFAULT_ASPECT, main: { x: 0, y: 0, w: 1, h: 1 }, camera: { x: 0, y: 0, w: 1, h: 1 },
  split: 0.38, pip_x: 0.62, pip_y: 0.07, pip_width: 0.32, offset_ms: 0, audio: 'source',
}

export const DEFAULT_STYLE: CaptionStyle = { size: 48, color: 'white', position: 'bottom', background: false }

export const TRACK_LABELS: Record<Track, string> = { original: 'Asli', id: 'Indonesia', en: 'Inggris' }

export const JOB_LABELS: Record<Job['kind'], string> = {
  analysis: 'Analisis video', caption: 'Transkripsi caption klip', translation: 'Terjemahan', preview: 'Preview FFmpeg', export: 'Ekspor video', proxy: 'Video browser',
  remote: 'Impor potongan MP4', youtube: 'Impor YouTube', speaker: 'Deteksi pembicara', funny: 'Top 5 Lucu', random: 'Top 5 Random',
}

export const isActive = (job: Job) => job.status === 'queued' || job.status === 'running'
