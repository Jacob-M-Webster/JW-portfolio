// Chooses how the arms pick up and place every brick, and saves it for the site.
// Run after the pile changes:     node blender/plan_grasps.mjs
// Run before, if the name changes: node blender/plan_grasps.mjs --queue > blender/queue.json
import { readFileSync, writeFileSync } from 'node:fs'
import { buildQueue, planGrasps } from '../src/scripts/scene/grasp.ts'

if (process.argv[2] === '--queue') {
  // The picking order, which build_opening.py uses to lay the pile in reverse.
  console.log(JSON.stringify(buildQueue().map((q) => [q.slot.type, q.arm])))
  process.exit()
}

const scene = new URL('../src/scripts/scene/', import.meta.url)
const pile = JSON.parse(readFileSync(new URL('pile.json', scene)))

// Try many variations and keep the most believable one. Seeded, so results repeat.
let seed = 1
const luck = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646
const score = (r) => r.blocked * 10 + r.crossed * 10 + r.brushing
let best = planGrasps(pile, -22)
const until = Date.now() + 1000 * Number(process.argv[2] ?? 25)
for (let i = 0; Date.now() < until && score(best.report) > 0; i++) {
  const next = planGrasps(pile, -22, luck)
  if (score(next.report) < score(best.report)) best = next
}
const { grasps, report } = best
writeFileSync(new URL('grasps.json', scene), `[\n${grasps.map((g) => JSON.stringify(g)).join(',\n')}\n]\n`)
console.log(`${grasps.length} bricks planned`, report)
