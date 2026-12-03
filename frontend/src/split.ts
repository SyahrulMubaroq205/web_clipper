import type { Asset, Composition, SplitPanel } from './types'

export type SplitArea = 'top' | 'bottom'
export const SPLIT_LABEL = { top: 'Area atas', bottom: 'Area bawah' } as const

export function newSplitPanel(source = 'project', offset_ms = 0): SplitPanel {
  return { source, offset_ms, zoom: 1, focus_x: 0.5, focus_y: 0.5 }
}

export function splitPanel(composition: Composition, area: SplitArea, clipStart: number, hasCamera: boolean): SplitPanel {
  const selected = composition[`split_${area}`]
  if (selected) return selected
  if (area === 'top' && hasCamera) return newSplitPanel('camera', composition.offset_ms - clipStart)
  return newSplitPanel()
}

export function panelAsset(panel: SplitPanel, camera: Asset | null, assets: Asset[]) {
  return panel.source === 'camera' ? camera : assets.find((asset) => asset.id === panel.source)
}
