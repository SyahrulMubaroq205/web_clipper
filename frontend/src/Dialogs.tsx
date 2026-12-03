import { Download, FileVideo2, HardDrive, History, Link2, Plus, Trash2, Upload, X } from 'lucide-react'
import { createContext, useContext, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { bytes, clock } from './api'
import { ASPECT_LABELS, DEFAULT_ASPECT, frameDimensions, type AspectRatio } from './aspect'
import { Field } from './Inspector'
import { DEFAULT_RANKING_TITLE } from './templates'
import { parseTimestamp } from './time'
import { isActive, JOB_LABELS, type Clip, type ImportSource, type Job, type ProjectSummary, type RenderOptions, type Storage } from './types'

export const DialogNotice = createContext<{ message: string; error: boolean } | null>(null)

export function Dialog({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const notice = useContext(DialogNotice)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} aria-labelledby="dialog-title" onCancel={(event) => { event.preventDefault(); onClose() }}
    onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <div className="dialog-box">
      <div className="dialog-header"><h2 id="dialog-title">{title}</h2><button type="button" className="icon-button" aria-label="Tutup dialog" onClick={onClose}><X size={20} /></button></div>
      {notice && <p className={`dialog-notice ${notice.error ? 'warning-text' : ''}`} role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
      {children}
    </div>
  </dialog>
}

export function ImportDialog({ busy, onClose, onCreate }: {
  busy: boolean; onClose: () => void; onCreate: (title: string, source: ImportSource) => void
}) {
  const [title, setTitle] = useState('')
  const [youtubeUrl, setYoutubeUrl] = useState('')
  const [fileUrl, setFileUrl] = useState('')
  const [start, setStart] = useState('0')
  const [end, setEnd] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [method, setMethod] = useState<ImportSource['method']>('file')
  const [dragging, setDragging] = useState(false)
  const start_ms = parseTimestamp(start)
  const end_ms = parseTimestamp(end)
  const rangeValid = start_ms !== null && end_ms !== null && end_ms > start_ms

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = title.trim() || (method === 'file' && file?.name.replace(/\.[^.]+$/, '').slice(0, 120)) || 'Proyek tanpa judul'
    if (method === 'file' && file) onCreate(name, { method, file })
    if (method === 'youtube') onCreate(name, { method, url: youtubeUrl.trim() })
    if (method === 'remote' && rangeValid) onCreate(name, { method, selection: { url: fileUrl.trim(), start_ms, end_ms } })
  }

  return <Dialog title="Impor video" onClose={onClose}><form className="dialog-content" onSubmit={submit}>
    <Field label="Nama proyek"><input autoFocus maxLength={120} placeholder="Mis. Highlight podcast" value={title} onChange={(event) => setTitle(event.target.value)} /></Field>
    <div className="segmented import-method" aria-label="Metode impor">
      <button type="button" className={method === 'file' ? 'selected' : ''} onClick={() => setMethod('file')}><Upload size={16} /> File lokal</button>
      <button type="button" className={method === 'youtube' ? 'selected' : ''} onClick={() => setMethod('youtube')}><Link2 size={16} /> YouTube</button>
      <button type="button" className={method === 'remote' ? 'selected' : ''} onClick={() => setMethod('remote')}><FileVideo2 size={16} /> Link MP4</button>
    </div>
    {method === 'file' ? <label className={`drop-zone ${dragging ? 'dragging' : ''}`} onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
      onDragLeave={() => setDragging(false)} onDrop={(event) => { event.preventDefault(); setDragging(false); setFile(event.dataTransfer.files[0] ?? null) }}>
      <Upload size={23} /><strong>{file?.name ?? 'Pilih atau letakkan file video'}</strong><span>{file ? bytes(file.size) : 'MP4, MOV, atau WebM'}</span>
      <input type="file" accept=".mp4,.mov,.webm" onChange={(event) => setFile(event.currentTarget.files?.[0] ?? null)} />
    </label> : method === 'youtube' ? <><Field label="URL YouTube"><input type="url" placeholder="https://www.youtube.com/watch?v=…" value={youtubeUrl} onChange={(event) => setYoutubeUrl(event.target.value)} required /></Field>
      <p className="help">Setelah proyek dibuka, pilih Proses Video, Top 5 Lucu, atau Top 5 Random untuk mengambil video dari link ini.</p></> : <>
      <Field label="URL file MP4"><input type="url" maxLength={8192} value={fileUrl} onChange={(event) => setFileUrl(event.target.value)} placeholder="https://media.example/video.mp4" required /></Field>
      <div className="field-pair">
        <Field label="Mulai dari"><input value={start} onChange={(event) => setStart(event.target.value)} placeholder="01:20" required /></Field>
        <Field label="Sampai"><input value={end} onChange={(event) => setEnd(event.target.value)} placeholder="01:45" required /></Field>
      </div>
      <p className="help">Pakai link file langsung dari sumber yang mengizinkan akses dan mendukung HTTP Range. Isi detik atau waktu seperti 01:20.</p>
      {end && !rangeValid && <p className="help warning-text" role="status">Isi waktu yang valid. Waktu akhir harus setelah waktu mulai.</p>}
    </>}
    <div className="dialog-footer"><button type="button" className="button button-secondary" onClick={onClose}>Batal</button>
      <button className="button button-primary" type="submit" disabled={busy || (method === 'file' && !file) || (method === 'remote' && !rangeValid)}>
        <Plus size={16} /> {method === 'remote' ? 'Impor potongan' : 'Buat proyek'}
      </button></div>
  </form></Dialog>
}

export function ProjectsDialog({ projects, active, onClose, onSelect, onNew }: {
  projects: ProjectSummary[]; active?: string; onClose: () => void; onSelect: (id: string) => void; onNew: () => void
}) {
  return <Dialog title="Proyek lokal" onClose={onClose}><div className="dialog-content">
    {projects.length === 0 && <div className="empty-inset"><History size={23} /><p>Belum ada proyek tersimpan.</p></div>}
    {projects.map((project) => <button className="project-item" type="button" key={project.id} onClick={() => onSelect(project.id)}>
      <strong>{project.title}</strong><span>{active === project.id ? 'Terbuka' : new Date(project.updated * 1000).toLocaleDateString('id-ID', { dateStyle: 'medium' })}</span></button>)}
    <div className="dialog-footer"><button type="button" className="button button-primary" onClick={onNew}><Plus size={16} /> Proyek baru</button></div>
  </div></Dialog>
}

export function ExportDialog({ clips, current, busy, onClose, onExport }: {
  clips: Clip[]; current?: string; busy: boolean; onClose: () => void; onExport: (options: RenderOptions) => void
}) {
  const currentRanking = clips.find((clip) => clip.id === current)?.ranking
  const [selected, setSelected] = useState(() => new Set(current ? [current] : clips.map((clip) => clip.id)))
  const [resolution, setResolution] = useState<720 | 1080>(1080)
  const [format, setFormat] = useState<AspectRatio | null>(null)
  const [burn, setBurn] = useState(true)
  const [srt, setSrt] = useState(true)
  const [ranked, setRanked] = useState(!!currentRanking)
  const [rankingTitle, setRankingTitle] = useState(currentRanking?.title ?? DEFAULT_RANKING_TITLE)
  const chosen = clips.filter((clip) => selected.has(clip.id))
  const aspect_ratio = ranked ? '9:16' : format ?? chosen[0]?.composition.aspect_ratio ?? DEFAULT_ASPECT
  const invalidRanking = ranked && (chosen.length > 5 || !rankingTitle.trim())
  return <Dialog title="Ekspor klip" onClose={onClose}><form className="dialog-content" onSubmit={(event) => {
    event.preventDefault()
    if (!chosen.length || invalidRanking) return
    onExport({ resolution, aspect_ratio, burn, srt, clip_ids: chosen.map((clip) => clip.id),
      ranking: ranked ? { title: rankingTitle.trim() } : undefined })
  }}>
    <div className="section-label">Klip sesuai urutan proyek</div>
    <div className="export-list">{clips.map((clip) => <label className="check export-item" key={clip.id}>
      <input type="checkbox" checked={selected.has(clip.id)} onChange={(event) => {
        const next = new Set(selected)
        if (event.target.checked) next.add(clip.id); else next.delete(clip.id)
        setSelected(next)
      }} /><span>{ranked && selected.has(clip.id) ? `${chosen.indexOf(clip) + 1}. ` : ''}{clip.title}</span>
      <small>{clock(clip.end_ms - clip.start_ms, false)}</small></label>)}</div>
    <label className="check"><input type="checkbox" checked={ranked} onChange={(event) => setRanked(event.target.checked)} /> Gabungkan sebagai Ranking Top 5</label>
    {ranked && <>
      <Field label="Judul ranking"><input required maxLength={68} value={rankingTitle} onChange={(event) => setRankingTitle(event.currentTarget.value)} /></Field>
      {chosen.length > 5 && <p className="help warning-text">Pilih maksimal lima klip.</p>}
    </>}
    <div className="field-pair">
      <Field label="Rasio ekspor"><select value={aspect_ratio} disabled={ranked} onChange={(event) => setFormat(event.currentTarget.value as AspectRatio)}>
        {Object.entries(ASPECT_LABELS).map(([value, label]) => <option key={value} value={value}>{value} · {label}</option>)}
      </select></Field>
      <Field label="Resolusi"><select value={resolution} onChange={(event) => setResolution(Number(event.target.value) as 720 | 1080)}>
        {([1080, 720] as const).map((edge) => {
          const { width, height } = frameDimensions(aspect_ratio, edge)
          return <option key={edge} value={edge}>{width} × {height}</option>
        })}
      </select></Field>
    </div>
    {chosen.some((clip) => (clip.composition.aspect_ratio ?? DEFAULT_ASPECT) !== aspect_ratio) &&
      <p className="help">Semua klip pilihan dirender ulang dengan rasio {aspect_ratio}.</p>}
    <label className="check"><input type="checkbox" checked={burn} onChange={(event) => setBurn(event.target.checked)} /> Tempel caption ke video</label>
    <label className="check"><input type="checkbox" checked={srt} onChange={(event) => setSrt(event.target.checked)} /> Sertakan file SRT</label>
    <div className="dialog-footer"><button type="button" className="button button-secondary" onClick={onClose}>Batal</button>
      <button type="submit" className="button button-primary" disabled={busy || selected.size === 0 || invalidRanking}><Download size={16} /> Mulai ekspor</button></div>
  </form></Dialog>
}

const STATUS: Record<Job['status'], string> = { queued: 'Menunggu', running: 'Berjalan', succeeded: 'Selesai', failed: 'Gagal', cancelled: 'Dibatalkan' }

export function JobsDialog({ jobs, onClose, onJob, onOpenClip }: {
  jobs: Job[]; onClose: () => void; onJob: (id: string, action: 'retry' | 'cancel') => void; onOpenClip: (clipId: string) => void
}) {
  return <Dialog title="Pekerjaan & ekspor" onClose={onClose}><div className="dialog-content">
    {jobs.length === 0 && <div className="empty-inset"><History size={23} /><p>Pekerjaan di proyek ini akan muncul di sini.</p></div>}
    {jobs.map((job) => {
      const ranking = job.kind === 'funny' || job.kind === 'random'
      const firstClip = ranking ? job.result?.clip_ids?.[0] : job.kind === 'remote' ? job.result?.clip_id
        : job.kind === 'caption' && job.status === 'succeeded' ? job.clip_id : undefined
      return <div className="job-card" key={job.id}>
      <div className="section-label">{JOB_LABELS[job.kind]}<span className={`subtle-pill status-${job.status}`}>{STATUS[job.status]}</span></div>
      <p className="help">{job.error ?? job.result?.message ?? job.stage}</p>
      {job.result?.downloaded_bytes !== undefined && job.result.source_bytes !== undefined &&
        <p className="help">Transfer media {bytes(job.result.downloaded_bytes)} · ukuran video sumber {bytes(job.result.source_bytes)}</p>}
      {isActive(job) && job.progress !== null && <progress max={1} value={job.progress} />}
      <div className="job-actions">
        {isActive(job) && <button type="button" className="button button-secondary compact" disabled={job.cancel_requested} onClick={() => onJob(job.id, 'cancel')}>Batalkan</button>}
        {(job.status === 'failed' || job.status === 'cancelled') && <button type="button" className="button button-secondary compact" onClick={() => onJob(job.id, 'retry')}>Coba lagi</button>}
        {firstClip && <button type="button" className="button button-secondary compact" onClick={() => onOpenClip(firstClip)}>Buka klip</button>}
        {(job.kind === 'export' || ranking) && job.status === 'succeeded' && Object.entries(job.result?.files ?? {}).map(([type, file]) =>
          <a key={type} className="button button-primary compact" href={`${file.url}?download=true`} download><Download size={15} /> {type.toUpperCase()}</a>)}
      </div>
    </div>})}
  </div></Dialog>
}

export function StorageDialog({ storage, busy, onClose, onClean }: {
  storage: Storage | null; busy: boolean; onClose: () => void; onClean: () => void
}) {
  const labels: Record<string, string> = { sources: 'Video sumber', previews: 'Preview & proxy', exports: 'Hasil ekspor', tmp: 'Sementara', models: 'Model lokal' }
  return <Dialog title="Penyimpanan lokal" onClose={onClose}><div className="dialog-content">
    {storage ? <>
      <div className="storage-highlight"><HardDrive size={20} /><div><strong>{bytes(storage.free)} tersedia</strong><p>{bytes(storage.used)} digunakan Clipper</p></div></div>
      {Object.entries(storage.categories).map(([name, size]) => <div className="storage-line" key={name}><span>{labels[name] ?? name}</span><strong>{bytes(size)}</strong></div>)}
    </> : <p className="help">Memuat ruang disk…</p>}
    <p className="help">Bersihkan hasil render preview. File sumber, proxy pemutaran, dan ekspor tetap tersedia.</p>
    <div className="dialog-footer"><button type="button" className="button button-secondary" disabled={busy || !storage} onClick={onClean}><Trash2 size={16} /> Bersihkan preview</button></div>
  </div></Dialog>
}
