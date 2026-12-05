export function searchQuery(query: string): string {
  return query.trim().toLowerCase()
}

export function matchesSearch(text: string, normalizedQuery: string): boolean {
  return text.toLowerCase().includes(normalizedQuery)
}

function searchMatchRank(text: string, normalizedQuery: string): number {
  const lower = text.toLowerCase()
  if (lower === normalizedQuery) return 0
  if (lower.startsWith(normalizedQuery)) return 1
  let index = lower.indexOf(normalizedQuery)
  if (index === -1) return 4
  while (index !== -1) {
    if (!/[\p{L}\p{N}]/u.test(lower[index - 1])) return 2
    index = lower.indexOf(normalizedQuery, index + 1)
  }
  return 3
}

export function bestSearchMatchIndex<T>(
  items: readonly T[],
  normalizedQuery: string,
  labelFor: (item: T) => string,
  isEligible: (item: T) => boolean = () => true,
): number {
  let bestIndex = -1
  let bestRank = 5
  for (let index = 0; index < items.length; index += 1) {
    const item = items[index]
    if (!isEligible(item)) continue
    const rank = searchMatchRank(labelFor(item), normalizedQuery)
    if (rank < bestRank) {
      bestIndex = index
      bestRank = rank
      if (bestRank === 0) break
    }
  }
  return bestIndex
}
