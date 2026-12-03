import { Copy } from 'lucide-react'
import { useRef, useState } from 'react'
import { Field } from './Inspector'
import { parseTimestamp } from './time'

export function YoutubeMoment({ id }: { id: string }) {
  const [time, setTime] = useState('')
  const [status, setStatus] = useState('')
  const output = useRef<HTMLInputElement>(null)
  const millis = parseTimestamp(time)
  const link = millis === null ? '' : `https://www.youtube.com/watch?v=${id}&t=${Math.floor(millis / 1000)}s`

  async function copy() {
    if (!link) return
    try {
      await navigator.clipboard.writeText(link)
      setStatus('Link momen disalin.')
    } catch {
      output.current?.focus()
      output.current?.select()
      setStatus('Salin link yang terpilih.')
    }
  }

  return <div className="youtube-moment">
    <div className="youtube-moment-fields">
      <Field label="Mulai video pada"><input value={time} onChange={(event) => { setTime(event.target.value); setStatus('') }}
        placeholder="Mis. 01:20" aria-invalid={Boolean(time) && millis === null} /></Field>
      <button type="button" className="button button-secondary compact" disabled={!link} onClick={() => void copy()}>
        <Copy size={15} /> Salin link momen
      </button>
    </div>
    {time && millis === null && <p className="help warning-text">Isi detik atau waktu seperti 01:20.</p>}
    {link && <Field label="Link momen"><input ref={output} readOnly value={link} onFocus={(event) => event.currentTarget.select()} /></Field>}
    {status && <p className="help" role="status">{status}</p>}
  </div>
}
