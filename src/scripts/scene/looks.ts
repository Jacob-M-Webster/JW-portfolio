// Color schemes for the opening scene. `letters` has one color per letter of the name.
export type LookName = 'multicolor' | 'classic' | 'workshop' | 'mono'

interface Look {
  plate: string
  letters: string[]
  loose: string[]
  shell: string
  dark: string
  accent: string
  key: number
  fill: number
}

export const LOOKS: Record<LookName, Look> = {
  multicolor: {
    plate: '#3a4247',
    letters: ['#d3160f', '#1763cf', '#f5ad00', '#159a45', '#f25a08', '#1763cf', '#f5ad00', '#d3160f', '#159a45', '#f25a08', '#1763cf', '#d3160f'],
    loose: ['#d3160f', '#1763cf', '#f5ad00', '#159a45', '#f25a08', '#f1eee4'],
    shell: '#cdd1d4', dark: '#121416', accent: '#ff5a1f', key: 3.2, fill: 0.5,
  },
  classic: {
    plate: '#b4bcc1',
    letters: ['#c4120e', '#0a4aa3', '#f2a900', '#0f7a35', '#ea5504', '#0a4aa3', '#f2a900', '#c4120e', '#0f7a35', '#ea5504', '#0a4aa3', '#c4120e'],
    loose: ['#c4120e', '#0a4aa3', '#f2a900', '#0f7a35', '#ea5504', '#f3f1ea'],
    shell: '#c9cdd1', dark: '#1b1d20', accent: '#ea5504', key: 2.5, fill: 0.36,
  },
  workshop: {
    plate: '#3a4247',
    letters: ['#f1eee4'],
    loose: ['#f1eee4', '#f1eee4', '#f1eee4', '#ff5a1f', '#59636a'],
    shell: '#cdd1d4', dark: '#121416', accent: '#ff5a1f', key: 3.2, fill: 0.5,
  },
  mono: {
    plate: '#c23a1f',
    letters: ['#f2603c'],
    loose: ['#de4c2b', '#c23a1f'],
    shell: '#d6d3cf', dark: '#1d1816', accent: '#e4482a', key: 2.6, fill: 0.34,
  },
}

/** Colors for the tire warehouse. */
export const MICHELIN = {
  post: '#1763cf',
  beam: '#f25a08',
  rubber: '#24272a',
  groove: '#0d0f10',
  off: '#1c2124',
  checking: '#ffb020',
  pass: '#35e07f',
  scan: '#9dffc8',
}
