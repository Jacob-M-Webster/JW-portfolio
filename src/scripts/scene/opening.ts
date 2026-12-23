// The opening scene: laying out and coloring the bricks. The motion lives in plan.ts.
import * as THREE from 'three'
import { BuildPlan, PILE_Z, type PileBrick } from './plan.ts'
import { ARMS, type ToolName } from './arm.ts'
import { NAME_BOTTOM } from './letters.ts'
import type { Grasp } from './grasp.ts'
import { LOOKS, type LookName } from './looks.ts'
import { createStage } from './stage.ts'
import grasps from './grasps.json'
import pile from './pile.json'

export type { ToolName }
export type { LookName }

const NAME_HALF = 29

export async function createOpening(canvas: HTMLCanvasElement, look: LookName, tool: ToolName, source: string | ArrayBuffer) {
  const stage = await createStage(canvas, look, [source])
  const { root, camera, geometry, plastic } = stage

  let plan = new BuildPlan(pile as PileBrick[], grasps as Grasp[], PILE_Z)
  let moving: { mesh: THREE.InstancedMesh; index: number }[] = []
  const pileMeshes: THREE.InstancedMesh[] = []
  const mat4 = new THREE.Matrix4()
  const color = new THREE.Color()

  function layBricks() {
    pileMeshes.splice(0).forEach((m) => { root.remove(m); m.dispose() })
    plan = new BuildPlan(pile as PileBrick[], grasps as Grasp[], PILE_Z)
    moving = []
    for (const type of ['brick_2x2', 'brick_2x4', 'brick_2x6']) {
      const mine = plan.moves.filter((m) => m.grasp.slot.type === type)
      const rest = plan.loose.filter((b) => b.t === type)
      const mesh = new THREE.InstancedMesh(geometry[type], plastic, mine.length + rest.length)
      mesh.castShadow = mesh.receiveShadow = true
      mesh.frustumCulled = false
      plan.moves.forEach((m, i) => {
        if (m.grasp.slot.type === type) moving[i] = { mesh, index: mine.indexOf(m) }
      })
      rest.forEach((b, i) => mesh.setMatrixAt(mine.length + i, mat4.compose(
        new THREE.Vector3(b.p[0], b.p[1], b.p[2] + PILE_Z),
        new THREE.Quaternion(...(b.q as [number, number, number, number])),
        new THREE.Vector3(1, 1, 1))))
      pileMeshes.push(mesh)
      root.add(mesh)
    }
    paint()
  }

  function paint() {
    const l = LOOKS[look]
    stage.paint(look)
    plan.moves.forEach((m, i) => {
      const { mesh, index } = moving[i]
      mesh.setColorAt(index, color.set(l.letters[m.grasp.slot.letter % l.letters.length]))
    })
    pileMeshes.forEach((mesh) => {
      const used = moving.filter((m) => m.mesh === mesh).length
      for (let i = used; i < mesh.count; i++) mesh.setColorAt(i, color.set(l.loose[(i * 7 + (i >> 2)) % l.loose.length]))
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true
    })
  }

  const arms = ARMS.map(() => stage.createArm())
  let time = 0

  function pose() {
    plan.moves.forEach((m, i) => moving[i].mesh.setMatrixAt(moving[i].index, plan.brick(m, time, mat4)))
    pileMeshes.forEach((m) => { m.instanceMatrix.needsUpdate = true })
    const visible = time > 0.05 && time < plan.duration - 0.02
    arms.forEach((arm, i) => (visible ? arm.set(plan.arm(i, time), tool) : arm.hide()))
  }

  function resize() {
    if (!stage.fit()) return
    // Fit the name across the screen, or name plus pile down it, whichever needs more room.
    const viewH = Math.max((NAME_HALF * 2) / camera.aspect, 52)
    const viewW = viewH * camera.aspect
    const tall = viewH > 60
    // The pile sits against the top edge, with room for the nav above it on tall screens.
    const top = tall ? -35 : -30
    layBricks()
    plan.setTool(tool)
    plan.setView(viewW / 2)
    stage.setFrame({ viewH, top, aimZ: (top + NAME_BOTTOM) / 2 + 2 })
    pose()
    stage.render()
  }

  resize()
  return {
    /** Draw the scene at t seconds. */
    seek(t: number) { time = Math.min(plan.duration, Math.max(0, t)); pose(); stage.render() },
    /** Nudge the light, with x and y from -1 to 1. */
    light(x: number, y: number) { stage.drift.set(x, y); stage.render() },
    setLook(l: LookName) { look = l; paint(); stage.render() },
    setTool(t: ToolName) { tool = t; plan.setTool(t); pose(); stage.render() },
    resize,
    duration: () => plan.duration,
  }
}
