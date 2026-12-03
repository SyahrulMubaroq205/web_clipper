import { Activity, ChevronDown, CircleAlert, Download, HardDrive, History, House, Scissors, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, uploadMedia } from './api'
import { DialogNotice, ExportDialog, ImportDialog, JobsDialog, ProjectsDialog, StorageDialog } from './Dialogs'
import { Home } from './Home'
import { Inspector } from './Inspector'
import { MediaPanel } from './MediaPanel'
import { Monitor } from './Monitor'
import { newSplitPanel, panelAsset, SPLIT_LABEL, splitPanel, type SplitArea } from './split'
import { applyClipTemplate, MAX_SPEAKERS, type Template } from './templates'
import { Timeline } from './Timeline'
import { DEFAULT_COMPOSITION, DEFAULT_STYLE, isActive, JOB_LABELS } from './types'
import type { Candidate, CaptionPlacement, Clip, EditableClip, ImportSource, Job, Language, Model, Project, ProjectSummary, Range, RankingMode, RenderOptions, SpeakerBubble, SpeakerLocation, Storage } from './types'

type Modal = 'import' | 'projects' | 'jobs' | 'export' | 'storage' | null

export function App() {
  const [project, setProject] = useState<Project | null>(null)
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [jobs, setJobs] = useState<Job[]>([])
  const [models, setModels] = useState<Record<string, boolean>>({})
  const [online, setOnline] = useState(false)
  const [storage, setStorage] = useState<Storage | null>(null)
  const [modal, setModal] = useState<Modal>(null)
  const [notice, setNotice] = useState<{ message: string; error: boolean } | null>(null)
  const [busy, setBusy] = useState(false)
  const [uploadProgress, setUploadProgress] = useState<number | null>(null)
  const [draft, setDraft] = useState<EditableClip | null>(null)
  const [dirty, setDirty] = useState(false)
  const [candidate, setCandidate] = useState<Candidate | null>(null)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [seek, setSeek] = useState({ time: 0, mark: 0 })
  const [previewId, setPreviewId] = useState<string>()
  const [showRender, setShowRender] = useState(false)
  const [showYoutube, setShowYoutube] = useState(false)
  const [focusArea, setFocusArea] = useState<SplitArea | null>(null)
  const [speakerPick, setSpeakerPick] = useState<{ person: number; adjust: boolean } | null>(null)
  const [bubbleEditing, setBubbleEditing] = useState(false)
  const [captionEditing, setCaptionEditing] = useState(false)
  const [preferredModel, setModel] = useState<Model>()
  const [language, setLanguage] = useState<Language>('auto')
  const activeRef = useRef<string | undefined>(undefined)
  const sourceRef = useRef<string | undefined>(undefined)
  const snapshotTime = useRef(0)
  const busyRef = useRef(false)
  const sourcePicker = useRef<HTMLInputElement>(null)

  const source = project?.source ?? null
  const model = preferredModel ?? (models.small ? 'small' : 'base')
  const duration = source?.duration_ms ?? 0
  const hasClips = Boolean(project?.clips.length)
  const starter = useMemo<EditableClip | null>(() => duration && !hasClips && !candidate ? {
    id: null, title: 'Klip 1', start_ms: 0, end_ms: Math.min(duration, 30000), composition: DEFAULT_COMPOSITION,
    tracks: {}, track: 'original', style: DEFAULT_STYLE,
  } : null, [duration, hasClips, candidate])
  const editableClip = draft ?? starter
  const frame = candidate ?? editableClip
  const composition = editableClip?.composition ?? DEFAULT_COMPOSITION
  const renderedJob = jobs.find((job) => job.id === previewId)
  const rendered = renderedJob?.result?.files?.mp4
  const activeJobs = jobs.filter(isActive)
  const analysisJobs = jobs.filter((job) => job.kind === 'analysis' && job.asset_id === source?.id)
  const analysisJob = analysisJobs.find(isActive) ?? analysisJobs[0]
  function rankingJob(mode: RankingMode) {
    const matches = jobs.filter((job) => job.kind === mode && job.asset_id === source?.id)
    return matches.find(isActive) ?? matches[0]
  }
  const speakerJobs = jobs.filter((job) => job.kind === 'speaker' && job.clip_id === editableClip?.id)
  const speakerJob = speakerJobs.find(isActive) ?? speakerJobs[0]
  const captionJobs = jobs.filter((job) => job.kind === 'caption' && job.asset_id === source?.id && job.clip_id === editableClip?.id
    && job.range?.start_ms === editableClip?.start_ms && job.range?.end_ms === editableClip?.end_ms)
  const captionJob = captionJobs.find(isActive) ?? captionJobs[0]
  const captionModel = models.small ? 'small' : model
  const importingRemote = activeJobs.some((job) => job.kind === 'remote')
  const youtubeJobs = jobs.filter((job) => job.kind === 'youtube')
  const youtubeJob = youtubeJobs.find(isActive) ?? youtubeJobs[0]
  const visibleJob = activeJobs.find((job) => job.status === 'running') ?? activeJobs[activeJobs.length - 1]

  useEffect(() => {
    let alive = true
    async function check() {
      try {
        const status = await api.health()
        if (alive) { setModels(status.models); setOnline(true) }
      } catch {
        if (alive) setOnline(false)
      }
    }
    void check()
    const timer = window.setInterval(check, 5000)
    const saved = window.localStorage.getItem('clipper-project')
    if (saved) void api.project(saved).then((value) => {
      if (alive && !activeRef.current && window.localStorage.getItem('clipper-project') === saved) activate(value)
    }).catch(() => undefined)
    return () => { alive = false; window.clearInterval(timer) }
  }, [])

  const projectId = project?.id
  useEffect(() => {
    if (!projectId) return
    let alive = true
    let timer: number
    let last = ''
    let refreshAfter = 0
    async function poll(id: string) {
      try {
        const next = await api.jobs(id)
        if (!alive || activeRef.current !== id) return
        setJobs(next)
        const completed = next.filter((job) => ['analysis', 'translation', 'speaker', 'proxy', 'remote', 'youtube', 'funny', 'random'].includes(job.kind) && job.status === 'succeeded')
        const change = completed.map((job) => job.id).join(',')
        if (change !== last || Date.now() > refreshAfter) {
          last = change
          const value = await api.project(id)
          refreshAfter = Date.now() + 5000
          if (alive && applySnapshot(value)) {
            const imported = completed.find((job) => job.kind === 'remote')?.result?.clip_id
            if (imported) setDraft((current) => current ?? value.clips.find((clip) => clip.id === imported) ?? null)
          }
        }
      } catch {
        // The next poll reconnects to the same durable queue.
      } finally {
        if (alive) timer = window.setTimeout(() => void poll(id), 1400)
      }
    }
    void poll(projectId)
    return () => { alive = false; window.clearTimeout(timer) }
  }, [projectId])

  useEffect(() => {
    if (!draft?.id || dirty) return
    const next = project?.clips.find((clip) => clip.id === draft.id)
    if (next && next.revision !== draft.revision) setDraft(next)
  }, [project?.clips, draft, dirty])

  useEffect(() => {
    if (rendered) {
      setPlaying(false)
      setShowYoutube(false)
      setFocusArea(null)
      setSpeakerPick(null)
      setBubbleEditing(false)
      setCaptionEditing(false)
      setShowRender(true)
    }
  }, [rendered?.id])

  useEffect(() => {
    if (!notice || notice.error) return
    const timer = window.setTimeout(() => setNotice(null), 4000)
    return () => window.clearTimeout(timer)
  }, [notice])

  function notify(message: string, error = false) { setNotice({ message, error }) }

  async function perform(operation: () => Promise<void>) {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setNotice(null)
    try { await operation() }
    catch (error) { notify(error instanceof Error ? error.message : 'Terjadi kesalahan. Coba lagi.', true) }
    finally { busyRef.current = false; setBusy(false); setUploadProgress(null) }
  }

  function goTo(value: number) {
    setTime(value)
    setSeek((previous) => ({ time: value, mark: previous.mark + 1 }))
  }

  function clearPreview() { setPreviewId(undefined); setShowRender(false) }

  function choose(clip: Clip | null) {
    setDraft(clip)
    setDirty(false)
    setCandidate(null)
    setPlaying(false)
    setFocusArea(null)
    setSpeakerPick(null)
    setBubbleEditing(false)
    setCaptionEditing(false)
    clearPreview()
    if (clip) setShowYoutube(false)
    goTo(clip?.start_ms ?? 0)
  }

  function activate(next: Project) {
    activeRef.current = next.id
    sourceRef.current = next.source?.id
    snapshotTime.current = next.updated
    setProject(next)
    setJobs([])
    window.localStorage.setItem('clipper-project', next.id)
    choose(next.clips[0] ?? null)
    setShowYoutube(Boolean(next.youtube_id && !next.source))
  }

  function applySnapshot(next: Project) {
    if (activeRef.current !== next.id || next.updated < snapshotTime.current) return false
    const sourceChanged = sourceRef.current !== next.source?.id
    sourceRef.current = next.source?.id
    snapshotTime.current = next.updated
    setProject(next)
    if (sourceChanged) {
      choose(next.clips[0] ?? null)
      setShowYoutube(Boolean(next.youtube_id && !next.source))
    }
    return true
  }

  function showModal(next: Modal) { setNotice(null); setModal(next) }

  async function saveDraft(includeStarter = false): Promise<Clip | null> {
    const current = draft ?? (includeStarter ? starter : null)
    if (!project || !current) return null
    if (current.id !== null && !dirty) return current
    let saved: Clip
    if (current.id === null) {
      const { id: _id, ...input } = current
      saved = await api.addClip(project.id, input)
    } else {
      saved = await api.saveClip(project.id, current)
    }
    setProject((value) => value && { ...value, clips: current.id === null
      ? [...value.clips.filter((clip) => clip.id !== saved.id), saved]
      : value.clips.map((clip) => clip.id === saved.id ? saved : clip) })
    setDraft(saved)
    setDirty(false)
    return saved
  }

  function updateDraft(next: EditableClip) {
    if (busyRef.current) return
    applyDraft(next)
  }

  function applyDraft(next: EditableClip) {
    setDraft(next)
    setDirty(true)
    setShowYoutube(false)
    if (next.composition.mode !== 'split') setFocusArea(null)
    if (!next.speaker?.enabled) {
      setSpeakerPick(null)
      setBubbleEditing(false)
    } else if (next.speaker.locked_person != null && next.speaker.locked_person !== editableClip?.speaker?.locked_person &&
               (time < next.start_ms || time >= next.end_ms)) {
      seekEditor(next.start_ms)
    }
    clearPreview()
    if (next.composition.mode === 'split' && (time < next.start_ms || time >= next.end_ms)) goTo(next.start_ms)
  }

  function seekEditor(value: number) {
    setPlaying(false)
    setFocusArea(null)
    setShowYoutube(false)
    setShowRender(false)
    goTo(value)
  }

  function chooseTemplate(template: Template) {
    if (!project || !editableClip) return
    void perform(async () => {
      const next = applyClipTemplate(editableClip, template)
      if (!next.tracks.original?.length && project.analysis) {
        const cues = await api.shortCaptions(project.id, next, template === 'ranking')
        if (cues.length) next.tracks = { ...next.tracks, original: cues }
      }
      setSpeakerPick(null)
      setBubbleEditing(false)
      applyDraft(next)
    })
  }

  function fillShortCaptions(words = false) {
    if (!project || !editableClip) return
    if (editableClip.tracks.original?.length && !window.confirm(words
      ? 'Ganti caption asli dengan kata-kata dari transkrip?'
      : 'Ganti caption asli dengan teks pendek dari transkrip?')) return
    void perform(async () => {
      const cues = await api.shortCaptions(project.id, editableClip, words)
      if (cues.length) applyDraft({ ...editableClip, track: 'original', tracks: { ...editableClip.tracks, original: cues } })
      else notify('Tidak ada ucapan yang terbaca pada rentang ini.')
    })
  }

  function transcribeClip() {
    if (!project || !editableClip || candidate) return
    const detected = project.analysis?.language
    const captionLanguage = language === 'auto' && (detected === 'id' || detected === 'en') ? detected : language
    void perform(async () => {
      const saved = await saveDraft(true)
      if (saved) trackJob(await api.transcribeClip(project.id, saved.id, captionModel, captionLanguage))
    })
  }

  function useCaptionResult() {
    if (!editableClip || !captionJob?.result?.cue_count) return
    void perform(async () => {
      const cues = await api.captionResult(captionJob.id)
      if (cues.length) applyDraft({ ...editableClip, track: 'original', tracks: { ...editableClip.tracks, original: cues } })
    })
  }

  function markSpeaker(person: number, adjust = false) {
    if (!source?.url || !editableClip?.speaker?.enabled || busyRef.current) return
    const position = time === editableClip.end_ms ? Math.max(editableClip.start_ms, editableClip.end_ms - 60)
      : time < editableClip.start_ms || time > editableClip.end_ms ? editableClip.start_ms : time
    seekEditor(position)
    setBubbleEditing(false)
    setCaptionEditing(false)
    setSpeakerPick({ person, adjust })
  }

  function saveSpeakerPoint(point: SpeakerLocation) {
    if (speakerPick === null || !editableClip?.speaker?.enabled || busyRef.current) return
    const { person, adjust } = speakerPick
    const people = [...editableClip.speaker.people]
    if (person > people.length || person >= MAX_SPEAKERS) { setSpeakerPick(null); return }
    const previous = people[person]
    const at = Math.min(editableClip.end_ms - 1, Math.max(editableClip.start_ms, time))
    if (adjust && previous) {
      const adjustments = (previous.adjustments ?? []).filter((item) => item.at_ms !== at)
      if (adjustments.length >= 32) return
      adjustments.push({ at_ms: at, point })
      people[person] = { ...previous, tracking: [], adjustments: adjustments.sort((a, b) => a.at_ms - b.at_ms) }
    } else {
      people[person] = { ...previous, ...point, frame_ms: at, tracking: [] }
    }
    updateDraft({ ...editableClip, speaker: { ...editableClip.speaker, people } })
    setSpeakerPick(null)
  }

  function editBubble(value: boolean) {
    if (busyRef.current || !editableClip?.speaker?.enabled) return
    if (value) {
      setSpeakerPick(null)
      setCaptionEditing(false)
      seekEditor(time < editableClip.start_ms || time >= editableClip.end_ms ? editableClip.start_ms : time)
    }
    setBubbleEditing(value)
  }

  function changeBubble(bubble: SpeakerBubble) {
    if (editableClip?.speaker?.enabled) updateDraft({ ...editableClip, speaker: { ...editableClip.speaker, bubble } })
  }

  function editCaptionPlacement(value: boolean) {
    if (busyRef.current || !editableClip || candidate) return
    if (value) {
      const cues = editableClip.tracks[editableClip.track] ?? []
      const within = cues.filter((cue) => cue.start_ms < editableClip.end_ms && cue.end_ms > editableClip.start_ms && cue.text.trim())
      const current = within.some((cue) => cue.start_ms <= time && time < cue.end_ms)
      if (!within.length) return
      const position = current && time >= editableClip.start_ms && time < editableClip.end_ms ? time
        : Math.max(editableClip.start_ms, within[0].start_ms)
      setSpeakerPick(null)
      setBubbleEditing(false)
      seekEditor(position)
    }
    setCaptionEditing(value)
  }

  function changeCaptionPlacement(placement: CaptionPlacement) {
    if (editableClip && !candidate) updateDraft({ ...editableClip, style: { ...editableClip.style, placement } })
  }

  function detectSpeakers(person?: number) {
    if (!project || !editableClip?.speaker?.enabled) return
    if (person === undefined && editableClip.speaker.cuts.length && !window.confirm('Ganti titik sorotan dengan hasil deteksi baru?')) return
    void perform(async () => {
      setSpeakerPick(null)
      setBubbleEditing(false)
      const clip = await saveDraft(true)
      if (clip) trackJob(await api.detectSpeakers(project.id, clip.id, person))
    })
  }

  function openFocus(area: SplitArea | null) {
    if (!area) { setFocusArea(null); return }
    if (!editableClip || !source || busyRef.current) return
    const panel = splitPanel(composition, area, editableClip.start_ms, Boolean(project?.camera || project?.camera_missing))
    const asset = panel.source === 'project' ? source : panelAsset(panel, project?.camera ?? null, project?.split_assets ?? [])
    if (!asset?.url) return
    const offset = panel.source === 'project' ? 0 : editableClip.start_ms + panel.offset_ms
    const start = Math.max(editableClip.start_ms, offset)
    const end = Math.min(editableClip.end_ms, offset + asset.duration_ms)
    if (start >= end) {
      notify('Video area ini berada di luar batas klip. Sesuaikan offset-nya di Layout.', true)
      return
    }
    setPlaying(false)
    setSpeakerPick(null)
    setBubbleEditing(false)
    setCaptionEditing(false)
    if (time < start || time >= end) goTo(start)
    setFocusArea(area)
  }

  function changeFocus(area: SplitArea, focus_x: number, focus_y: number) {
    if (!editableClip) return
    const panel = splitPanel(composition, area, editableClip.start_ms, Boolean(project?.camera || project?.camera_missing))
    updateDraft({ ...editableClip, composition: { ...composition, [`split_${area}`]: { ...panel, focus_x, focus_y } } })
  }

  function uploadSplit(area: SplitArea, file: File) {
    if (!project || !source || !editableClip) return
    void perform(async () => {
      setUploadProgress(0)
      const next = await uploadMedia(project.id, 'split', file, setUploadProgress)
      if (!next.asset_id) throw new Error('Jalankan ulang Clipper untuk mengaktifkan unggahan area Split.')
      if (applySnapshot(next.project) && next.project.source?.id === source.id) {
        applyDraft({ ...editableClip, composition: { ...editableClip.composition, [`split_${area}`]: newSplitPanel(next.asset_id) } })
        notify(`${SPLIT_LABEL[area]} memakai video yang baru diunggah.`)
      }
    })
  }

  function trackJob(job: Job) { setJobs((list) => [job, ...list.filter((item) => item.id !== job.id)]) }

  async function uploadTo(id: string, role: 'source' | 'camera', file: File, previousAssetId?: string) {
    setUploadProgress(0)
    const next = await uploadMedia(id, role, file, setUploadProgress, role === 'source' ? { model, language } : undefined, previousAssetId)
    if (applySnapshot(next.project) && role === 'source') setShowYoutube(false)
    if (next.job) trackJob(next.job)
    notify(role === 'source' ? 'File sumber tersimpan.' : 'File webcam tersimpan.')
  }

  function changeFile(file: File) {
    if (!project) return
    void perform(async () => {
      await saveDraft()
      await uploadTo(project.id, 'source', file, source?.id)
    })
  }

  function detachFile() {
    if (!project || !source) return
    void perform(async () => {
      await saveDraft()
      const next = await api.detachSource(project.id, source.id)
      if (applySnapshot(next)) setShowYoutube(Boolean(next.youtube_id))
      notify('File dihapus dari proyek.')
    })
  }

  function restoreFile(assetId: string) {
    if (!project) return
    void perform(async () => {
      await saveDraft()
      const next = await api.restoreSource(project.id, assetId, source?.id ?? null)
      if (applySnapshot(next)) setShowYoutube(false)
      notify('File sebelumnya dibuka kembali.')
    })
  }

  function create(title: string, media: ImportSource) {
    void perform(async () => {
      await saveDraft()
      const next = await api.create(title, media.method === 'youtube' ? media.url : null, media.method === 'remote' ? media.selection : undefined)
      activate(next)
      setModal(media.method === 'remote' ? 'jobs' : null)
      if (media.method === 'file') await uploadTo(next.id, 'source', media.file)
    })
  }

  function open(id: string) {
    void perform(async () => {
      await saveDraft()
      activate(await api.project(id))
      setModal(null)
    })
  }

  function goHome() {
    void perform(async () => {
      await saveDraft()
      activeRef.current = undefined
      window.localStorage.removeItem('clipper-project')
      setProject(null)
      setJobs([])
      choose(null)
      setModal(null)
    })
  }

  function openImportedClip(clipId: string) {
    if (!projectId) return
    void perform(async () => {
      await saveDraft()
      const value = await api.project(projectId)
      const clip = value.clips.find((item) => item.id === clipId)
      if (!clip) throw new Error('Klip tidak ada pada file aktif. Cek File sebelumnya untuk membuka sumber lain.')
      setProject(value)
      choose(clip)
      setModal(null)
    })
  }

  function openProjects() {
    showModal('projects')
    void api.projects().then(setProjects).catch((error: Error) => notify(error.message, true))
  }

  function openStorage() {
    showModal('storage')
    void api.storage().then(setStorage).catch((error: Error) => notify(error.message, true))
  }

  function addClip(range: Range, title: string, autoCaption = false) {
    if (!project) return
    void perform(async () => {
      await saveDraft()
      const cues = autoCaption && project.analysis ? await api.shortCaptions(project.id, range) : []
      const clip = await api.addClip(project.id, { ...range, title, composition: DEFAULT_COMPOSITION,
        tracks: cues.length ? { original: cues } : {}, track: 'original', style: DEFAULT_STYLE })
      setProject((value) => value && { ...value, clips: [...value.clips, clip] })
      choose(clip)
    })
  }

  function manualClip() {
    if (!project || !source) return
    if (draft?.id === null) {
      void perform(async () => { choose(await saveDraft(true)) })
      return
    }
    const start = Math.min(time, Math.max(0, source.duration_ms - 1000))
    addClip({ start_ms: start, end_ms: Math.min(source.duration_ms, start + 30000) }, `Klip ${project.clips.length + 1}`)
  }

  function moveClip(index: number, delta: number) {
    if (!project) return
    void perform(async () => {
      await saveDraft()
      const next = [...project.clips]
      const target = index + delta
      if (!next[target]) return
      const clip = next[index]
      next[index] = next[target]
      next[target] = clip
      await api.order(project.id, next.map((clip) => clip.id))
      setProject(await api.project(project.id))
    })
  }

  function removeClip(clip: Clip) {
    if (!project || !window.confirm(`Hapus klip “${clip.title}” dari proyek?`)) return
    void perform(async () => {
      if (draft?.id !== clip.id) await saveDraft()
      await api.removeClip(project.id, clip.id)
      const next = await api.project(project.id)
      setProject(next)
      if (draft?.id === clip.id) choose(next.clips[0] ?? null)
    })
  }

  function play() {
    setShowYoutube(false)
    setShowRender(false)
    setFocusArea(null)
    setSpeakerPick(null)
    setBubbleEditing(false)
    setCaptionEditing(false)
    if (playing) { setPlaying(false); return }
    if (frame && (time < frame.start_ms || time >= frame.end_ms)) goTo(frame.start_ms)
    else if (source && time >= source.duration_ms) goTo(0)
    setPlaying(true)
  }

  function renderPreview() {
    if (!project || !editableClip || candidate) return
    void perform(async () => {
      const saved = await saveDraft(true)
      if (!saved) return
      setShowYoutube(false)
      const job = await api.render(project.id, 'preview', { clip_ids: [saved.id], resolution: 720, burn: true, srt: false })
      trackJob(job)
      setPreviewId(job.id)
      if (!isActive(job)) { setPlaying(false); setShowRender(true) }
    })
  }

  function openExport() {
    void perform(async () => {
      await saveDraft(true)
      setModal('export')
    })
  }

  function exportClips(options: RenderOptions) {
    if (!project) return
    void perform(async () => {
      await saveDraft()
      trackJob(await api.render(project.id, 'export', options))
      setModal('jobs')
    })
  }

  return <DialogNotice.Provider value={notice}>
    <header className="topbar">
      <div className="brand-group">
        <div className="brand"><span className="brand-icon"><Scissors size={20} strokeWidth={2.5} /></span><span>Clipper<span className="brand-dot">.</span></span></div>
        {project && <>
          <span className="topbar-rule" />
          <button type="button" className="button button-secondary compact home-button" onClick={goHome} disabled={busy} aria-label="Beranda" title="Kembali ke Beranda">
            <House size={16} /><span>Beranda</span>
          </button>
          <button type="button" className="project-switch" onClick={openProjects} title="Buka daftar proyek"><span>{project.title}</span><ChevronDown size={15} /></button>
        </>}
      </div>
      <div className="topbar-actions">
        <span className={`local-status ${online ? 'online' : ''}`} title={online ? 'Terhubung ke laptop host' : 'Host belum tersambung'}><i /> {online ? 'Lokal' : 'Terputus'}</span>
        <button className="icon-button top-icon" type="button" title="Penyimpanan lokal" aria-label="Penyimpanan lokal" onClick={openStorage}><HardDrive size={18} /></button>
        {project && <>
          <button className="button button-secondary history-button" type="button" title="Pekerjaan & ekspor" onClick={() => showModal('jobs')}><History size={17} /><span>Riwayat</span></button>
          <button className="button button-primary export-button" type="button" disabled={(!hasClips && !editableClip) || !source || busy} onClick={openExport}><Download size={17} /> Ekspor</button>
        </>}
      </div>
    </header>
    {!project ? <Home busy={busy} onImport={() => showModal('import')} onOpen={open} /> : <main className="workspace">
      <div className="workspace-heading"><h1>Studio klip</h1><span>{project.youtube_id ? 'Sumber YouTube' : 'Ruang kerja lokal'}</span></div>
      <div className="editor-grid">
        <MediaPanel key={`media-${projectId ?? 'empty'}`} project={project} clipId={draft?.id ?? undefined} candidate={candidate} model={model} language={language} models={models} sourcePicker={sourcePicker}
          busy={busy || importingRemote} importingRemote={importingRemote} youtubeJob={youtubeJob} analysisJob={analysisJob}
          rankingJobs={{ funny: rankingJob('funny'), random: rankingJob('random') }} onModel={setModel} onLanguage={setLanguage}
          onImport={() => showModal('import')} onUpload={changeFile}
          onReuseSource={(reuse) => source && void perform(async () => { setProject(await api.reuseYoutubeSource(project.id, source.id, reuse)) })}
          onDetachSource={detachFile} onRestoreSource={restoreFile}
          onAnalyze={() => project && void perform(async () => { trackJob(await api.analyze(project.id, model, language)) })}
          onRank={(mode) => project && void perform(async () => {
            await saveDraft()
            trackJob(await api.rank(project.id, mode, model, language))
            setModal('jobs')
          })}
          onManual={manualClip} onSelect={(clip) => void perform(async () => {
            const saved = await saveDraft()
            choose(saved?.id === clip.id ? saved : clip)
          })}
          onCandidate={(item) => void perform(async () => { await saveDraft(); choose(null); setShowYoutube(false); setCandidate(item); goTo(item.start_ms); if (source?.url) setPlaying(true) })}
          onAddCandidate={(item, index) => addClip({ start_ms: item.start_ms, end_ms: item.end_ms }, `Highlight ${index + 1}`, true)}
          onReorder={moveClip} onDelete={removeClip} />
        <Monitor source={source} youtubeId={project.youtube_id} showYoutube={showYoutube}
          setShowYoutube={(value) => { setPlaying(false); setFocusArea(null); setSpeakerPick(null); setBubbleEditing(false); setCaptionEditing(false); setShowRender(false); setShowYoutube(value) }}
          camera={project.camera} cameraMissing={project.camera_missing} splitAssets={project.split_assets} frame={frame}
          composition={composition} style={editableClip?.style ?? DEFAULT_STYLE}
          focusArea={focusArea} onFocusArea={openFocus} onFocusChange={changeFocus} canFocus={!!editableClip && !busy}
          speaker={editableClip?.speaker} speakerPick={speakerPick?.person ?? null} speakerAdjusting={speakerPick?.adjust ?? false} onSpeakerPoint={saveSpeakerPoint}
          bubbleEditing={bubbleEditing} canEditBubble={!!editableClip && !busy && !(speakerJob && isActive(speakerJob))}
          onBubbleEditing={editBubble} onBubbleChange={changeBubble}
          onCloseSpeakerPick={() => setSpeakerPick(null)} watermark={editableClip?.watermark}
          ranking={editableClip?.ranking}
          captions={editableClip?.tracks[editableClip.track] ?? []} time={time} seek={seek} playing={playing}
          captionEditing={captionEditing} canEditCaption={!!editableClip && !candidate && !busy && !(speakerJob && isActive(speakerJob))}
          onCaptionEditing={editCaptionPlacement} onCaptionPlacement={changeCaptionPlacement}
          onTime={setTime} onStop={() => setPlaying(false)} canImport={!busy && !importingRemote} onImport={() => {
            if (project?.needs_source) sourcePicker.current?.click()
            else showModal('import')
          }}
          onRender={renderPreview} canRender={!!editableClip && !candidate && !!source && !busy} rendering={!!renderedJob && isActive(renderedJob)}
          onError={(message) => notify(message, true)} rendered={rendered} showRender={showRender}
          setShowRender={(value) => { setPlaying(false); setSpeakerPick(null); setBubbleEditing(false); setCaptionEditing(false); setShowRender(value) }}
          emptyLabel={importingRemote ? 'Potongan dari link sedang disiapkan. Lihat progres di Riwayat.' : source ? 'Proxy pemutaran sedang disiapkan.' : project?.needs_source ? 'Pasangkan file sumber untuk melihat video.' : 'Impor video untuk mulai memilih dan menyunting klip.'} />
        <Inspector key={`inspector-${projectId ?? 'empty'}`} project={project} clip={editableClip} time={time} dirty={dirty} busy={busy}
          captionJob={captionJob} captionModel={captionModel} onTranscribeClip={transcribeClip} onUseCaptionResult={useCaptionResult}
          templates={{ canMark: !!source?.url, hasTranscript: !!project.analysis, speakerJob, onTemplate: chooseTemplate,
            onShortCaptions: () => fillShortCaptions(), onWordCaptions: () => fillShortCaptions(true),
            onMark: markSpeaker, onDetect: detectSpeakers, onSeek: seekEditor }}
          onChange={updateDraft} onSave={() => void perform(async () => { await saveDraft(); notify('Perubahan tersimpan.') })}
          onCamera={(file) => project && void perform(() => uploadTo(project.id, 'camera', file))}
          onSplitUpload={uploadSplit}
          onAutoCaption={() => editableClip && void perform(async () => {
            if (editableClip.tracks.original?.length && !window.confirm('Ganti caption asli dengan teks dari transkrip?')) return
            const saved = await saveDraft(true)
            if (!saved) return
            const cues = await api.captions(project.id, saved.id)
            if (!cues.length) { notify('Tidak ada ucapan pada rentang ini.'); return }
            setDraft({ ...saved, tracks: { ...saved.tracks, original: cues } }); setDirty(true); clearPreview()
          })}
          onTranslate={(from, to, replace) => editableClip && void perform(async () => {
            if (replace && !window.confirm('Ganti caption terjemahan pada track ini?')) return
            const saved = await saveDraft(true)
            if (saved) trackJob(await api.translate(project.id, saved.id, from, to, replace))
          })} />
        <Timeline duration={duration} range={frame} time={time} playing={playing} canEdit={!!editableClip && !candidate} canPlay={!!source?.url}
          onSeek={seekEditor} onPlay={play}
          onRange={(range) => { if (editableClip) updateDraft({ ...editableClip, ...range }) }} />
      </div>
      <footer className="workspace-footer">
        {uploadProgress !== null ? <span><Activity size={15} /> Mengunggah media · {Math.round(uploadProgress * 100)}%</span>
          : visibleJob ? <button className="text-button" type="button" onClick={() => showModal('jobs')}><Activity size={15} /> {JOB_LABELS[visibleJob.kind]} · {visibleJob.stage}{visibleJob.progress !== null ? ` · ${Math.floor(visibleJob.progress * 100)}%` : ''}</button>
            : <span><HardDrive size={14} /> Pemrosesan di laptop</span>}
        {dirty && <span className="warning-text">Perubahan belum disimpan</span>}
      </footer>
    </main>}
    {notice && !modal && <div className={`toast ${notice.error ? 'toast-error' : ''}`} role={notice.error ? 'alert' : 'status'}>
      {notice.error && <CircleAlert size={19} />}<span>{notice.message}</span><button type="button" className="icon-button" aria-label="Tutup pesan" onClick={() => setNotice(null)}><X size={17} /></button>
    </div>}
    {modal === 'import' && <ImportDialog busy={busy} onClose={() => showModal(null)} onCreate={create} />}
    {modal === 'projects' && <ProjectsDialog projects={projects} active={projectId} onClose={() => showModal(null)} onSelect={open} onNew={() => showModal('import')} />}
    {modal === 'jobs' && <JobsDialog jobs={jobs} onClose={() => showModal(null)} onOpenClip={openImportedClip}
      onJob={(id, action) => void perform(async () => { trackJob(await api.job(id, action)) })} />}
    {modal === 'export' && project && <ExportDialog clips={project.clips}
      current={draft?.id ?? undefined} busy={busy} onClose={() => showModal(null)} onExport={exportClips} />}
    {modal === 'storage' && <StorageDialog storage={storage} busy={busy} onClose={() => showModal(null)} onClean={() => void perform(async () => {
      const result = await api.clean(); setStorage(await api.storage()); clearPreview(); notify(`${result.removed} preview dibersihkan.`)
    })} />}
  </DialogNotice.Provider>
}
