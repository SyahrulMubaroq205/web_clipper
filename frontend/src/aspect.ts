export const ASPECT_LABELS = {
  '9:16': 'Vertikal',
  '16:9': 'Horizontal',
  '1:1': 'Persegi',
  '4:5': 'Potret',
} as const

export type AspectRatio = keyof typeof ASPECT_LABELS
export const DEFAULT_ASPECT: AspectRatio = '9:16'

export function frameDimensions(aspect: AspectRatio, shortEdge: number) {
  const [width, height] = aspect.split(':').map(Number)
  const factor = Math.floor(shortEdge / Math.min(width, height) / 2) * 2
  return { width: width * factor, height: height * factor }
}

export function pipYLimit(aspect: AspectRatio, pipWidth: number) {
  const [width, height] = aspect.split(':').map(Number)
  return 1 - pipWidth * width / height * 9 / 16
}
