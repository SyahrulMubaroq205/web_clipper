import { pipYLimit } from './aspect'
import type { Cue, EditableClip, Range, SpeakerStyle } from './types'

export type Template = 'podcast' | 'gameplay' | 'highlight' | 'ranking'

export const EMPTY_SPEAKER: SpeakerStyle = { enabled: true, people: [], size: .30, cuts: [] }
export const MAX_SPEAKERS = 6
export const DEFAULT_RANKING_TITLE = 'TOP 5 MOMEN'
export const RANKING_PLACEMENT = { x: .55, y: .75 }

export function applyClipTemplate(clip: EditableClip, template: Template): EditableClip {
  const ranking = template === 'ranking'
  const mode = template === 'podcast' || ranking ? 'fit' : template === 'gameplay' ? 'split' : 'crop'
  return {
    ...clip,
    composition: {
      ...clip.composition, mode, aspect_ratio: '9:16',
      fit_backdrop: template === 'podcast' || ranking,
      pip_y: Math.min(clip.composition.pip_y, pipYLimit('9:16', clip.composition.pip_width)),
      split: template === 'gameplay' ? .36 : clip.composition.split,
    },
    style: { size: ranking ? 72 : template === 'highlight' ? 60 : 52,
      color: template === 'gameplay' || ranking ? 'yellow' : 'white',
      position: 'bottom', background: template !== 'highlight' && !ranking, bold: true,
      placement: clip.style.placement ?? (ranking ? RANKING_PLACEMENT : null) },
    speaker: template === 'podcast' ? { ...(clip.speaker ?? EMPTY_SPEAKER), enabled: true }
      : clip.speaker && { ...clip.speaker, enabled: false },
    ranking: ranking ? clip.ranking ?? { title: DEFAULT_RANKING_TITLE, rank: 1, label: [...clip.title].slice(0, 40).join('') } : null,
  }
}

export function rankingWord(cue: Cue, range: Range, time: number) {
  const words = cue.text.trim().split(/\s+/)
  const start = Math.max(cue.start_ms, range.start_ms)
  const duration = Math.min(cue.end_ms, range.end_ms) - start
  if (duration <= 0 || time < start || time >= start + duration) return words[0]
  return words[Math.min(words.length - 1, Math.ceil((time - start + 1) * words.length / duration) - 1)]
}
