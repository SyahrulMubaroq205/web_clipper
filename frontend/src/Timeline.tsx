import { Brackets, Pause, Play, SkipBack, SkipForward, Timer, Video, ZoomIn, ZoomOut } from 'lucide-react'
import { useRef, useState } from 'react'
import { clock } from './api'
import type { Range } from './types'

interface TimelineProps {
  duration: number
  range: Range | null
  time: number
  playing: boolean
  canEdit: boolean
  canPlay: boolean
  onSeek: (value: number) => void
  onPlay: () => void
  onRange: (value: Range) => void
}

const marks = [0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1]

export function Timeline({ duration, range, time, playing, canEdit, canPlay, onSeek, onPlay, onRange }: TimelineProps) {
  const track = useRef<HTMLDivElement>(null)
  const [zoom, setZoom] = useState<Range | null>(null)
  const start = range?.start_ms ?? 0
  const end = range?.end_ms ?? duration
  const view = zoom && range && start < zoom.end_ms && end > zoom.start_ms && zoom.end_ms <= duration ? zoom : null
  const viewStart = view?.start_ms ?? 0
  const viewEnd = view?.end_ms ?? duration
  const width = Math.max(1, viewEnd - viewStart)
  const position = (value: number) => (Math.min(viewEnd, Math.max(viewStart, value)) - viewStart) / width * 100

  function toggleZoom() {
    if (!range || view) { setZoom(null); return }
    const padding = Math.max(1500, Math.round((end - start) * .25))
    setZoom({ start_ms: Math.max(0, start - padding), end_ms: Math.min(duration, end + padding) })
  }

  function moveTrim(edge: 'start' | 'end', value: number) {
    if (!range) return
    if (edge === 'start') onRange({ start_ms: Math.max(0, Math.min(value, end - 1)), end_ms: end })
    else onRange({ start_ms: start, end_ms: Math.min(duration, Math.max(value, start + 1)) })
  }

  return (
    <section className="panel timeline" aria-label="Timeline video">
      <div className="panel-heading timeline-heading">
        <div className="heading-label"><Timer size={17} /><h2>Timeline</h2></div>
        <div className="transport">
          <button type="button" className="icon-button" aria-label="Ke awal klip" disabled={!duration} onClick={() => onSeek(start)}><SkipBack size={16} /></button>
          <button type="button" className="icon-button play-button" aria-label={playing ? 'Jeda video' : 'Putar video'} disabled={!canPlay} onClick={onPlay}>
            {playing ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" />}
          </button>
          <button type="button" className="icon-button" aria-label="Ke akhir klip" disabled={!duration} onClick={() => onSeek(end)}><SkipForward size={16} /></button>
        </div>
        <button className="button button-quiet compact timeline-zoom" type="button" disabled={!range || !duration}
          aria-pressed={!!view} onClick={toggleZoom}>{view ? <ZoomOut size={15} /> : <ZoomIn size={15} />} Fokus klip</button>
        <div className="time-readout"><span>{clock(time)}</span><span className="muted"> / {clock(duration)}</span></div>
      </div>
      <div className="timeline-body">
        <div className="track-caption"><Video size={15} /><span>Video</span></div>
        <div className="timeline-grid" ref={track}>
          <div className="timeline-ruler" aria-hidden="true">{marks.map((mark) => <span key={mark} style={{ left: `${100 * mark}%` }}>{duration ? clock(Math.round(viewStart + width * mark), false) : mark === 0 ? '00:00' : ''}</span>)}</div>
          <div className="track-bed">
            <input className="seek-range" aria-label="Posisi pemutaran" type="range" min={viewStart} max={duration ? viewEnd : 1}
              value={Math.min(viewEnd, Math.max(viewStart, time))}
              disabled={!duration} onChange={(event) => onSeek(event.currentTarget.valueAsNumber)} />
            {range && <div className="clip-band" style={{ left: `${position(start)}%`, width: `${position(end) - position(start)}%` }}>
              <span className="clip-band-label"><Brackets size={13} /> {clock(end - start, false)}</span>
              {canEdit && (['start', 'end'] as const).map((edge) => <button key={edge} className={`trim-handle trim-${edge}`} type="button"
                aria-label={edge === 'start' ? 'Geser awal klip' : 'Geser akhir klip'}
                onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
                onPointerMove={(event) => {
                  const bounds = track.current?.getBoundingClientRect()
                  if (bounds && event.currentTarget.hasPointerCapture(event.pointerId)) moveTrim(edge, Math.round(viewStart + (event.clientX - bounds.left) * width / bounds.width))
                }}
                onKeyDown={(event) => {
                  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
                    event.preventDefault()
                    moveTrim(edge, (edge === 'start' ? start : end) + (event.key === 'ArrowLeft' ? -250 : 250))
                  }
                }}><span /></button>)}
            </div>}
            <i className="playhead" aria-hidden="true" style={{ left: `${position(time)}%` }} />
          </div>
        </div>
      </div>
    </section>
  )
}
