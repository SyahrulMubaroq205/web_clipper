import type { RankingStyle } from './types'

export function RankingOverlay({ ranking, width, height }: { ranking: RankingStyle; width: number; height: number }) {
  const headingSize = 100 * Math.min(.078, height / width * .044)
  const numberSize = 100 * Math.min(.073, height / width * .041)
  const labelSize = 100 * Math.min(.041, height / width * .028, .74 / Math.max(1, .72 * [...ranking.label].length))
  return <div className="ranking-overlay" aria-label="Ranking">
    <div className="ranking-heading" style={{ fontSize: `${headingSize}cqw` }}>{ranking.title}</div>
    <ol className="ranking-list">
      {Array.from({ length: ranking.total ?? 5 }, (_, index) => index + 1).map((rank) => <li key={rank} className={ranking.rank === rank ? 'current' : ''} style={{ top: `${24.5 + 10.4 * (rank - 1)}%` }}>
        <span className="ranking-number" style={{ fontSize: `${numberSize}cqw` }}>{rank}.</span>
        {ranking.rank === rank && ranking.label && <span className="ranking-label" style={{ fontSize: `${labelSize}cqw` }}>{ranking.label}</span>}
      </li>)}
    </ol>
  </div>
}
