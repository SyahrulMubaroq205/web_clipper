import { Clapperboard, Film, Focus, Maximize, MonitorPlay, Radio, Upload, Youtube } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { ASPECT_LABELS, DEFAULT_ASPECT, frameDimensions } from './aspect'
import { CaptionOverlay } from './CaptionOverlay'
import { RankingOverlay } from './RankingOverlay'
import { YoutubeMoment } from './YoutubeMoment'
import { panelAsset, splitPanel, type SplitArea } from './split'
import { activeSpeaker, bubbleRect, DEFAULT_BUBBLE, speakerLocation } from './speaker'
import { SpeakerOverlay } from './SpeakerOverlay'
import { RANKING_PLACEMENT, rankingWord } from './templates'
import type { Asset, CaptionPlacement, CaptionStyle, Composition, Crop, Cue, Range, RankingStyle, ResultFile, SpeakerBubble, SpeakerLocation, SpeakerPoint, SpeakerStyle, SplitPanel, Watermark } from './types'

interface MonitorProps {
  source: Asset | null
  youtubeId: string | null
  showYoutube: boolean
  setShowYoutube: (value: boolean) => void
  camera: Asset | null
  cameraMissing: boolean
  splitAssets: Asset[] | undefined
  frame: Range | null
  composition: Composition
  focusArea: SplitArea | null
  onFocusArea: (area: SplitArea | null) => void
  onFocusChange: (area: SplitArea, x: number, y: number) => void
  canFocus: boolean
  speaker?: SpeakerStyle | null
  speakerPick: number | null
  speakerAdjusting: boolean
  onSpeakerPoint: (point: SpeakerLocation) => void
  onCloseSpeakerPick: () => void
  bubbleEditing: boolean
  canEditBubble: boolean
  onBubbleEditing: (value: boolean) => void
  onBubbleChange: (bubble: SpeakerBubble) => void
  watermark?: Watermark | null
  ranking?: RankingStyle | null
  style: CaptionStyle
  captions: Cue[]
  captionEditing: boolean
  canEditCaption: boolean
  onCaptionEditing: (value: boolean) => void
  onCaptionPlacement: (placement: CaptionPlacement) => void
  time: number
  seek: { time: number; mark: number }
  playing: boolean
  onTime: (time: number) => void
  onStop: () => void
  onImport: () => void
  canImport: boolean
  onRender: () => void
  onError: (message: string) => void
  rendering: boolean
  canRender: boolean
  rendered: ResultFile | undefined
  showRender: boolean
  setShowRender: (value: boolean) => void
  emptyLabel: string
}

function fitSize(width: number, height: number, aspect: number) {
  const w = Math.min(width, height * aspect)
  return { x: (width - w) / 2, y: (height - w / aspect) / 2, w, h: w / aspect }
}

function cropSize(width: number, height: number, aspect: number, zoom: number) {
  return { w: Math.min(width, height * aspect) / zoom, h: Math.min(height, width / aspect) / zoom }
}

function drawVideo(context: CanvasRenderingContext2D, video: HTMLVideoElement | null, crop: Crop,
  x: number, y: number, width: number, height: number, fit = false, panel?: SplitPanel) {
  if (!video || video.readyState < 2 || !video.videoWidth) return
  let sx = video.videoWidth * crop.x
  let sy = video.videoHeight * crop.y
  let sw = video.videoWidth * crop.w
  let sh = video.videoHeight * crop.h
  const aspect = sw / sh
  if (fit) {
    const fitted = fitSize(width, height, aspect)
    x += fitted.x
    y += fitted.y
    width = fitted.w
    height = fitted.h
  } else {
    const visible = cropSize(sw, sh, width / height, panel?.zoom ?? 1)
    sx += (sw - visible.w) * (panel?.focus_x ?? 0.5)
    sy += (sh - visible.h) * (panel?.focus_y ?? 0.5)
    sw = visible.w
    sh = visible.h
  }
  context.drawImage(video, sx, sy, sw, sh, x, y, width, height)
}

function focusGuide(context: CanvasRenderingContext2D, video: HTMLVideoElement, width: number, height: number,
  crop: Crop, panel: SplitPanel, aspect: number) {
  const image = fitSize(width, height, video.videoWidth / video.videoHeight)
  const bounds = { x: image.x + image.w * crop.x, y: image.y + image.h * crop.y, w: image.w * crop.w, h: image.h * crop.h }
  const visible = cropSize(bounds.w, bounds.h, aspect, panel.zoom)
  const left = bounds.x + (bounds.w - visible.w) * panel.focus_x
  const top = bounds.y + (bounds.h - visible.h) * panel.focus_y
  context.drawImage(video, image.x, image.y, image.w, image.h)
  context.fillStyle = 'rgba(8, 10, 12, .64)'
  context.beginPath()
  context.rect(image.x, image.y, image.w, image.h)
  context.rect(left, top, visible.w, visible.h)
  context.fill('evenodd')
  context.strokeStyle = '#d3ff82'
  context.lineWidth = 3
  context.strokeRect(left, top, visible.w, visible.h)
  return { image, bounds, visible, panel }
}

function focusPosition(point: number, start: number, size: number, visible: number, current: number) {
  const travel = size - visible
  return travel > 0.001 ? Math.min(1, Math.max(0, (point - start - visible / 2) / travel)) : current
}

function drawSpeakerPicker(context: CanvasRenderingContext2D, video: HTMLVideoElement, width: number, height: number,
  people: SpeakerPoint[], selected: number, time: number) {
  const image = fitSize(width, height, video.videoWidth / video.videoHeight)
  context.drawImage(video, image.x, image.y, image.w, image.h)
  people.forEach((person, index) => {
    const point = speakerLocation(person, time) ?? person
    const x = image.x + point.x * image.w
    const y = image.y + point.y * image.h
    context.beginPath()
    context.arc(x, y, 11, 0, 2 * Math.PI)
    context.fillStyle = index === selected ? '#d3ff82' : '#fff'
    context.fill()
    context.strokeStyle = '#080a0c'
    context.lineWidth = 2
    context.stroke()
    context.font = 'bold 12px Arial'
    context.textAlign = 'center'
    context.textBaseline = 'middle'
    context.fillStyle = '#080a0c'
    context.fillText(String(index + 1), x, y)
  })
  return image
}

function drawSpeaker(context: CanvasRenderingContext2D, video: HTMLVideoElement, width: number, height: number,
  speaker: SpeakerStyle, person: SpeakerPoint, point: SpeakerLocation) {
  if (video.readyState < 2 || !video.videoWidth) return
  const sourceSide = Math.min(video.videoWidth, video.videoHeight) * speaker.size
  const sourceX = Math.max(0, Math.min(video.videoWidth - sourceSide, video.videoWidth * point.x - sourceSide / 2))
  const sourceY = Math.max(0, Math.min(video.videoHeight - sourceSide, video.videoHeight * point.y - sourceSide * .68))
  const { x, y, diameter } = bubbleRect(speaker.bubble ?? DEFAULT_BUBBLE, person, width, height)
  context.save()
  context.beginPath()
  context.arc(x + diameter / 2, y + diameter / 2, diameter / 2 - 1, 0, 2 * Math.PI)
  context.clip()
  context.drawImage(video, sourceX, sourceY, sourceSide, sourceSide, x, y, diameter, diameter)
  context.restore()
}

function visibleSpeaker(speaker: SpeakerStyle, frame: Range | null, time: number, editing: boolean) {
  if (!speaker.enabled || !frame || time < frame.start_ms || time >= frame.end_ms) return null
  const index = activeSpeaker(speaker, time) ?? (editing ? 0 : -1)
  const person = speaker.people[index]
  if (!person) return null
  const point = speakerLocation(person, time) ?? (editing ? person : null)
  return point ? { person, point } : null
}

function syncedVideo(video: HTMLVideoElement | null, time: number, paused: boolean) {
  if (!video) return null
  if (!(time >= 0 && time < video.duration)) {
    if (!video.paused) video.pause()
    return null
  }
  if (Math.abs(video.currentTime - time) > (paused ? 0.045 : 0.16)) video.currentTime = time
  if (paused && !video.paused) video.pause()
  if (!paused && video.paused) void video.play().catch(() => undefined)
  return video
}

export function Monitor(props: MonitorProps) {
  const { source, camera, composition, playing, seek, frame, onStop, onTime, onError, speaker, speakerPick, bubbleEditing, ranking } = props
  const reference = Boolean(props.youtubeId && (!source || props.showYoutube))
  const aspect = composition.aspect_ratio ?? DEFAULT_ASPECT
  const dimensions = frameDimensions(aspect, 540)
  const picking = speakerPick !== null && !!source && !!speaker?.enabled && !props.showRender
  const canvasSize = picking ? { width: 640, height: Math.max(1, Math.round(640 * source.height / source.width)) } : dimensions
  const clipStart = frame?.start_ms ?? 0
  const cameraAttached = Boolean(camera || props.cameraMissing)
  const panels = useMemo(() => composition.mode === 'split' ? {
    top: splitPanel(composition, 'top', clipStart, cameraAttached),
    bottom: splitPanel(composition, 'bottom', clipStart, cameraAttached),
  } : null, [composition, clipStart, cameraAttached])
  const topUrl = panels && panelAsset(panels.top, camera, props.splitAssets ?? [])?.url
  const bottomUrl = panels && panelAsset(panels.bottom, camera, props.splitAssets ?? [])?.url
  const focusArea = panels && !props.showRender ? props.focusArea : null
  const visibleBubble = speaker && !picking && !focusArea && !props.showRender
    ? visibleSpeaker(speaker, frame, props.time, bubbleEditing) : null
  const sourceRef = useRef<HTMLVideoElement>(null)
  const cameraRef = useRef<HTMLVideoElement>(null)
  const topRef = useRef<HTMLVideoElement>(null)
  const bottomRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const guideRef = useRef<ReturnType<typeof focusGuide> | null>(null)
  const speakerGuide = useRef<ReturnType<typeof fitSize> | null>(null)
  const stageRef = useRef<HTMLDivElement>(null)
  const [sourceError, setSourceError] = useState(false)
  const callbacks = useRef({ onTime, onStop, onError })
  useEffect(() => { callbacks.current = { onTime, onStop, onError } }, [onTime, onStop, onError])
  useEffect(() => { setSourceError(false) }, [source?.url])
  useEffect(() => { if (picking || bubbleEditing) stageRef.current?.scrollIntoView({ block: 'nearest' }) }, [picking, bubbleEditing])

  useEffect(() => {
    const video = sourceRef.current
    if (!video) return
    const apply = () => { video.currentTime = seek.time / 1000 }
    if (video.readyState) apply()
    else video.addEventListener('loadedmetadata', apply, { once: true })
    return () => video.removeEventListener('loadedmetadata', apply)
  }, [seek, source?.url, reference])

  useEffect(() => {
    const video = sourceRef.current
    if (!video) return
    if (!playing || props.showRender) video.pause()
    else video.play().catch((error: DOMException) => {
      if (error.name !== 'AbortError') callbacks.current.onError('Video belum bisa diputar. Coba mulai ulang pemutaran.')
      callbacks.current.onStop()
    })
  }, [playing, props.showRender, source?.url, reference])

  useEffect(() => {
    const main = sourceRef.current
    const cam = cameraRef.current
    const top = topRef.current
    const bottom = bottomRef.current
    const canvas = canvasRef.current
    const context = canvas?.getContext('2d')
    if (!main || !canvas || !context || props.showRender) return
    const { width, height } = canvas
    let animation: number
    let lastTime = -1
    const paint = () => {
      const current = main.currentTime
      if (!main.paused && (main.ended || (frame && current * 1000 >= frame.end_ms))) {
        main.pause()
        callbacks.current.onStop()
      }
      if (Math.abs(current - lastTime) > 0.024 || (main.paused && current !== lastTime)) {
        callbacks.current.onTime(Math.round(current * 1000))
        lastTime = current
      }
      const cameraVideo = cameraAttached ? syncedVideo(cam, current - composition.offset_ms / 1000, main.paused) : main

      context.fillStyle = '#080a0c'
      context.fillRect(0, 0, width, height)
      if (picking) {
        speakerGuide.current = main.readyState >= 2 && !main.seeking && main.videoWidth
          ? drawSpeakerPicker(context, main, width, height, speaker.people, speakerPick, current * 1000) : null
      } else if (panels) {
        const split = Math.round(height * composition.split / 2) * 2
        const panelVideo = (panel: SplitPanel, video: HTMLVideoElement | null) => panel.source === 'project' ? main
          : syncedVideo(video, current - (clipStart + panel.offset_ms) / 1000, main.paused)
        if (focusArea) {
          const upper = focusArea === 'top'
          const video = panelVideo(panels[focusArea], upper ? top : bottom)
          guideRef.current = video && video.readyState >= 2 && !video.seeking && video.videoWidth
            ? focusGuide(context, video, width, height, upper ? composition.camera : composition.main,
              panels[focusArea], width / (upper ? split : height - split)) : null
        } else {
          drawVideo(context, panelVideo(panels.top, top), composition.camera, 0, 0, width, split, false, panels.top)
          drawVideo(context, panelVideo(panels.bottom, bottom), composition.main, 0, split, width, height - split, false, panels.bottom)
        }
      } else {
        if (composition.mode === 'fit' && composition.fit_backdrop) {
          context.save()
          context.filter = 'blur(22px) brightness(.40) saturate(.75)'
          drawVideo(context, main, composition.main, -width * .08, -height * .08, width * 1.16, height * 1.16)
          context.restore()
        }
        if (ranking && composition.mode === 'fit' && composition.fit_backdrop) {
          drawVideo(context, main, composition.main, 0, Math.round(height * .20), width, Math.round(height * .52 / 2) * 2)
        } else {
          drawVideo(context, main, composition.main, 0, 0, width, height, composition.mode === 'fit')
        }
      }
      if (!picking && composition.mode === 'pip') {
        const boxWidth = width * composition.pip_width
        const boxHeight = boxWidth * 9 / 16
        const x = Math.min(width - boxWidth, width * composition.pip_x)
        const y = Math.min(height - boxHeight, height * composition.pip_y)
        context.fillRect(x, y, boxWidth, boxHeight)
        drawVideo(context, cameraVideo, composition.camera, x, y, boxWidth, boxHeight)
      }
      if (!picking && !focusArea && speaker) {
        const target = visibleSpeaker(speaker, frame, current * 1000, bubbleEditing)
        if (target) drawSpeaker(context, main, width, height, speaker, target.person, target.point)
      }
      animation = requestAnimationFrame(paint)
    }
    paint()
    return () => { cancelAnimationFrame(animation); guideRef.current = null; speakerGuide.current = null; cam?.pause(); top?.pause(); bottom?.pause() }
  }, [source?.url, camera?.url, cameraAttached, topUrl, bottomUrl, panels, clipStart, composition, frame,
    focusArea, props.showRender, reference, picking, speaker, speakerPick, bubbleEditing, ranking, canvasSize.width, canvasSize.height])

  function markSpeaker(event: PointerEvent<HTMLCanvasElement>) {
    const image = speakerGuide.current
    if (!image || event.button !== 0) return
    const canvas = event.currentTarget
    const rect = canvas.getBoundingClientRect()
    const x = ((event.clientX - rect.left) * canvas.width / rect.width - image.x) / image.w
    const y = ((event.clientY - rect.top) * canvas.height / rect.height - image.y) / image.h
    if (x >= 0 && x <= 1 && y >= 0 && y <= 1) props.onSpeakerPoint({ x, y })
  }

  function selectFocus(event: PointerEvent<HTMLCanvasElement>, start: boolean) {
    const guide = guideRef.current
    const canvas = event.currentTarget
    if (!focusArea || !guide || !props.canFocus) return
    const rect = canvas.getBoundingClientRect()
    const x = (event.clientX - rect.left) * canvas.width / rect.width
    const y = (event.clientY - rect.top) * canvas.height / rect.height
    const { image, bounds, visible, panel } = guide
    if (start) {
      if (event.button !== 0 || x < image.x || x > image.x + image.w || y < image.y || y > image.y + image.h) return
      canvas.setPointerCapture(event.pointerId)
    } else if (!canvas.hasPointerCapture(event.pointerId)) return
    const focusX = focusPosition(x, bounds.x, bounds.w, visible.w, panel.focus_x)
    const focusY = focusPosition(y, bounds.y, bounds.h, visible.h, panel.focus_y)
    if (focusX !== panel.focus_x || focusY !== panel.focus_y) props.onFocusChange(focusArea, focusX, focusY)
  }

  const captionSample = frame && props.captions.find((cue) => cue.start_ms < frame.end_ms && cue.end_ms > frame.start_ms && cue.text.trim())
  const caption = frame && props.time >= frame.start_ms && props.time < frame.end_ms
    ? props.captions.find((cue) => props.time >= cue.start_ms && props.time < cue.end_ms && cue.text.trim()) : undefined
  const displayedCaption = caption || (props.captionEditing ? captionSample : null)
  const captionStyle = ranking && !props.style.placement ? { ...props.style, placement: RANKING_PLACEMENT } : props.style
  if (reference && props.youtubeId) {
    const id = props.youtubeId
    return <section className="panel monitor-panel" aria-label="Pratinjau video">
      <div className="panel-heading">
        <div className="heading-label"><Youtube size={18} /><h2>Referensi YouTube</h2></div>
        <div className="monitor-source-controls">
          <a className="button button-quiet compact" href={`https://www.youtube.com/watch?v=${id}`} target="_blank" rel="noreferrer">Buka di YouTube</a>
          {source && <button type="button" className="button button-secondary compact" onClick={() => props.setShowYoutube(false)}>Editor</button>}
        </div>
      </div>
      <div className="youtube-reference">
        <iframe title="Video referensi YouTube" src={`https://www.youtube.com/embed/${id}?playsinline=1`}
          referrerPolicy="strict-origin-when-cross-origin" allow="encrypted-media; picture-in-picture" allowFullScreen />
      </div>
      <YoutubeMoment key={id} id={id} />
      {!source && <div className="monitor-footer reference-footer">
        <p className="help">Klik Proses Video di panel Sumber &amp; klip untuk memakai video ini di editor.</p>
        <button type="button" className="button button-secondary compact" disabled={!props.canImport} onClick={props.onImport}>
          <Upload size={15} /> Pilih file lokal
        </button>
      </div>}
    </section>
  }

  return (
    <section className="panel monitor-panel" aria-label="Pratinjau video">
      <div className="panel-heading monitor-heading">
        <div className="heading-label"><MonitorPlay size={17} /><h2>Pratinjau</h2></div>
        <div className="segmented small" aria-label="Mode pratinjau">
          {props.youtubeId && <button type="button" onClick={() => props.setShowYoutube(true)}>YouTube</button>}
          <button type="button" className={!props.showRender ? 'selected' : ''} onClick={() => props.setShowRender(false)}>Editor</button>
          <button type="button" className={props.showRender ? 'selected' : ''} disabled={!props.rendered} onClick={() => props.setShowRender(true)}>FFmpeg</button>
        </div>
      </div>
      <div className="monitor-stage" ref={stageRef}>
        <div className="stage-label"><Radio size={13} /> {picking ? `TANDAI ORANG ${speakerPick + 1}` : focusArea ? `FOKUS ${focusArea === 'top' ? 'ATAS' : 'BAWAH'}` : props.showRender ? `HASIL RENDER ${aspect}` : `KANVAS ${aspect}`}</div>
        <div className="video-frame" style={{ '--frame-ratio': canvasSize.width / canvasSize.height } as CSSProperties}>
          {source?.url && !sourceError && <>
            <video hidden ref={sourceRef} src={source.url} preload="auto" playsInline muted={composition.audio !== 'source'}
              onEnded={onStop} onError={() => setSourceError(true)} />
            {camera?.url && (composition.mode === 'pip' || composition.audio === 'camera') &&
              <video hidden ref={cameraRef} src={camera.url} preload="auto" playsInline muted={composition.audio !== 'camera'} />}
            {topUrl && <video hidden ref={topRef} src={topUrl} preload="auto" playsInline muted />}
            {bottomUrl && <video hidden ref={bottomRef} src={bottomUrl} preload="auto" playsInline muted />}
          </>}
          {props.showRender && props.rendered ? <video className="rendered-video" src={props.rendered.url} controls playsInline />
            : source?.url && !sourceError ? <>
              <canvas aria-label={picking ? 'Tandai posisi mulut pembicara' : focusArea ? 'Pilih titik fokus pada video sumber' : 'Kanvas komposisi video'}
                className={focusArea || picking ? 'focus-canvas' : undefined} ref={canvasRef} width={canvasSize.width} height={canvasSize.height}
                onPointerDown={(event) => picking ? markSpeaker(event) : selectFocus(event, true)} onPointerMove={(event) => selectFocus(event, false)} />
              {ranking && !picking && !focusArea && <RankingOverlay ranking={ranking} width={dimensions.width} height={dimensions.height} />}
              {!picking && !focusArea && props.watermark?.text.trim() && <span className={`live-watermark watermark-${props.watermark.position}`}
                style={{ fontSize: `${3.5 * Math.min(dimensions.width, dimensions.height) / dimensions.width}cqw`, top: ranking ? '17%' : undefined }}>
                {props.watermark.text.trim()}
              </span>}
              {displayedCaption && !picking && !focusArea && <CaptionOverlay
                text={ranking && frame ? rankingWord(displayedCaption, frame, props.time) : displayedCaption.text} style={captionStyle} ranking={!!ranking}
                aspect={dimensions.width / dimensions.height} editable={props.canEditCaption && !bubbleEditing} editing={props.captionEditing}
                onStart={() => { if (playing) onStop() }} onChange={props.onCaptionPlacement} />}
              {visibleBubble && props.canEditBubble && !props.captionEditing && <SpeakerOverlay bubble={speaker?.bubble ?? DEFAULT_BUBBLE} person={visibleBubble.person}
                width={dimensions.width} height={dimensions.height} editing={bubbleEditing}
                onStart={() => { if (playing) onStop() }} onChange={props.onBubbleChange} />}
            </> : <div className="portrait-placeholder">
              <div className="portrait-grid" aria-hidden="true" />
              <div className="placeholder-content">
                <div className="placeholder-icon">{source ? <Film size={25} /> : <Clapperboard size={25} />}</div>
                <strong>{sourceError ? 'Video gagal dimuat' : source ? 'Menunggu media' : 'Kanvas kosong'}</strong>
                <p>{sourceError ? 'Buka preview FFmpeg untuk memeriksa klip.' : props.emptyLabel}</p>
                {!source && <button type="button" className="button button-primary compact" disabled={!props.canImport} onClick={props.onImport}><Upload size={15} /> Impor video</button>}
              </div>
            </div>}
        </div>
        <button className="icon-button fullscreen" type="button" title="Layar penuh" aria-label="Layar penuh"
          onClick={() => document.fullscreenElement ? void document.exitFullscreen() : stageRef.current?.requestFullscreen?.().catch(() => undefined)}><Maximize size={16} /></button>
      </div>
      {picking && <div className="split-focus-tools"><span className="help">{props.speakerAdjusting ? 'Pilih posisi mulut yang baru' : 'Klik tepat di bagian mulut'} orang {speakerPick + 1}.</span>
        <button className="button button-quiet compact" type="button" onClick={props.onCloseSpeakerPick}>Batal</button></div>}
      {!picking && !focusArea && !props.showRender && source?.url && !sourceError && speaker?.enabled && speaker.people.length > 0 &&
        <div className="split-focus-tools">
          <button type="button" className="button button-secondary compact" disabled={!props.canEditBubble}
            onClick={() => props.onBubbleEditing(!bubbleEditing)}>{bubbleEditing ? 'Selesai atur lingkaran' : 'Atur lingkaran'}</button>
          {bubbleEditing && <span className="help speaker-edit-help">Geser lingkaran atau tarik pegangannya untuk mengubah ukuran.</span>}
        </div>}
      {!picking && !focusArea && !props.showRender && source?.url && !sourceError && captionSample &&
        <div className="split-focus-tools">
          <button className="button button-secondary compact" type="button" disabled={!props.canEditCaption}
            onClick={() => props.onCaptionEditing(!props.captionEditing)}>
            {props.captionEditing ? 'Selesai atur caption' : 'Atur posisi caption'}
          </button>
          {props.captionEditing && <span className="help">Geser teks. Posisi berlaku untuk semua caption di klip ini.</span>}
        </div>}
      {!picking && panels && source?.url && !sourceError && !props.showRender && <div className="split-focus-tools">
        <div className="segmented small" role="group" aria-label="Fokus Split">
          <button type="button" aria-pressed={focusArea === 'top'} className={focusArea === 'top' ? 'selected' : ''}
            disabled={!props.canFocus || (panels.top.source !== 'project' && !topUrl)}
            onClick={() => props.onFocusArea(focusArea === 'top' ? null : 'top')}><Focus size={14} /> Fokus atas</button>
          <button type="button" aria-pressed={focusArea === 'bottom'} className={focusArea === 'bottom' ? 'selected' : ''}
            disabled={!props.canFocus || (panels.bottom.source !== 'project' && !bottomUrl)}
            onClick={() => props.onFocusArea(focusArea === 'bottom' ? null : 'bottom')}><Focus size={14} /> Fokus bawah</button>
        </div>
        {focusArea && <button type="button" className="button button-secondary compact" onClick={() => props.onFocusArea(null)}>Selesai</button>}
        {focusArea && <p className="help">Klik atau geser kotak fokus pada video. Gunakan Zoom di Layout untuk mengatur ukurannya.</p>}
      </div>}
      <div className="monitor-footer"><span>{ASPECT_LABELS[aspect]} <span className="muted">/</span> {aspect}</span>
        <button type="button" className="button button-quiet compact" disabled={props.rendering || !props.canRender} onClick={props.onRender}>
          <Film size={15} /> {props.rendering ? 'Merender…' : 'Render preview'}
        </button>
      </div>
      {props.youtubeId && <details className="youtube-share-details">
        <summary>Bagikan momen YouTube</summary>
        <YoutubeMoment key={props.youtubeId} id={props.youtubeId} />
      </details>}
    </section>
  )
}
