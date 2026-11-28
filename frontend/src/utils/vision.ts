/**
 * Trame la plus proche du temps de lecture, avec recherche binaire.
 *
 * Même règle que le backend (`_nearest_frame`) : en cas d'égalité, la trame
 * antérieure est retenue. La timeline est triée par `t`.
 */
export function nearestFrame<T extends { t: number }>(
  frames: readonly T[],
  target: number,
): T | null {
  if (frames.length === 0) return null

  let low = 0
  let high = frames.length - 1
  while (low < high) {
    const mid = (low + high) >> 1
    if (frames[mid].t < target) low = mid + 1
    else high = mid
  }

  const after = frames[low]
  if (low === 0) return after
  const before = frames[low - 1]
  const afterDelta = Math.abs(after.t - target)
  const beforeDelta = Math.abs(target - before.t)
  return afterDelta < beforeDelta ? after : before
}
