// The name as bricks. Letters are drawn on a coarse grid where one cell is 2x2 studs,
// then each letter is split into standard 2x2, 2x4 and 2x6 bricks.

export type BrickType = 'brick_2x2' | 'brick_2x4' | 'brick_2x6'

export interface Slot {
  type: BrickType
  x: number
  z: number
  /** true when the long side runs up the screen */
  vertical: boolean
  /** which letter of the name, counting from 0 */
  letter: number
}

const GLYPHS: Record<string, string[]> = {
  J: ['..#', '..#', '..#', '#.#', '###'],
  A: ['###', '#.#', '###', '#.#', '#.#'],
  C: ['###', '#..', '#..', '#..', '###'],
  O: ['###', '#.#', '#.#', '#.#', '###'],
  B: ['###', '#.#', '##.', '#.#', '###'],
  W: ['#...#', '#...#', '#.#.#', '#.#.#', '#####'],
  E: ['###', '#..', '##.', '#..', '###'],
  S: ['###', '#..', '###', '..#', '###'],
  T: ['###', '.#.', '.#.', '.#.', '.#.'],
  R: ['###', '#.#', '##.', '#.#', '#.#'],
}

const LINES = ['JACOB', 'WEBSTER']
const LINE_TOP = [-11.5, 1.5]
const TYPES: BrickType[] = ['brick_2x2', 'brick_2x4', 'brick_2x6']

export const NAME_BOTTOM = LINE_TOP[1] + 10

export function nameSlots(): Slot[] {
  const slots: Slot[] = []
  let letter = 0
  LINES.forEach((line, row) => {
    const width = [...line].reduce((w, ch) => w + GLYPHS[ch][0].length * 2 + 1, -1)
    let left = -width / 2
    for (const ch of line) {
      const grid = GLYPHS[ch].map((r) => [...r].map((c) => c === '#'))
      const free = (r: number, c: number) => grid[r]?.[c] === true
      // Always take the longest run left, up to three cells, so bricks look deliberately chosen.
      for (;;) {
        let best = { n: 0, r: 0, c: 0, vertical: false }
        for (let r = 0; r < grid.length; r++) {
          for (let c = 0; c < grid[r].length; c++) {
            for (const vertical of [true, false]) {
              let n = 0
              while (n < 3 && free(r + (vertical ? n : 0), c + (vertical ? 0 : n))) n++
              if (n > best.n) best = { n, r, c, vertical }
            }
          }
        }
        if (!best.n) break
        const { n, r, c, vertical } = best
        for (let i = 0; i < n; i++) grid[r + (vertical ? i : 0)][c + (vertical ? 0 : i)] = false
        slots.push({
          type: TYPES[n - 1],
          x: left + c * 2 + (vertical ? 1 : n),
          z: LINE_TOP[row] + r * 2 + (vertical ? n : 1),
          vertical: vertical && n > 1,
          letter,
        })
      }
      left += GLYPHS[ch][0].length * 2 + 1
      letter++
    }
  })
  return slots
}
