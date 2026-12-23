// Prints the finished scene (every brick's place and color) for render_still.py.
import { readFileSync } from 'node:fs'
import { BuildPlan } from '../src/scripts/scene/plan.ts'

const pile = JSON.parse(readFileSync(new URL('../src/scripts/scene/pile.json', import.meta.url)))
const grasps = JSON.parse(readFileSync(new URL('../src/scripts/scene/grasps.json', import.meta.url)))
const plan = new BuildPlan(pile, grasps, -22)
const loose = ['#f1eee4', '#f1eee4', '#ff5a1f', '#59636a']
const bricks = plan.moves.map((m) => ({ t: m.grasp.slot.type, p: m.to.toArray(), q: m.toQ.toArray(), c: '#f1eee4' }))
plan.loose.forEach((b, i) => bricks.push({ t: b.t, p: [b.p[0], b.p[1], b.p[2] - 22], q: b.q, c: loose[(i * 7) % 4] }))
console.log(JSON.stringify({ plate: '#3a4247', bricks }))
