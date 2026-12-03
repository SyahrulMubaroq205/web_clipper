import { Clapperboard, FileVideo2, Plus, Youtube } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from './api'
import type { ProjectSummary } from './types'

type ProjectList = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; projects: ProjectSummary[] }

export function Home({ busy, onImport, onOpen }: { busy: boolean; onImport: () => void; onOpen: (id: string) => void }) {
  const [list, setList] = useState<ProjectList>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let alive = true
    void api.projects().then((projects) => {
      if (alive) setList({ status: 'ready', projects })
    }).catch((error: Error) => {
      if (alive) setList({ status: 'error', message: error.message })
    })
    return () => { alive = false }
  }, [attempt])

  return <main className="workspace home-workspace">
    <div className="workspace-heading home-heading">
      <h1>Beranda</h1>
      <button type="button" className="button button-primary" disabled={busy} onClick={onImport}><Plus size={17} /> Impor video</button>
    </div>
    <section className="panel" aria-labelledby="local-projects">
      <div className="panel-heading"><div className="heading-label"><Clapperboard size={17} /><h2 id="local-projects">Proyek lokal</h2></div></div>
      <div className="home-project-list">
        {list.status === 'loading' && <p className="help" role="status">Memuat proyek…</p>}
        {list.status === 'error' && <div className="home-project-error">
          <p className="help" role="alert">{list.message}</p>
          <button type="button" className="button button-secondary compact" onClick={() => {
            setList({ status: 'loading' }); setAttempt((value) => value + 1)
          }}>Muat ulang</button>
        </div>}
        {list.status === 'ready' && list.projects.length === 0 && <div className="empty-inset"><Clapperboard size={23} /><p>Belum ada proyek tersimpan.</p></div>}
        {list.status === 'ready' && list.projects.map((project) => <button type="button" className="project-item home-project" disabled={busy}
          key={project.id} onClick={() => onOpen(project.id)}>
          <span className="home-project-icon">{project.youtube_id ? <Youtube size={18} /> : <FileVideo2 size={18} />}</span>
          <strong>{project.title}</strong>
          <time dateTime={new Date(project.updated * 1000).toISOString()}>{new Date(project.updated * 1000).toLocaleDateString('id-ID', { dateStyle: 'medium' })}</time>
        </button>)}
      </div>
    </section>
  </main>
}
