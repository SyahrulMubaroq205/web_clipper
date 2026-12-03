import { useRef, type KeyboardEvent, type PointerEvent } from 'react'
import type { CaptionPlacement, CaptionStyle } from './types'

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value))

interface Props {
  text: string
  style: CaptionStyle
  aspect: number
  editable: boolean
  editing: boolean
  ranking?: boolean
  onStart: () => void
  onChange: (placement: CaptionPlacement) => void
}

export function CaptionOverlay({ text, style, aspect, editable, editing, ranking, onStart, onChange }: Props) {
  const overlay = useRef<HTMLDivElement>(null)
  const drag = useRef<{ pointer: number; originX: number; originY: number; x: number; y: number } | null>(null)
  const placement = style.placement && { x: clamp(style.placement.x, .08, .92), y: clamp(style.placement.y, .04, .96) }

  function setFromOffset(button: HTMLButtonElement, x: number, y: number, dx: number, dy: number) {
    const frame = overlay.current?.parentElement
    if (!frame) return
    const bounds = frame.getBoundingClientRect()
    const textHeight = button.getBoundingClientRect().height
    const yPadding = clamp(textHeight / 2 / bounds.height + .015, .04, .49)
    onChange({ x: clamp(x + dx / bounds.width, .08, .92), y: clamp(y + dy / bounds.height, yPadding, 1 - yPadding) })
  }

  function center(button: HTMLButtonElement) {
    const frame = overlay.current?.parentElement?.getBoundingClientRect()
    if (!frame) return null
    const box = button.getBoundingClientRect()
    return placement ?? {
      x: (box.left + box.width / 2 - frame.left) / frame.width,
      y: (box.top + box.height / 2 - frame.top) / frame.height,
    }
  }

  function start(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) return
    const point = center(event.currentTarget)
    if (!point) return
    drag.current = { pointer: event.pointerId, originX: event.clientX, originY: event.clientY, ...point }
    event.currentTarget.setPointerCapture(event.pointerId)
    onStart()
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const state = drag.current
    if (!state || state.pointer !== event.pointerId || !event.currentTarget.hasPointerCapture(event.pointerId)) return
    setFromOffset(event.currentTarget, state.x, state.y, event.clientX - state.originX, event.clientY - state.originY)
  }

  function keyMove(event: KeyboardEvent<HTMLButtonElement>) {
    const directions: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
    const direction = directions[event.key]
    const point = center(event.currentTarget)
    if (!direction || !point) return
    event.preventDefault()
    onStart()
    const step = event.shiftKey ? 15 : 4
    setFromOffset(event.currentTarget, point.x, point.y, direction[0] * step, direction[1] * step)
  }

  const content = <span className={style.background ? 'caption-background' : ''}>{text}</span>
  return <div ref={overlay}
    className={`live-caption ${placement ? 'caption-free' : `caption-${style.position}`}${editing ? ' caption-editing' : ''}${ranking ? ' ranking-caption' : ''}`}
    style={{
      fontSize: `${style.size / aspect / 19.2}cqw`,
      color: style.color === 'yellow' ? (ranking ? '#ffd552' : '#fff16e') : '#fff',
      fontWeight: style.bold ? 700 : 400,
      ...placement && {
        left: `${placement.x * 100}%`,
        top: `${placement.y * 100}%`,
        maxWidth: `${Math.min(.90, 2 * Math.min(placement.x, 1 - placement.x) - .05) * 100}%`,
      },
    }}>
    {editable ? <button type="button" className="caption-grab" aria-label="Geser posisi caption"
      onPointerDown={start} onPointerMove={move} onLostPointerCapture={() => { drag.current = null }} onKeyDown={keyMove}>
      {content}
    </button> : content}
  </div>
}
