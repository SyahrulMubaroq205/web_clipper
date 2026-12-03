import { ChevronDown, ChevronUp, Clapperboard, Download, FileVideo2, Laugh, Play, Plus, RefreshCw, Shuffle, Sparkles, Trash2, Upload } from 'lucide-react'
import { Fragment, useState, type Ref } from 'react'
import { clock, durationLabel } from './api'
import { Field } from './Inspector'
import { isActive, JOB_LABELS, type Candidate, type Clip, type Job, type Language, type Model, type Project, type RankingMode } from './types'

const RANKING_ACTIONS = [
  { mode: 'funny', icon: Laugh, description: 'Setup, punchline, sampai reaksi tawa.' },
  { mode: 'random', icon: Shuffle, description: 'Momen nyeleneh dengan hook dalam tiga detik.' },
] as const

interface MediaPanelProps {
  project: Project | null
  clipId: string | undefined
  candidate: Candidate | null
  model: Model
  language: Language
  busy: boolean
  importingRemote: boolean
  youtubeJob: Job | undefined
  analysisJob: Job | undefined
  rankingJobs: Record<RankingMode, Job | undefined>
  models: Record<string, boolean>
  sourcePicker: Ref<HTMLInputElement>
  onModel: (model: Model) => void
  onLanguage: (language: Language) => void
  onImport: () => void
  onUpload: (file: File) => void
  onReuseSource: (reuse: boolean) => void
  onDetachSource: () => void
  onRestoreSource: (id: string) => void
  onAnalyze: () => void
  onRank: (mode: RankingMode) => void
  onManual: () => void
  onSelect: (clip: Clip) => void
  onCandidate: (candidate: Candidate) => void
  onAddCandidate: (candidate: Candidate, index: number) => void
  onReorder: (index: number, delta: number) => void
  onDelete: (clip: Clip) => void
}

export function MediaPanel(props: MediaPanelProps) {
  const { project, candidate, clipId, busy, youtubeJob, analysisJob, rankingJobs, model, language, models } = props
  const analysisBusy = !!analysisJob && isActive(analysisJob)
  const source = project?.source
  const canProcess = Boolean(source || project?.youtube_id)
  const youtubeBusy = !!youtubeJob && isActive(youtubeJob)
  const canRank = canProcess && source?.audio_stream !== null && !youtubeBusy && !busy && models.laughter !== false
  const [tab, setTab] = useState<'clips' | 'candidates'>('clips')
  const candidates = project?.analysis?.candidates ?? []
  const clips = project?.clips ?? []
  const archived = project?.archived_sources ?? []
  const fileInput = <input ref={props.sourcePicker} type="file" accept=".mp4,.mov,.webm" disabled={busy} onChange={(event) => {
    const file = event.currentTarget.files?.[0]
    event.currentTarget.value = ''
    if (file) props.onUpload(file)
  }} />

  return <aside className="panel media-panel" aria-label="Sumber dan klip">
    <div className="panel-heading"><div className="heading-label"><Clapperboard size={17} /><h2>Sumber &amp; klip</h2></div>
      <button className="icon-button" type="button" aria-label="Buat proyek baru" title="Buat proyek baru" onClick={props.onImport}><Plus size={19} /></button></div>
    <div className="media-content">
      {source ? <>
        <div className="media-file"><span className="media-file-icon"><FileVideo2 size={19} /></span>
          <div className="min-w-0"><strong className="truncate" title={source.name}>{source.name}</strong><span>{durationLabel(source)}</span></div>
        </div>
        <div className="source-buttons">
          <label className="button button-secondary compact file-button"><RefreshCw size={15} /> Ganti file{fileInput}</label>
          <button type="button" className="button button-quiet compact" disabled={busy} onClick={props.onDetachSource}><Trash2 size={15} /> Hapus file</button>
        </div>
      </> : props.importingRemote ? <p className="help">Potongan dari link sedang diimpor.</p> : project ? <div className="source-needed">
        <strong>{project.youtube_id ? 'Video YouTube' : 'Butuh file sumber'}</strong>
        <p className="help">{project.youtube_id ? 'Clipper mengambil video dari link ini saat kamu memilih proses di bawah.' : 'Pilih MP4, MOV, atau WebM dari perangkat.'}</p>
        <label className={`button ${project.youtube_id ? 'button-secondary' : 'button-primary'} full file-button`}><Upload size={16} /> {project.youtube_id ? 'Pasangkan file lokal' : 'Unggah video'}{fileInput}</label>
      </div> : <button type="button" className="import-tile" onClick={props.onImport}>
        <span className="import-tile-icon"><Upload size={18} /></span><span><strong>Impor video</strong><small>File lokal atau tautan YouTube</small></span>
      </button>}
      {source && project?.youtube_id && <div className="source-actions">
        <label className="check"><input type="checkbox" checked={project.youtube_source_reusable ?? false} disabled={busy}
          onChange={(event) => props.onReuseSource(event.currentTarget.checked)} /> Pakai file ini untuk proyek baru dengan tautan yang sama</label>
      </div>}
      {archived.length > 0 && <details className="details"><summary>File sebelumnya</summary>
        <div className="details-content">
          {archived.map((asset) => <button type="button" key={asset.id} className="archived-source" disabled={busy}
            aria-label={`Pakai kembali ${asset.name}`} onClick={() => props.onRestoreSource(asset.id)}>
            <span className="truncate" title={asset.name}>{asset.name}</span><small>{asset.clip_count} klip</small>
          </button>)}
        </div>
      </details>}

      <details className="details analysis-details"><summary>Pengaturan analisis</summary><div className="details-content">
        <div className="field-pair">
          <Field label="Model"><select value={model} onChange={(event) => props.onModel(event.target.value as Model)}>
            <option value="base">Base · lebih cepat</option><option value="small">Small · lebih akurat</option>
          </select></Field>
          <Field label="Bahasa"><select value={language} onChange={(event) => props.onLanguage(event.target.value as Language)}><option value="auto">Otomatis</option><option value="id">Indonesia</option><option value="en">Inggris</option></select></Field>
        </div>
        {models[model] === false && <p className="help">Pasang model dengan <code>.\setup.ps1 -ModelsOnly -Models {model}</code> di laptop host.</p>}
      </div></details>
      <button type="button" className="button button-analysis full" disabled={!canProcess || youtubeBusy || analysisBusy || busy} onClick={() => {
        setTab('candidates')
        props.onAnalyze()
      }}><Sparkles size={16} /> {analysisBusy ? 'Menganalisis…' : 'Proses Video'}</button>
      {analysisBusy && <p className="help media-note">{analysisJob.stage}
        {analysisJob.progress !== null && ` · ${Math.floor(analysisJob.progress * 100)}%`}</p>}
      {analysisJob?.status === 'failed' && <p className="help warning-text media-note" role="alert">{analysisJob.error}</p>}
      {source?.audio_stream === null && <p className="help media-note">Sumber tanpa audio. Klip dan caption bisa dibuat manual.</p>}
      {RANKING_ACTIONS.map(({ mode, icon: Icon, description }) => {
        const job = rankingJobs[mode]
        const label = JOB_LABELS[mode]
        const active = !!job && isActive(job)
        const mp4 = job?.result?.files?.mp4
        return <Fragment key={mode}>
          <button type="button" className="button button-secondary full" disabled={!canRank || active}
            aria-describedby={`ranking-${mode}-help`} onClick={() => props.onRank(mode)}>
            <Icon size={16} /> {active ? `Membuat ${label}…` : `Buat ${label}`}
          </button>
          <p className="help media-note" id={`ranking-${mode}-help`}>{description}</p>
          {active && <p className="help media-note" role="status">{job.stage}
            {job.progress !== null && ` · ${Math.floor(job.progress * 100)}%`}</p>}
          {job?.status === 'failed' && <p className="help warning-text media-note" role="alert">{job.error}</p>}
          {job?.status === 'succeeded' && (mp4
            ? <a className="button button-quiet compact full" href={`${mp4.url}?download=true`} download>
              <Download size={15} /> Unduh {label}
            </a> : <p className="help media-note" role="status">{job.result?.message}</p>)}
        </Fragment>
      })}
      {canProcess && models.laughter === false && source?.audio_stream !== null &&
        <p className="help media-note">Pasang model tawa dengan <code>.\setup.ps1 -ModelsOnly -Models laughter</code>.</p>}
      {youtubeBusy && <p className="help media-note" role="status">{youtubeJob.stage}</p>}
      {!source && youtubeJob?.status === 'failed' && <p className="help warning-text media-note" role="alert">{youtubeJob.error}</p>}

      <div className="clip-tabs segmented" aria-label="Daftar klip">
        <button type="button" className={tab === 'clips' ? 'selected' : ''} onClick={() => setTab('clips')}>Klip <span>{clips.length}</span></button>
        <button type="button" className={tab === 'candidates' ? 'selected' : ''} onClick={() => setTab('candidates')}>Kandidat <span>{candidates.length}</span></button>
      </div>
      {tab === 'clips' ? <>
        {clips.length === 0 && <div className="empty-inset"><Clapperboard size={23} />
          <strong>{source ? 'Klip awal siap diedit' : 'Belum ada klip'}</strong>
          <p>{source ? 'Atur rasio, komposisi, atau batas klip. Klip dibuat saat disimpan atau diekspor.' : project?.youtube_id ? 'Klip bisa diedit setelah sumber YouTube siap.' : 'Pasangkan file sumber untuk mulai membuat klip.'}</p>
        </div>}
        <div className="clip-list">{clips.map((clip, index) => <div className={`clip-card ${clip.id === clipId && !candidate ? 'active' : ''}`} key={clip.id}>
          <button type="button" className="clip-select" onClick={() => props.onSelect(clip)} aria-label={`Buka klip ${clip.title}`}>
            <span className="clip-icon"><Play size={15} /></span><span className="min-w-0"><strong className="truncate">{clip.title}</strong><small>{clock(clip.start_ms, false)} – {clock(clip.end_ms, false)}</small></span>
          </button>
          <div className="clip-actions">
            <button type="button" className="icon-button" aria-label={`Naikkan ${clip.title}`} disabled={index === 0 || busy} onClick={() => props.onReorder(index, -1)}><ChevronUp size={14} /></button>
            <button type="button" className="icon-button" aria-label={`Turunkan ${clip.title}`} disabled={index === clips.length - 1 || busy} onClick={() => props.onReorder(index, 1)}><ChevronDown size={14} /></button>
            <button type="button" className="icon-button" aria-label={`Hapus ${clip.title}`} disabled={busy} onClick={() => props.onDelete(clip)}><Trash2 size={14} /></button>
          </div>
        </div>)}</div>
        <button type="button" className="button button-secondary compact full" disabled={!source || busy} onClick={props.onManual}><Plus size={16} /> Tambah klip manual</button>
      </> : <>
        <p className="help">{analysisBusy ? 'Klip manual tetap bisa diedit selagi analisis berjalan.' : project?.analysis?.message ?? 'Klik Proses Video untuk mencari momen dari transkrip.'}</p>
        {candidates.map((item, index) => <article className={`candidate-card ${candidate?.start_ms === item.start_ms ? 'active' : ''}`} key={item.start_ms}>
          <button type="button" className="candidate-range" onClick={() => props.onCandidate(item)}><Play size={14} /> {clock(item.start_ms, false)} – {clock(item.end_ms, false)}</button>
          <p>{item.excerpt}</p><small>{item.reason}</small>
          <button type="button" className="button button-secondary compact" disabled={busy} onClick={() => { props.onAddCandidate(item, index); setTab('clips') }}><Plus size={15} /> Pakai klip</button>
        </article>)}
      </>}
    </div>
  </aside>
}
