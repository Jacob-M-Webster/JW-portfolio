// Plays a scene once, and lets people skip it. Also drives the review bar on lab pages.
export interface Playable {
  /** Draw the scene at t seconds. */
  seek(t: number): void
  duration(): number
}

const byId = <T extends HTMLElement>(id: string) => document.getElementById(id) as T | null

export function createPlayer(scene: Playable, stage: HTMLElement, name: string) {
  const end = scene.duration()
  const params = new URLSearchParams(location.search)
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches
  const scrub = byId<HTMLInputElement>('scrub')
  const speed = byId<HTMLSelectElement>('speed')

  // Storage can be blocked, in which case the scene simply plays every time.
  const seen = () => { try { return sessionStorage.getItem(`${name}-seen`) } catch { return null } }
  const markSeen = () => { try { sessionStorage.setItem(`${name}-seen`, '1') } catch { /* not important */ } }

  let time = params.has('t') ? Number(params.get('t')) : still || seen() ? end : 0
  let playing = !params.has('t') && time < end
  let visible = false
  let last = 0

  const show = () => {
    scene.seek(time)
    if (scrub) scrub.value = String(time)
    const clock = byId('clock'), button = byId('play')
    if (clock) clock.textContent = `${time.toFixed(2)}s`
    if (button) button.textContent = playing ? 'Pause' : 'Play'
  }
  const tick = (now: number) => {
    if (!playing || !visible) return
    // Cap the step so a slow frame slows the scene down instead of skipping it.
    time = Math.min(end, time + Math.min(0.05, Math.max(0, now - last) / 1000) * Number(speed?.value ?? 1))
    last = now
    if (time >= end) { playing = false; markSeen() }
    show()
    if (playing) requestAnimationFrame(tick)
  }
  const run = () => { last = performance.now(); requestAnimationFrame(tick) }
  const play = (from: number) => {
    const was = playing
    time = from >= end ? 0 : from
    playing = true
    if (!was) run()
  }
  const finish = () => {
    if (!playing || !visible) return
    playing = false
    time = end
    markSeen()
    show()
  }

  // Anyone in a hurry can skip straight to the end.
  stage.addEventListener('click', finish)
  addEventListener('wheel', finish, { passive: true })
  stage.addEventListener('touchmove', finish, { passive: true })

  new IntersectionObserver(([entry]) => {
    const was = visible
    visible = entry.isIntersecting
    if (visible && !was && playing) run()
  }, { threshold: 0.3 }).observe(stage)

  if (scrub) {
    scrub.max = String(end)
    scrub.oninput = () => { playing = false; time = Number(scrub.value); show() }
  }
  const button = byId('play'), replay = byId('replay')
  if (button) button.onclick = () => { if (playing) { playing = false; show() } else play(time) }
  if (replay) replay.onclick = () => play(0)

  show()
  return { show, idle: () => !playing && !still }
}
