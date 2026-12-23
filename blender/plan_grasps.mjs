// Chooses how the arms pick up and place every brick, and saves it for the site.
// Run after the pile changes:                  node blender/plan_grasps.mjs [seconds]
// Run before, if the name or the arms change:  node blender/plan_grasps.mjs --queue > blender/queue.json
import { readFileSync, writeFileSync } from 'node:fs'
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads'
import { ARMS } from '../src/scripts/scene/arm.ts'
import { VIEWS, gap, limbs } from '../src/scripts/scene/clearance.ts'
import { buildQueue, planGrasps } from '../src/scripts/scene/grasp.ts'
import { BuildPlan, CYCLE } from '../src/scripts/scene/plan.ts'

const ROOM = 0.9 // studs of air to keep between any two arms
const WIDTH = Number(process.env.WIDTH ?? 50) // how many schedules to keep at each step
const STEP = 0.01 // the arms are quick, so look often
const scene = new URL('../src/scripts/scene/', import.meta.url)
const file = (name) => JSON.parse(readFileSync(new URL(name, scene)))

if (process.argv[2] === '--queue') {
  // The picking order, which build_opening.py uses to lay the pile in reverse.
  console.log(JSON.stringify(buildQueue().map((q) => [q.slot.type, ARMS[q.arm].side, ...ARMS[q.arm].zone])))
} else if (isMainThread) {
  const seconds = Number(process.argv[2] ?? 60)
  const runs = await Promise.all([1, 2, 3, 4].map((seed) => new Promise((done, fail) => {
    new Worker(new URL(import.meta.url), { workerData: { seed, seconds } }).on('message', done).on('error', fail)
  })))
  runs.sort((a, b) => a.cost - b.cost)
  const [best] = runs
  writeFileSync(new URL('grasps.json', scene), `[\n${best.grasps.map((g) => JSON.stringify(g)).join(',\n')}\n]\n`)
  console.log(`${best.grasps.length} bricks in ${best.duration.toFixed(1)}s`, best.report)
  console.log('waiting', best.grasps.reduce((s, g) => s + (g.wait ?? 0), 0).toFixed(2), 's over', best.grasps.filter((g) => g.wait).length, 'crowding left', runs.map((r) => +r.crowd.toFixed(2)))
} else {
  parentPort.postMessage(search(workerData))
}

/**
 * Schedules the arms one trip at a time. Each new trip is tried with different waits and grips
 * against everything the other arms are already doing, and the best few schedules are kept.
 */
function search({ seed, seconds }) {
  const pile = file('pile.json')
  let state = seed * 7919 + 1
  const luck = () => ((state = (state * 16807) % 2147483647) - 1) / 2147483646
  const began = Date.now()

  // First, find a believable set of grasps: nothing buried, few fingers brushing other bricks.
  // Along the way, collect other ways each arm could hold the same brick.
  let grasps = null, report = null, least = Infinity
  const ways = new Map()
  const key = (g) => `${g.arm}-${g.turn}-${g.brick}`
  while (!grasps || Date.now() - began < seconds * 250) {
    const next = planGrasps(pile, VIEWS[0].pileZ, grasps || seed > 1 ? luck : undefined)
    next.grasps.forEach((g, i) => {
      const known = ways.get(key(g)) ?? ways.set(key(g), []).get(key(g))
      const same = (w) => w.rest === g.rest && w.quarter === g.quarter && w.along === g.along
      if (!known.some(same)) known.push({ ...g, touch: next.touches[i] })
    })
    const score = next.report.blocked * 10 + next.report.crossed * 10 + next.report.brushing
    if (score < least) ({ grasps, report } = next), least = score
  }

  const plans = VIEWS.map((view) => {
    const plan = new BuildPlan(pile, [], view.pileZ)
    plan.setView(view.half)
    return plan
  })
  /** An arm's shape at each sample from k0 to k1, in every view. */
  const shapes = (arm, trips, k0, k1) => plans.map((plan) => {
    plan.trips[arm] = trips.map((tr) => plan.schedule(tr.grasp, tr.before))
    const out = []
    for (let k = k0; k <= k1; k++) out.push(limbs(plan, arm, k * STEP))
    return out
  })
  /** How badly new shapes crowd shapes already on the timeline. */
  const crowd = (fresh, k0, timeline) => {
    let total = 0
    VIEWS.forEach((view, v) => fresh[v].forEach((shape, i) => {
      const other = timeline[v][k0 + i]
      if (!other) return
      const short = ROOM - gap(shape, other, view.half, view.top)
      if (short > 0) total += Math.min(3, short) + 0.2
    }))
    return total
  }

  const queue = ARMS.map((_, arm) => grasps.filter((g) => g.arm === arm))
  const pending = (b) => ARMS.map((_, i) => i).filter((i) => b.trips[i].length <= queue[i].length)
  let beam = [{ trips: ARMS.map(() => []), lines: ARMS.map(() => VIEWS.map(() => [])), end: ARMS.map((a) => a.phase * CYCLE), cost: 0, bad: 0 }]
  while (pending(beam[0]).length) {
    const next = []
    for (const b of beam) {
      // Always extend the arm that is free soonest.
      const me = pending(b).sort((x, y) => b.end[x] - b.end[y])[0]
      const before = b.trips[me].at(-1)
      const base = queue[me][b.trips[me].length]
      // The last step is the arm leaving, which has no choices to make.
      const holds = base ? [...ways.get(key(base))].sort((x, y) => x.touch - y.touch).slice(0, 5) : [null]
      let clear = 0
      for (let wait = 0; wait <= (base ? 0.9 : 0); wait += 0.06) {
        // Once a couple of schedules work, only sample longer waits, which can pay off later.
        if (clear >= 2 && Math.round(wait / 0.06) % 4) continue
        for (const hold of holds) {
          const grasp = hold && { ...base, rest: hold.rest, quarter: hold.quarter, along: hold.along, ...(wait ? { wait: +wait.toFixed(2) } : {}) }
          const trip = grasp && { ...plans[0].schedule(grasp, before), before }
          const from = Math.ceil((before?.gone ?? 0) / STEP)
          const to = Math.floor((trip?.gone ?? before.gone + 0.6) / STEP)
          const trips = trip ? [...(before ? [before] : []), trip] : [before]
          const fresh = shapes(me, trips, from, to)
          let bad = 0
          for (let i = 0; i < ARMS.length; i++) if (i !== me) bad += crowd(fresh, from, b.lines[i])
          if (!bad) clear++
          const cost = b.cost + bad * 5 + wait * 1.5 + (hold && hold.touch > 2 ? 1.5 : 0)
          next.push({ b, me, trip, from, fresh, bad: b.bad + bad, cost, stamp: `${me}|${(trip?.gone ?? 0).toFixed(2)}|${hold?.quarter}|${b.end.map((e) => e.toFixed(1))}` })
        }
      }
    }
    // Keep the cheapest schedules, but not many copies of nearly the same one.
    next.sort((x, y) => x.cost - y.cost)
    const seen = new Set()
    beam = next.filter((n) => !seen.has(n.stamp) && seen.add(n.stamp)).slice(0, WIDTH).map(({ b, me, trip, from, fresh, bad, cost }) => {
      const lines = [...b.lines], trips = [...b.trips], end = [...b.end]
      lines[me] = lines[me].map((line, v) => { const l = line.slice(); fresh[v].forEach((s, i) => { l[from + i] = s }); return l })
      trips[me] = [...trips[me], trip]
      end[me] = trip ? trip.gone : 99
      return { trips, lines, end, bad, cost }
    })
  }
  const crowding = beam[0].bad
  const chosen = beam[0].trips.flat().filter(Boolean).map((t) => t.grasp)
  chosen.sort((a, b) => a.turn + ARMS[a.arm].phase - b.turn - ARMS[b.arm].phase)
  const brushing = chosen.filter((g) => ways.get(key(g)).find((w) => w.rest === g.rest && w.quarter === g.quarter && w.along === g.along).touch > 2).length
  const { duration } = new BuildPlan(pile, chosen, VIEWS[0].pileZ)
  return { grasps: chosen, report: { ...report, brushing }, crowd: crowding, duration, cost: crowding * 20 + duration + brushing * 0.2 }
}
