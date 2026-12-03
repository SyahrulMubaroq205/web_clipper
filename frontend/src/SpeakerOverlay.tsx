import { MoveDiagonal2 } from 'lucide-react'
import { useRef, type KeyboardEvent, type PointerEvent } from 'react'
import { BUBBLE_MAX, BUBBLE_MIN, bubbleRect, clamp } from './speaker'
import type { SpeakerBubble, SpeakerPoint } from './types'

interface Props {
  bubble: SpeakerBubble
  person: SpeakerPoint
  width: number
  height: number
  editing: boolean
  onStart: () => void
  onChange: (bubble: SpeakerBubble) => void
}

export function SpeakerOverlay({ bubble, person, width, height, editing, onStart, onChange }: Props) {
  const overlay = useRef<HTMLDivElement>(null)
  const drag = useRef<{
    pointer: number; resizing: boolean; startX: number; startY: number; scaleX: number; scaleY: number;
    rect: ReturnType<typeof bubbleRect>
  } | null>(null)
  const rect = bubbleRect(bubble, person, width, height)
  const shortest = Math.min(width, height)

  function update(x: number, y: number, size: number) {
    const diameter = Math.round(shortest * size / 2) * 2
    onChange({
      size, x: clamp(x / (width - diameter)), y: clamp(y / (height - diameter)),
    })
  }

  function start(event: PointerEvent<HTMLButtonElement>, resizing: boolean) {
    if (event.button !== 0) return
    const frame = overlay.current?.parentElement?.getBoundingClientRect()
    if (!frame) return
    drag.current = {
      pointer: event.pointerId, resizing, startX: event.clientX, startY: event.clientY,
      scaleX: width / frame.width, scaleY: height / frame.height, rect,
    }
    event.currentTarget.setPointerCapture(event.pointerId)
    onStart()
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const state = drag.current
    if (!state || state.pointer !== event.pointerId || !event.currentTarget.hasPointerCapture(event.pointerId)) return
    const dx = (event.clientX - state.startX) * state.scaleX
    const dy = (event.clientY - state.startY) * state.scaleY
    const previous = state.rect
    if (state.resizing) {
      const size = clamp((previous.diameter + (dx + dy) / 2) / shortest, BUBBLE_MIN, BUBBLE_MAX)
      update(previous.x, previous.y, size)
    } else {
      update(previous.x + dx, previous.y + dy, bubble.size)
    }
  }

  function keyMove(event: KeyboardEvent<HTMLButtonElement>, resizing: boolean) {
    const distances: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
    const offset = distances[event.key]
    if (!offset) return
    event.preventDefault()
    onStart()
    if (resizing) {
      update(rect.x, rect.y, clamp(bubble.size + (offset[0] - offset[1]) * .01, BUBBLE_MIN, BUBBLE_MAX))
    } else {
      const step = event.shiftKey ? 18 : 5
      update(rect.x + step * offset[0], rect.y + step * offset[1], bubble.size)
    }
  }

  const pointer = {
    onPointerMove: move,
    onLostPointerCapture: () => { drag.current = null },
  }
  return <div ref={overlay} className={`speaker-overlay${editing ? ' editing' : ''}`} style={{
    left: `${rect.x / width * 100}%`, top: `${rect.y / height * 100}%`,
    width: `${rect.diameter / width * 100}%`, height: `${rect.diameter / height * 100}%`,
  }}>
    <button type="button" className="speaker-move" aria-label="Geser lingkaran pembicara" title="Geser lingkaran"
      {...pointer} onPointerDown={(event) => start(event, false)} onKeyDown={(event) => keyMove(event, false)} />
    <button type="button" className="speaker-resize" aria-label="Ubah ukuran lingkaran" title="Seret untuk mengubah ukuran"
      {...pointer} onPointerDown={(event) => start(event, true)} onKeyDown={(event) => keyMove(event, true)}><MoveDiagonal2 size={13} /></button>
  </div>
}
