import { Captions, Crop as CropIcon, Focus, Languages, LayoutPanelTop, Maximize2, Plus, Save, Settings2, Trash2, WandSparkles } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { ASPECT_LABELS, DEFAULT_ASPECT, pipYLimit, type AspectRatio } from './aspect'
import { newSplitPanel, panelAsset, SPLIT_LABEL, splitPanel, type SplitArea } from './split'
import type { Clip, Composition, Crop, Cue, EditableClip, Job, Layout, Model, Project, SplitPanel, Track } from './types'
import { isActive, TRACK_LABELS } from './types'
import { TemplatesPanel } from './TemplatesPanel'

const layouts = [
  { id: 'crop', label: 'Crop', icon: CropIcon }, { id: 'fit', label: 'Fit', icon: Maximize2 },
  { id: 'split', label: 'Split', icon: LayoutPanelTop }, { id: 'pip', label: 'PiP', icon: Focus },
] as const

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}</label>
}

function Slider({ label, value, min, max, step = 1, suffix = '%', onChange }: {
  label: string; value: number; min: number; max: number; step?: number; suffix?: string; onChange: (value: number) => void
}) {
  return <label className="slider-field"><span>{label}<span className="slider-value" aria-hidden="true">{value}{suffix}</span></span>
    <input type="range" min={min} max={max} step={step} value={value} onChange={(event) => onChange(event.currentTarget.valueAsNumber)} />
  </label>
}

function CropControls({ label, crop, onChange }: { label: string; crop: Crop; onChange: (crop: Crop) => void }) {
  const change = (key: keyof Crop, number: number) => {
    const next = { ...crop, [key]: number / 100 }
    if (key === 'w') next.x = Math.min(next.x, 1 - next.w)
    if (key === 'h') next.y = Math.min(next.y, 1 - next.h)
    onChange(next)
  }
  return <details className="details"><summary>{label}</summary><div className="details-content">
    <Slider label="Lebar" min={5} max={100} value={Math.round(crop.w * 100)} onChange={(value) => change('w', value)} />
    <Slider label="Tinggi" min={5} max={100} value={Math.round(crop.h * 100)} onChange={(value) => change('h', value)} />
    <Slider label="Posisi X" min={0} max={Math.round((1 - crop.w) * 100)} value={Math.round(crop.x * 100)} onChange={(value) => change('x', value)} />
    <Slider label="Posisi Y" min={0} max={Math.round((1 - crop.h) * 100)} value={Math.round(crop.y * 100)} onChange={(value) => change('y', value)} />
  </div></details>
}

function Seconds({ value, onChange, min = 0 }: { value: number; onChange: (value: number) => void; min?: number }) {
  return <input type="number" value={value / 1000} min={min} step="0.001" onChange={(event) => {
    const number = event.currentTarget.valueAsNumber
    if (Number.isFinite(number)) onChange(Math.round(number * 1000))
  }} />
}

function SplitAreaControls({ area, panel, crop, project, onPanel, onCrop, onUpload }: {
  area: SplitArea; panel: SplitPanel; crop: Crop; project: Project | null
  onPanel: (panel: SplitPanel) => void; onCrop: (crop: Crop) => void; onUpload: (file: File) => void
}) {
  const label = SPLIT_LABEL[area]
  const files = project?.split_assets ?? []
  const selected = panelAsset(panel, project?.camera ?? null, files)
  const missing = panel.source === 'camera' ? !project?.camera
    : panel.source !== 'project' && !files.some((file) => file.id === panel.source)
  return <section className="split-area" aria-label={label}>
    <h3 className="section-label">{label}</h3>
    <Field label={`Sumber ${label.toLowerCase()}`}><select value={panel.source}
      onChange={(event) => onPanel(newSplitPanel(event.currentTarget.value))}>
      <option value="project">Video proyek</option>
      {project?.camera && <option value="camera">Webcam proyek</option>}
      {files.map((file) => <option key={file.id} value={file.id}>{file.name}</option>)}
      {missing && <option value={panel.source} disabled>Video tidak tersedia</option>}
    </select></Field>
    <label className="button button-secondary compact file-button"><Plus size={15} /> Tambah video {label.toLowerCase()}
      <input type="file" accept=".mp4,.mov,.webm" onChange={(event) => {
        const file = event.currentTarget.files?.[0]
        event.currentTarget.value = ''
        if (file) onUpload(file)
      }} />
    </label>
    {selected && !selected.url && <p className="help">Pratinjau video sedang disiapkan.</p>}
    {panel.source !== 'project' && <Field label="Offset dari awal klip (detik)"><Seconds value={panel.offset_ms} min={-4294967}
      onChange={(offset_ms) => onPanel({ ...panel, offset_ms })} /></Field>}
    <Slider label="Zoom" min={100} max={400} value={Math.round(panel.zoom * 100)} onChange={(value) => onPanel({ ...panel, zoom: value / 100 })} />
    <Slider label="Fokus horizontal" min={0} max={100} value={Math.round(panel.focus_x * 100)} onChange={(value) => onPanel({ ...panel, focus_x: value / 100 })} />
    <Slider label="Fokus vertikal" min={0} max={100} value={Math.round(panel.focus_y * 100)} onChange={(value) => onPanel({ ...panel, focus_y: value / 100 })} />
    <CropControls label={`Crop dasar ${label.toLowerCase()}`} crop={crop} onChange={onCrop} />
  </section>
}

interface InspectorProps {
  project: Project | null
  clip: EditableClip | null
  time: number
  dirty: boolean
  busy: boolean
  onChange: (clip: EditableClip) => void
  onSave: () => void
  onCamera: (file: File) => void
  onSplitUpload: (area: SplitArea, file: File) => void
  onAutoCaption: () => void
  captionJob: Job | undefined
  captionModel: Model
  onTranscribeClip: () => void
  onUseCaptionResult: () => void
  onTranslate: (source: 'id' | 'en', target: 'id' | 'en', replace: boolean) => void
  templates: Omit<React.ComponentProps<typeof TemplatesPanel>, 'clip' | 'time' | 'onChange'>
}

export function Inspector({ project, clip, time, dirty, busy, onChange, onSave, onCamera, onSplitUpload, onAutoCaption,
  captionJob, captionModel, onTranscribeClip, onUseCaptionResult, onTranslate, templates }: InspectorProps) {
  const [tab, setTab] = useState<'layout' | 'caption' | 'template'>('layout')
  const [translationSource, setTranslationSource] = useState<'id' | 'en' | null>(null)
  const source = translationSource ?? (project?.analysis?.language === 'en' ? 'en' : 'id')
  const target = source === 'id' ? 'en' : 'id'
  const comp = clip?.composition
  const aspect = comp?.aspect_ratio ?? DEFAULT_ASPECT
  const mode = comp?.mode ?? 'crop'
  const cues = clip?.tracks[clip.track] ?? []
  const maxTime = project?.source?.duration_ms ?? 0
  const transcribing = !!captionJob && isActive(captionJob)

  function updateComposition(patch: Partial<Composition>) {
    if (clip) onChange({ ...clip, composition: { ...clip.composition, ...patch } })
  }

  function updateCues(next: Cue[]) {
    if (clip) onChange({ ...clip, tracks: { ...clip.tracks, [clip.track]: next } })
  }

  function updateCue(index: number, patch: Partial<Cue>) {
    updateCues(cues.map((cue, item) => item === index ? { ...cue, ...patch } : cue))
  }

  function addCue() {
    if (!clip) return
    const start = Math.max(clip.start_ms, Math.min(time, clip.end_ms - 1))
    updateCues([...cues, { start_ms: start, end_ms: Math.min(start + 1800, clip.end_ms), text: '' }])
  }

  return <aside className="panel inspector" aria-label="Pengaturan klip">
    <div className="panel-heading"><div className="heading-label"><Settings2 size={17} /><h2>Pengaturan</h2></div></div>
    <div className="inspector-tabs" role="group" aria-label="Panel pengaturan">
      <button type="button" aria-pressed={tab === 'template'} onClick={() => setTab('template')}><WandSparkles size={15} /> Template</button>
      <button type="button" aria-pressed={tab === 'layout'} onClick={() => setTab('layout')}><LayoutPanelTop size={15} /> Layout</button>
      <button type="button" aria-pressed={tab === 'caption'} onClick={() => setTab('caption')}><Captions size={16} /> Caption</button>
    </div>
    <div className="inspector-content">
      <fieldset className="inspector-fields" disabled={busy}>
      {tab === 'template' ? <TemplatesPanel {...templates} clip={clip} time={time} onChange={onChange} /> : tab === 'layout' ? <>
        <Field label="Rasio video"><select value={aspect} disabled={!comp} onChange={(event) => {
          const aspect_ratio = event.currentTarget.value as AspectRatio
          if (comp) updateComposition({ aspect_ratio, pip_y: Math.min(comp.pip_y, pipYLimit(aspect_ratio, comp.pip_width)) })
        }}>
          {Object.entries(ASPECT_LABELS).map(([value, label]) => <option key={value} value={value}>{value} · {label}</option>)}
        </select></Field>
        <div className="section-label">Komposisi</div>
        <div className="layout-grid">
          {layouts.map(({ id, label, icon: Icon }) => <button type="button" key={id} disabled={!clip} aria-pressed={mode === id}
            className={`layout-option ${mode === id ? 'active' : ''}`} onClick={() => updateComposition({ mode: id as Layout })}>
            <Icon size={18} /><span>{label}</span>
          </button>)}
        </div>
        {clip && comp ? <>
          {mode === 'split' ? <>
            <Slider label="Tinggi area atas" min={20} max={75} value={Math.round(comp.split * 100)} onChange={(value) => updateComposition({ split: value / 100 })} />
            {(['top', 'bottom'] as const).map((area) => <SplitAreaControls key={area} area={area} project={project}
              panel={splitPanel(comp, area, clip.start_ms, Boolean(project?.camera || project?.camera_missing))}
              crop={area === 'top' ? comp.camera : comp.main}
              onPanel={(panel) => updateComposition({ [`split_${area}`]: panel })}
              onCrop={(crop) => updateComposition(area === 'top' ? { camera: crop } : { main: crop })}
              onUpload={(file) => onSplitUpload(area, file)} />)}
          </> : <CropControls label="Crop video utama" crop={comp.main} onChange={(main) => updateComposition({ main })} />}
          {mode === 'fit' && <label className="check"><input type="checkbox" checked={comp.fit_backdrop ?? false}
            onChange={(event) => updateComposition({ fit_backdrop: event.currentTarget.checked })} /> Latar buram</label>}
          {mode === 'pip' && <>
            <CropControls label="Crop webcam" crop={comp.camera} onChange={(camera) => updateComposition({ camera })} />
            <div className="field-stack composition-options">
                <Slider label="Ukuran webcam" min={15} max={65} value={Math.round(comp.pip_width * 100)} onChange={(value) => updateComposition({
                  pip_width: value / 100, pip_x: Math.min(comp.pip_x, 1 - value / 100), pip_y: Math.min(comp.pip_y, pipYLimit(aspect, value / 100)),
                })} />
                <Slider label="Posisi PiP X" min={0} max={Math.floor((1 - comp.pip_width) * 100 + 0.001)} value={Math.floor(comp.pip_x * 100 + 0.001)} onChange={(value) => updateComposition({ pip_x: value / 100 })} />
                <Slider label="Posisi PiP Y" min={0} max={Math.floor(pipYLimit(aspect, comp.pip_width) * 100 + 0.001)} value={Math.floor(comp.pip_y * 100 + 0.001)} onChange={(value) => updateComposition({ pip_y: value / 100 })} />
              <label className="button button-secondary file-button"><Plus size={15} /> {project?.camera ? 'Ganti file webcam' : 'Pasangkan webcam'}
                <input type="file" accept=".mp4,.mov,.webm" disabled={busy} onChange={(event) => {
                  const file = event.currentTarget.files?.[0]
                  event.currentTarget.value = ''
                  if (file) onCamera(file)
                }} />
              </label>
              {project?.camera && <span className="help truncate">{project.camera.name}</span>}
              {project?.camera_missing && <span className="help warning-text">File webcam hilang. Pasangkan kembali untuk merender.</span>}
              {project?.camera && <Field label="Offset webcam (detik)"><Seconds value={comp.offset_ms} min={-3600} onChange={(offset_ms) => updateComposition({ offset_ms })} /></Field>}
            </div>
          </>}
          <Field label="Sumber audio"><select value={comp.audio} onChange={(event) => updateComposition({ audio: event.target.value as Composition['audio'] })}>
            <option value="source">Video utama</option><option value="camera" disabled={!project?.camera}>Webcam</option><option value="none">Tanpa audio</option>
          </select></Field>
        </> : <p className="help section-help">{project?.source ? 'Pilih klip untuk mengatur crop, webcam, dan audio.' : 'Pasangkan file sumber untuk mengatur rasio dan komposisi.'}</p>}
        <div className="section-label section-divider">Batas klip</div>
        <div className="field-pair">
          <Field label="Mulai (detik)">{clip ? <Seconds value={clip.start_ms} onChange={(value) => onChange({ ...clip, start_ms: Math.max(0, Math.min(value, clip.end_ms - 1)) })} /> : <input disabled placeholder="0.000" />}</Field>
          <Field label="Akhir (detik)">{clip ? <Seconds value={clip.end_ms} onChange={(value) => onChange({ ...clip, end_ms: Math.max(clip.start_ms + 1, Math.min(value, maxTime)) })} /> : <input disabled placeholder="0.000" />}</Field>
        </div>
        {clip && <Field label="Nama klip"><input value={clip.title} maxLength={120} onChange={(event) => onChange({ ...clip, title: event.target.value })} /></Field>}
      </> : clip ? <>
        <Field label="Track aktif"><select value={clip.track} onChange={(event) => onChange({ ...clip, track: event.target.value as Track })}>
          {Object.entries(TRACK_LABELS).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
        </select></Field>
        <div className="caption-tools">
          <button type="button" className="button button-secondary compact" onClick={addCue}><Plus size={15} /> Caption</button>
          <button type="button" className="button button-quiet compact" disabled={!project?.analysis || clip.track !== 'original' || busy} onClick={onAutoCaption}>Ambil dari transkrip</button>
        </div>
        {project?.source?.audio_stream != null && <>
          <button type="button" className="button button-secondary compact" disabled={transcribing} onClick={onTranscribeClip}>
            <WandSparkles size={15} /> Transkrip ulang klip
          </button>
          {transcribing ? <p className="help" role="status">{captionJob.stage}
            {captionJob.progress !== null && ` · ${Math.floor(captionJob.progress * 100)}%`}</p>
            : <p className="help">Baca ulang audio sumber di bagian ini dengan Whisper {captionModel === 'small' ? 'Small' : 'Base'}.</p>}
          {captionJob?.status === 'failed' && <p className="help warning-text" role="alert">{captionJob.error}</p>}
          {captionJob?.status === 'succeeded' && (captionJob.result?.cue_count
            ? <button type="button" className="button button-primary compact" onClick={onUseCaptionResult}>Pakai caption baru</button>
            : <p className="help" role="status">{captionJob.result?.message}</p>)}
        </>}
        {cues.length === 0 && <p className="help">Tambahkan teks atau ambil caption otomatis untuk bagian ini.</p>}
        {cues.map((cue, index) => <div className="caption-card" key={index}>
          <Field label={`Teks caption ${index + 1}`}><textarea rows={2} maxLength={1000} value={cue.text} onChange={(event) => updateCue(index, { text: event.target.value })} /></Field>
          <div className="field-pair"><Field label="Dari (detik)"><Seconds value={cue.start_ms} onChange={(start_ms) => updateCue(index, { start_ms })} /></Field>
            <Field label="Sampai (detik)"><Seconds value={cue.end_ms} onChange={(end_ms) => updateCue(index, { end_ms })} /></Field></div>
          <button type="button" className="icon-button cue-delete" aria-label={`Hapus caption ${index + 1}`} onClick={() => updateCues(cues.filter((_, position) => position !== index))}><Trash2 size={15} /></button>
        </div>)}
        <details className="details"><summary>Gaya caption</summary><div className="details-content">
          <Slider label="Ukuran" min={26} max={80} suffix=" px" value={clip.style.size} onChange={(size) => onChange({ ...clip, style: { ...clip.style, size } })} />
          <div className="field-pair"><Field label="Warna"><select value={clip.style.color} onChange={(event) => onChange({ ...clip, style: { ...clip.style, color: event.target.value as Clip['style']['color'] } })}>
            <option value="white">Putih</option><option value="yellow">Kuning</option></select></Field>
            <Field label="Posisi"><select value={clip.style.placement ? 'custom' : clip.style.position}
              onChange={(event) => onChange({ ...clip, style: { ...clip.style, placement: null, position: event.target.value as Clip['style']['position'] } })}>
              {clip.style.placement && <option value="custom" disabled>Bebas</option>}
              <option value="bottom">Bawah</option><option value="middle">Tengah</option><option value="top">Atas</option></select></Field></div>
          <button type="button" className="button button-secondary compact" onClick={() =>
            onChange({ ...clip, style: { ...clip.style, placement: { x: .5, y: .75 } } })}>Naikkan caption</button>
          <label className="check"><input type="checkbox" checked={clip.style.background} onChange={(event) => onChange({ ...clip, style: { ...clip.style, background: event.target.checked } })} /> Latar teks</label>
          <label className="check"><input type="checkbox" checked={clip.style.bold ?? false} onChange={(event) => onChange({ ...clip, style: { ...clip.style, bold: event.target.checked } })} /> Teks tebal</label>
        </div></details>
        <details className="details"><summary>Terjemahan lokal</summary><div className="details-content">
          <Field label="Arah terjemahan"><select value={source} onChange={(event) => setTranslationSource(event.target.value as 'id' | 'en')}>
            <option value="id">Indonesia ke Inggris</option><option value="en">Inggris ke Indonesia</option>
          </select></Field>
          <button className="button button-secondary compact" type="button" disabled={!clip.tracks.original?.length || busy}
            onClick={() => onTranslate(source, target, !!clip.tracks[target]?.length)}><Languages size={15} /> {clip.tracks[target]?.length ? 'Ganti track terjemahan' : 'Terjemahkan'}</button>
        </div></details>
      </> : <div className="empty-inset"><Captions size={23} /><p>Pilih klip untuk menyunting caption.</p></div>}
      </fieldset>
    </div>
    <div className="inspector-footer"><button className="button button-secondary full" type="button" disabled={!dirty || busy} onClick={onSave}><Save size={16} /> Simpan perubahan</button></div>
  </aside>
}
