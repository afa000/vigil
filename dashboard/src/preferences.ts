import type { Saved } from './SavedTasks'

export const labels = {
  now: 'Useful now',
  later: 'Later',
  irrelevant: 'Irrelevant',
  incorrect: 'Incorrect fact',
} as const
export type Rating = keyof typeof labels

// One current observation per saved task. Keep factual corrections out of the model.
export function preferences(tasks: Saved[]) {
  const totals = new Map<string, { now: number; count: number }>()
  for (const task of tasks) {
    if (!task.feedback || task.feedback === 'incorrect') continue
    const group = totals.get(task.action) ?? { now: 0, count: 0 }
    group.count++
    if (task.feedback === 'now') group.now++
    totals.set(task.action, group)
  }
  return (task: Saved) => {
    if (task.feedback === 'incorrect')
      return { score: 0, reason: 'Check the source and edit this task. Excluded from learning.' }
    if (task.feedback)
      return {
        score: task.feedback === 'now' ? 1 : task.feedback === 'later' ? -0.5 : -1,
        reason: 'Your feedback · ' + labels[task.feedback],
      }
    const group = totals.get(task.action)
    if (!group || group.count < 2) return { score: 0, reason: 'No learned preference yet' }
    // Posterior mean under a Beta(1,1) prior, centered on neutral.
    const score = (group.now + 1) / (group.count + 2) - 0.5
    return { score, reason: group.now + ' of ' + group.count + ' similar tasks marked useful now' }
  }
}
