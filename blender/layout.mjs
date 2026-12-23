// Prints the finished scene (every brick's place and color) for render_still.py.
import { readFileSync } from 'node:fs'
import { LOOKS } from '../src/scripts/scene/looks.ts'
import { BuildPlan, PILE_Z } from '../src/scripts/scene/plan.ts'

const pile = JSON.parse(readFileSync(new URL('../src/scripts/scene/pile.json', import.meta.url)))
const grasps = JSON.parse(readFileSync(new URL('../src/scripts/scene/grasps.json', import.meta.url)))
const plan = new BuildPlan(pile, grasps, PILE_Z)
const { plate, letters, loose } = LOOKS[process.argv[2] ?? 'multicolor']
const bricks = plan.moves.map((m) => ({ t: m.grasp.slot.type, p: m.to.toArray(), q: m.toQ.toArray(), c: letters[m.grasp.slot.letter % letters.length] }))
plan.loose.forEach((b, i) => bricks.push({ t: b.t, p: [b.p[0], b.p[1], b.p[2] + PILE_Z], q: b.q, c: loose[(i * 7) % loose.length] }))
console.log(JSON.stringify({ plate, bricks }))
