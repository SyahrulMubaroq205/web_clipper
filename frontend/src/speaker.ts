import type { SpeakerBubble, SpeakerLocation, SpeakerPoint, SpeakerStyle } from './types'

export const DEFAULT_BUBBLE: SpeakerBubble = { size: .32, x: null, y: null }
export const BUBBLE_MIN = .08
export const BUBBLE_MAX = .64

export function clamp(value: number, min = 0, max = 1) {
  return Math.max(min, Math.min(max, value))
}

export function activeSpeaker(speaker: SpeakerStyle, time: number): number | null {
  if (speaker.locked_person != null) return speaker.locked_person
  const cut = speaker.cuts.findLast((item) => item.at_ms <= time)
  return cut?.person ?? null
}

export function speakerLocation(person: SpeakerPoint, time: number): SpeakerLocation | null {
  const tracking = person.tracking ?? []
  if (!tracking.length) {
    return person.adjustments?.findLast((item) => item.at_ms <= time)?.point ?? person
  }
  const index = tracking.findLastIndex((item) => item.at_ms <= time)
  const current = tracking[index]
  if (!current?.point) return null
  const next = tracking[index + 1]
  if (!next?.point) return current.point
  const mix = (time - current.at_ms) / (next.at_ms - current.at_ms)
  return { x: current.point.x + (next.point.x - current.point.x) * mix, y: current.point.y + (next.point.y - current.point.y) * mix }
}

export function bubbleRect(bubble: SpeakerBubble, person: SpeakerPoint, width: number, height: number) {
  const diameter = Math.round(Math.min(width, height) * bubble.size / 2) * 2
  const margin = width * .05
  return {
    x: bubble.x != null ? bubble.x * (width - diameter)
      : person.x < .4 ? margin : person.x > .6 ? width - diameter - margin : (width - diameter) / 2,
    y: bubble.y != null ? bubble.y * (height - diameter) : Math.min(height - diameter, height * .69 - diameter / 2),
    diameter,
  }
}
