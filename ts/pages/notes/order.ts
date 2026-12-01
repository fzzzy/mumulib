// A note's position, as a string. Notes are shown sorted by it. There's
// always another string between any two: between "a" and "b" is "aV", and
// between that and "aW" is "aVV". So moving a note only writes its own
// order, and no other note is ever renumbered. Squeezing into the same gap
// again and again costs one more character each time, rather than a
// collision, as halving numbers eventually would.
//
// The digits are 0-9, A-Z and a-z, in the order a string comparison sorts
// them. No order ends in 0, the smallest digit, so there's always room
// before any order too.

const DIGITS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'

function digit(order: string, at: number): number {
  return at < order.length ? DIGITS.indexOf(order[at]!) : 0
}

/**
 * Return an order between before and after. Either can be null, meaning the
 * start or the end of the list. before must sort before after.
 */
export function between(before: string | null, after: string | null): string {
  const low = before ?? ''
  if (after !== null && !(low < after)) {
    throw new Error(
      `${JSON.stringify(low)} is not before ${JSON.stringify(after)}`,
    )
  }
  let key = ''
  for (let at = 0; ; at++) {
    const lo = digit(low, at)
    // Past the end of after, there's no upper limit. after can't end before
    // it differs from low, because it sorts after low.
    const hi =
      after === null || at >= after.length ? DIGITS.length : digit(after, at)
    // The same digit in both goes in the key, and the difference is further on.
    if (lo === hi) {
      key += DIGITS[lo]
      continue
    }
    if (hi - lo > 1) return key + DIGITS[Math.floor((lo + hi) / 2)]
    // Adjacent digits: take low's digit, then anything above the rest of low.
    key += DIGITS[lo]
    return key + between(low.slice(at + 1) || null, null)
  }
}

/**
 * Return an order between before and after, from between, with two random
 * digits added. Otherwise two pages putting a note in the same gap at the
 * same moment, such as two people adding a note after the same last note,
 * would give both notes the same order, and nothing could go between them.
 * This is safe because what between returns is never a prefix of after: it's
 * lower than after at some digit, so anything that starts with it is too.
 */
export function placed(before: string | null, after: string | null): string {
  const [a, b] = crypto.getRandomValues(new Uint8Array(2))
  // The last digit isn't 0, so there's room before it.
  return between(before, after) + DIGITS[a! % 62] + DIGITS[1 + (b! % 61)]
}

/** The notes' IDs, sorted as they're shown: by order, then by ID. */
export function sorted<T extends { order: string }>(
  notes: Record<string, T>,
): string[] {
  return Object.keys(notes).sort((a, b) => {
    const x = notes[a]!.order
    const y = notes[b]!.order
    return x < y ? -1 : x > y ? 1 : a < b ? -1 : a > b ? 1 : 0
  })
}
