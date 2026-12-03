export function parseTimestamp(value: string): number | null {
  const text = value.trim()
  if (!/^(?:\d+:){0,2}\d+(?:\.\d{1,3})?$/.test(text)) return null
  const parts = text.split(':').map(Number)
  if (parts.slice(1).some((part) => part >= 60)) return null
  const millis = Math.round(parts.reduce((total, part) => total * 60 + part, 0) * 1000)
  return Number.isSafeInteger(millis) && millis <= 2 ** 31 - 1 ? millis : null
}
