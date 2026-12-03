import { AudioLines, Clapperboard, Crosshair, Gamepad2, ListOrdered, Trash2 } from 'lucide-react'
import { clock } from './api'
import { DEFAULT_RANKING_TITLE, EMPTY_SPEAKER, MAX_SPEAKERS, type Template } from './templates'
import { activeSpeaker, DEFAULT_BUBBLE, BUBBLE_MIN, BUBBLE_MAX } from './speaker'
import { isActive, type EditableClip, type Job, type RankingStyle, type SpeakerStyle, type Watermark } from './types'

const presets = [
  { id: 'podcast', name: 'Podcast', detail: 'Rekaman lebar dan lingkaran pembicara', icon: AudioLines },
  { id: 'gameplay', name: 'Gameplay', detail: 'Kamera di atas, permainan di bawah', icon: Gamepad2 },
  { id: 'highlight', name: 'Highlight', detail: 'Crop vertikal dengan teks besar', icon: Clapperboard },
  { id: 'ranking', name: 'Ranking Top 5', detail: 'Judul, daftar nomor, dan caption per kata', icon: ListOrdered },
] as const

interface Props {
  clip: EditableClip | null
  time: number
  canMark: boolean
  hasTranscript: boolean
  speakerJob?: Job
  onChange: (clip: EditableClip) => void
  onTemplate: (template: Template) => void
  onShortCaptions: () => void
  onWordCaptions: () => void
  onMark: (person: number, adjust?: boolean) => void
  onDetect: (person?: number) => void
  onSeek: (time: number) => void
}

export function TemplatesPanel({ clip, time, canMark, hasTranscript, speakerJob, onChange, onTemplate, onShortCaptions, onWordCaptions, onMark, onDetect, onSeek }: Props) {
  if (!clip) return <p className="help">Pilih klip untuk memakai template, menambah watermark, atau menyorot pembicara.</p>
  const speaker = clip.speaker ?? EMPTY_SPEAKER
  const bubble = speaker.bubble ?? DEFAULT_BUBBLE
  const locked = speaker.locked_person ?? null
  const targetIndex = activeSpeaker(speaker, time) ?? (speaker.people.length === 1 ? 0 : -1)
  const target = speaker.people[targetIndex]
  const watermark = clip.watermark ?? { text: '', position: 'top-right' }
  const inClip = clip.start_ms <= time && time < clip.end_ms
  const detecting = !!speakerJob && isActive(speakerJob)
  const setSpeaker = (patch: Partial<SpeakerStyle>) => onChange({ ...clip, speaker: { ...speaker, ...patch } })
  const setWatermark = (patch: Partial<Watermark>) => onChange({ ...clip, watermark: { ...watermark, ...patch } })
  const setRanking = (patch: Partial<RankingStyle>) => {
    if (clip.ranking) onChange({ ...clip, ranking: { ...clip.ranking, ...patch } })
  }

  function setTurn(person: number | null) {
    if (!inClip) return
    const cuts = speaker.cuts.filter((cut) => cut.at_ms !== time)
    if (cuts.length === 600) return
    cuts.push({ at_ms: time, person })
    setSpeaker({ cuts: cuts.sort((a, b) => a.at_ms - b.at_ms) })
  }

  return <>
    <div className="preset-list" aria-label="Template editan">
      {presets.map(({ id, name, detail, icon: Icon }) => <button key={id} type="button" className="preset-card" onClick={() => onTemplate(id)}>
        <span className="preset-icon"><Icon size={18} /></span>
        <span><strong>{name}</strong><small>{detail}</small></span>
      </button>)}
    </div>
    {clip.ranking && <>
      <label className="field"><span>Judul ranking</span>
        <input value={clip.ranking.title} maxLength={68} onChange={(event) => setRanking({ title: event.currentTarget.value })}
          onBlur={(event) => { if (!event.currentTarget.value.trim()) setRanking({ title: DEFAULT_RANKING_TITLE }) }} />
      </label>
      <div className="field-pair">
        <label className="field"><span>Nomor momen</span>
          <select value={clip.ranking.rank} onChange={(event) => setRanking({ rank: Number(event.currentTarget.value) })}>
            {Array.from({ length: clip.ranking.total ?? 5 }, (_, index) => index + 1).map((rank) => <option key={rank} value={rank}>{rank}</option>)}
          </select>
        </label>
        <label className="field"><span>Nama momen</span>
          <input value={clip.ranking.label} maxLength={40} onChange={(event) => setRanking({ label: event.currentTarget.value })} />
        </label>
      </div>
    </>}
    <button type="button" className="button button-secondary compact full" disabled={!hasTranscript}
      onClick={clip.ranking ? onWordCaptions : onShortCaptions}>{clip.ranking ? 'Isi caption per kata' : 'Isi teks otomatis'}</button>
    {!hasTranscript && <p className="help">Klik Proses Video untuk membuat transkrip.</p>}
    <div className="section-label section-divider">Watermark</div>
    <label className="field"><span>Nama atau @akun</span>
      <input value={watermark.text} maxLength={40} placeholder="@namaakun" onChange={(event) => setWatermark({ text: event.currentTarget.value })} />
    </label>
    <label className="field"><span>Posisi watermark</span>
      <select value={watermark.position} onChange={(event) => setWatermark({ position: event.currentTarget.value as Watermark['position'] })}>
        <option value="top-right">Kanan atas</option><option value="top-left">Kiri atas</option>
      </select>
    </label>
    <div className="section-label section-divider">Pembicara</div>
    <label className="check"><input type="checkbox" checked={clip.speaker?.enabled ?? false} disabled={detecting}
      onChange={(event) => setSpeaker({ enabled: event.currentTarget.checked })} /> Tampilkan sorotan pembicara</label>
    {clip.speaker?.enabled && <>
      <p className="help">Untuk rekaman kamera tetap, tandai posisi mulut tiap orang pada satu frame.</p>
      {speaker.people.length > 0 && <label className="field"><span>Pembicara yang disorot</span>
        <select value={locked ?? ''} disabled={detecting}
          onChange={(event) => setSpeaker({ locked_person: event.currentTarget.value === '' ? null : Number(event.currentTarget.value) })}>
          <option value="">Ikuti titik sorotan di timeline</option>
          {speaker.people.map((_, index) => <option value={index} key={index}>Kunci Orang {index + 1}</option>)}
        </select>
      </label>}
      <div className="speaker-people">
        {speaker.people.map((_, index) => <div className="speaker-row" key={index}>
          <button className="button button-secondary compact" type="button" disabled={!canMark || detecting}
            onClick={() => onMark(index)}><Crosshair size={14} /> Orang {index + 1}</button>
          {locked === null && <button className="button button-quiet compact" type="button" disabled={!inClip || detecting}
            onClick={() => setTurn(index)}>Sorot di sini</button>}
          <button className="icon-button" type="button" aria-label={`Hapus orang ${index + 1}`} disabled={detecting}
            onClick={() => setSpeaker({ people: speaker.people.filter((_, person) => person !== index),
              locked_person: locked === index ? null : locked !== null && locked > index ? locked - 1 : locked,
              cuts: speaker.cuts.map((cut) => ({ ...cut, person: cut.person === index ? null
                : cut.person !== null && cut.person > index ? cut.person - 1 : cut.person })) })}><Trash2 size={14} /></button>
        </div>)}
        {speaker.people.length < MAX_SPEAKERS && <button className="button button-secondary compact full" type="button" disabled={!canMark || detecting}
          onClick={() => onMark(speaker.people.length)}><Crosshair size={14} /> Tandai orang {speaker.people.length + 1}</button>}
      </div>
      {speaker.people.length > 0 && <>
        <label className="slider-field"><span>Ukuran lingkaran <span className="slider-value">{Math.round(bubble.size * 100)}%</span></span>
          <input type="range" min={BUBBLE_MIN * 100} max={BUBBLE_MAX * 100} step={1} value={Math.round(bubble.size * 100)} disabled={detecting}
            onChange={(event) => setSpeaker({ bubble: { ...bubble, size: event.currentTarget.valueAsNumber / 100 } })} /></label>
        {(bubble.x != null || bubble.y != null) && <button type="button" className="button button-quiet compact" disabled={detecting}
          onClick={() => setSpeaker({ bubble: { ...bubble, x: null, y: null } })}>Kembalikan posisi otomatis</button>}
        <label className="slider-field"><span>Cakupan wajah <span className="slider-value">{Math.round(speaker.size * 100)}%</span></span>
          <input type="range" min={10} max={48} step={1} value={Math.round(speaker.size * 100)} disabled={detecting}
            onChange={(event) => setSpeaker({ size: event.currentTarget.valueAsNumber / 100 })} /></label>
      </>}
      {target && <>
        <div className="section-label">Posisi wajah Orang {targetIndex + 1}</div>
        <div className="speaker-row">
          <button className="button button-secondary compact" type="button" disabled={!canMark || detecting || (target.adjustments?.length ?? 0) >= 32}
            onClick={() => onMark(targetIndex, true)}>Atur posisi wajah di sini</button>
          <button className="button button-analysis compact" type="button" disabled={detecting} onClick={() => onDetect(targetIndex)}>Ikuti gerak wajah</button>
        </div>
        {!!target.tracking?.length && <button className="button button-quiet compact" type="button" disabled={detecting}
          onClick={() => setSpeaker({ people: speaker.people.map((person, index) => index === targetIndex ? { ...person, tracking: [] } : person) })}>Pakai posisi manual</button>}
        {!!target.adjustments?.length && <details className="details"><summary>Posisi wajah ({target.adjustments.length})</summary>
          <div className="details-content speaker-cuts">
            {target.adjustments.map((key) => <div className="speaker-row" key={key.at_ms}>
              <button className="button button-quiet compact" type="button" onClick={() => onSeek(key.at_ms)}>{clock(key.at_ms)}</button>
              <button className="icon-button" type="button" aria-label={`Hapus posisi wajah pada ${clock(key.at_ms)}`} disabled={detecting}
                onClick={() => setSpeaker({ people: speaker.people.map((person, index) => index === targetIndex ? {
                  ...person, tracking: [], adjustments: target.adjustments?.filter((item) => item.at_ms !== key.at_ms),
                } : person) })}><Trash2 size={14} /></button>
            </div>)}
          </div>
        </details>}
      </>}
      {locked === null && <button className="button button-analysis compact full" type="button" disabled={speaker.people.length < 2 || detecting} onClick={() => onDetect()}>
        <AudioLines size={15} />{detecting ? 'Memproses…' : speaker.cuts.length ? 'Deteksi ulang pembicara' : 'Deteksi pembicara'}
      </button>}
      {speakerJob && <p className={`help ${speakerJob.error ? 'warning-text' : ''}`} role={speakerJob.error ? 'alert' : undefined}>
        {speakerJob.error ?? speakerJob.result?.message ?? speakerJob.stage}
      </p>}
      {!!speaker.people.length && locked === null && <button className="button button-quiet compact full" type="button" disabled={!inClip || detecting}
        onClick={() => setTurn(null)}>Akhiri sorotan di sini</button>}
      {speaker.cuts.length > 0 && locked === null && <details className="details"><summary>Titik sorotan ({speaker.cuts.length})</summary>
        <div className="details-content speaker-cuts">
          {speaker.cuts.map((cut) => <div className="speaker-row" key={cut.at_ms}>
            <button className="button button-quiet compact" type="button" onClick={() => onSeek(cut.at_ms)}>
              {clock(cut.at_ms)} · {cut.person === null ? 'Tanpa sorotan' : `Orang ${cut.person + 1}`}
            </button>
            <button className="icon-button" type="button" aria-label={`Hapus titik pada ${clock(cut.at_ms)}`} disabled={detecting}
              onClick={() => setSpeaker({ cuts: speaker.cuts.filter((item) => item.at_ms !== cut.at_ms) })}><Trash2 size={14} /></button>
          </div>)}
        </div>
      </details>}
    </>}
  </>
}
