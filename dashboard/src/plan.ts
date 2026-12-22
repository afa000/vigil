import type { Saved } from './SavedTasks'
import { preferences } from './preferences'

const minute = 60000
const day = (time: number) => new Date(time).toDateString()

export function plan(tasks: Saved[], now: number, personalized = false) {
  const preference = preferences(tasks)
  const comparePreferences = (a: Saved, b: Saved) =>
    personalized ? preference(b).score - preference(a).score : 0
  const active = tasks.filter((t) => t.state === 'active')
  const awake = active.filter((t) => !t.wake || Date.parse(t.wake) <= now)
  const review = awake
    .filter((t) => !t.due || Date.parse(t.due) <= now)
    .sort((a, b) => Number(!!b.important) - Number(!!a.important) || comparePreferences(a, b))
  const upcoming = awake
    .filter((t) => t.due && Date.parse(t.due) > now)
    .map((task) => {
      const due = Date.parse(task.due!)
      const start = due - (task.minutes ?? 0) * minute
      const band =
        start <= now + 60 * minute ? 0 : day(start) === day(now) ? 1 : start <= now + 1440 * minute ? 2 : 3
      return { task, due, start, band }
    })
  // Earliest deadline first gives a lower bound on time needed, even with no breaks.
  let needed = 0
  let shortfall = 0
  let conflictAt = 0
  const byDeadline = [...upcoming].sort((a, b) => a.due - b.due)
  for (const { task, due } of byDeadline) {
    needed += task.minutes ?? 0
    const gap = needed - Math.floor((due - now) / minute)
    if (gap > shortfall) {
      shortfall = gap
      conflictAt = due
    }
  }
  const order = (learn: boolean) =>
    [...upcoming].sort(
      (a, b) =>
        a.band - b.band ||
        (a.band === 0 ? 0 : Number(!!b.task.important) - Number(!!a.task.important)) ||
        (!learn || a.band === 0 ? 0 : comparePreferences(a.task, b.task)) ||
        a.start - b.start ||
        a.due - b.due ||
        a.task.id.localeCompare(b.task.id),
    )
  // Only keep the preferred order if its worst delay is no larger than
  // the deadline-ordered baseline. No duration is inferred for unknown work.
  function increasesDelay(rows: typeof upcoming) {
    let elapsed = 0
    return rows.some(({ task, due }) => {
      elapsed += task.minutes ?? 0
      return elapsed - Math.floor((due - now) / minute) > shortfall
    })
  }
  // A preview cannot displace an urgent start by triggering (or removing)
  // a switch to deadline order. Keep the safe baseline in either case.
  const standard = order(false)
  const protect = increasesDelay(standard)
  const candidate = personalized ? order(true) : standard
  const guarded = personalized && (protect || increasesDelay(candidate))
  const ranked = protect ? byDeadline : guarded ? standard : candidate
  let work = 0
  let beginBy = Infinity
  for (const { task, due } of ranked) {
    work += task.minutes ?? 0
    beginBy = Math.min(beginBy, due - work * minute)
  }
  return {
    upcoming: ranked,
    protect,
    guarded,
    beginBy: ranked.length && ranked.every((r) => r.task.minutes) ? beginBy : null,
    review,
    shortfall,
    conflictAt,
    snoozed: active.length - awake.length,
    today: upcoming.filter((t) => day(t.due) === day(now)).length,
  }
}
