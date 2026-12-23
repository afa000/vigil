import type { Session } from './LiveInbox'
import type { Saved } from './SavedTasks'
import { plan } from './plan'
import { preferences } from './preferences'

export type Reference = { title: string; detail: string; task?: Saved }
export type Answer = {
  text: string
  refs: Reference[]
  selection?: { list: Reference[]; index: number }
}
const stamp = (ms: number) =>
  new Date(ms).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  })

export function answer(
  session: Session,
  question: string,
  topic: string,
  previous?: Answer,
  now = Date.now(),
): Answer {
  const tasks = session.tasks ?? []
  const ranked = plan(tasks, now, topic === 'preferences')
  const { upcoming, review, snoozed, shortfall, conflictAt } = ranked
  const reply = (text: string, refs: Reference[] = []): Answer => ({ text, refs })
  const describe = (task: Saved): Reference => {
    const due = task.due ? Date.parse(task.due) : null
    const detail = [
      task.wake && Date.parse(task.wake) > now ? 'Snoozed until ' + stamp(Date.parse(task.wake)) : '',
      due === null
        ? 'No confirmed deadline. Check the source before scheduling.'
        : due <= now
          ? 'Deadline passed ' + stamp(due) + '. Verify whether it still applies.'
          : 'Due ' + stamp(due),
      task.important ? 'Marked important' : '',
      task.minutes ? task.minutes + ' min estimated' : '',
      due !== null && due > now && task.minutes
        ? 'Latest individual start ' + stamp(due - task.minutes * 60000)
        : '',
      task.feedback === 'incorrect' ? 'Flagged for correction' : '',
    ]
      .filter(Boolean)
      .join(' · ')
    return { task, title: task.title, detail }
  }
  if (topic === 'help')
    return reply(
      'I can explain tasks or prepare changes for confirmation. I can’t send mail. Try “Remind me to practice in 20 minutes.”',
    )
  if (topic === 'why') {
    if (!previous?.refs.length) return reply('Ask for a task list first, then ask about a numbered item.')
    const list = previous.selection?.list ?? previous.refs
    const q = question.toLowerCase()
    if (/\blist again\b/.test(q)) return reply('Here’s the list again, in the same order.', list)
    const position = q.match(/\b(first|second|third|fourth|fifth|last|next|previous|\d+)\b/)?.[0]
    let index = previous.selection?.index ?? (list.length === 1 ? 0 : undefined)
    if (position === 'last') index = list.length - 1
    else if (position === 'next' || position === 'previous') {
      if (index !== undefined) index += position === 'next' ? 1 : -1
    } else if (position) {
      const ordinal = ['first', 'second', 'third', 'fourth', 'fifth'].indexOf(position)
      index = ordinal >= 0 ? ordinal : Number(position) - 1
    }
    if (index === undefined) return reply('Which item? Try “What about the second one?”', list)
    const ref = list[index]
    if (!ref) return reply('That number is outside my last list. Choose one of the numbers shown.', list)
    const selected = (text: string, current = ref): Answer => ({
      text: 'Item ' + (index + 1) + '. ' + text,
      refs: [current],
      selection: { list, index },
    })
    if (!ref.task)
      return selected(
        'This is a proposal from the last inbox check. Verify it against the original before relying on it.',
      )
    const task = tasks.find((t) => t.id === ref.task?.id)
    if (!task || task.revision !== ref.task.revision)
      return reply('That task changed. Ask for a fresh list.')
    const current = describe(task)
    if (/\b(due|deadline|overdue)\b/.test(q)) {
      const due = task.due ? Date.parse(task.due) : null
      return selected(
        due === null
          ? 'No confirmed deadline. Check the source before scheduling.'
          : (due <= now ? 'The deadline passed on ' : 'It’s due on ') + stamp(due) + '.',
        current,
      )
    }
    if (/\bhow long\b/.test(q))
      return selected(task.minutes ? 'About ' + task.minutes + ' minutes.' : 'No estimate saved.', current)
    if (/\bimportant\b/.test(q))
      return selected(task.important ? 'Marked important.' : 'It isn’t marked important.', current)
    if (/\bsnoozed\b/.test(q))
      return selected(
        task.wake && Date.parse(task.wake) > now
          ? 'Snoozed until ' + stamp(Date.parse(task.wake)) + '.'
          : 'It isn’t snoozed.',
        current,
      )
    const item = upcoming.find((r) => r.task.id === task.id)
    const reason = item
      ? ranked.protect
        ? 'Deadline order reduces the longest estimated delay.'
        : item.band === 0
          ? 'Its latest start or deadline falls within the next hour or has already arrived.'
          : 'The briefing considers start time, importance and the other deadlines.'
      : review.includes(task)
        ? 'It needs a deadline check before I can schedule it.'
        : 'It is waiting for its snooze to end.'
    const detail = /\b(why|explain)\b/.test(q) ? preferences(tasks)(task).reason : ''
    return selected(task.title + '. ' + reason + (detail ? ' ' + detail : ''), current)
  }
  if (topic === 'focus') {
    const m = session.monitor
    if (session.paused || !m?.enabled)
      return reply('Monitoring is off. No desktop alerts will be submitted.')
    return reply(
      [
        m.focus * 1000 > now
          ? 'Focus holds interruptions until ' + stamp(m.focus * 1000) + '.'
          : 'Focus is off.',
        m.desktop ? 'Desktop alerts are enabled.' : 'Desktop alerts are off.',
        m.checked ? m.held + ' held at the last check.' : 'Waiting for the first check.',
      ].join(' '),
    )
  }
  if (topic === 'inbox') {
    const p = session.preview
    if (!p)
      return reply(
        'There’s no email preview yet. Select a label and run a check in Live inbox. Asking me never starts a Gmail scan.',
      )
    const groups = p.groups ?? []
    return reply(
      'Last check · ' +
        stamp(Date.parse(p.checked)) +
        ' · ' +
        p.count +
        ' messages. ' +
        groups.length +
        ' proposal groups across the methods checked. These can overlap. Verify them in the preview.',
      groups.map((g) => ({
        title: g.action,
        detail: [
          g.method === 'model' ? 'Gemma' : 'Rules',
          g.state,
          g.indices.length + (g.indices.length === 1 ? ' source' : ' sources'),
          g.saved?.length ? 'Linked to a saved decision' : 'No saved decision',
        ].join(' · '),
      })),
    )
  }
  if (!tasks.some((t) => t.state === 'active'))
    return reply(
      'No active saved tasks. ' +
        (session.preview
          ? 'I can summarize your email preview. Save a proposal to include it in planning.'
          : 'Save a proposal in Live inbox to start planning.'),
    )
  if (topic === 'snoozed')
    return reply(
      snoozed ? 'These tasks are waiting for their wake times.' : 'No active tasks are snoozed.',
      tasks.filter((t) => t.state === 'active' && t.wake && Date.parse(t.wake) > now).map(describe),
    )
  if (topic === 'today') {
    const list = upcoming.filter((r) => new Date(r.due).toDateString() === new Date(now).toDateString())
    return reply(
      list.length +
        ' upcoming deadlines today, excluding snoozed work. ' +
        review.length +
        ' items need review.',
      list.map((r) => describe(r.task)),
    )
  }
  if (topic === 'review' || topic === 'overdue') {
    const list = review.filter((t) => topic === 'review' || !!t.due)
    return reply(
      topic === 'review'
        ? list.length +
            ' to verify. ' +
            review.filter((t) => !t.due).length +
            ' without a deadline, ' +
            review.filter((t) => t.due).length +
            ' past due.'
        : list.length + ' past due, excluding snoozed tasks.',
      list.map(describe),
    )
  }
  if (topic === 'preferences') {
    const pref = preferences(tasks)
    const standard = plan(tasks, now)
    const rows = [...upcoming.map((r) => r.task), ...review]
    const original = [...standard.upcoming.map((r) => r.task), ...standard.review]
    const positions = new Map(original.map((t, i) => [t.id, i + 1]))
    return reply(
      'Personalized preview · ' +
        upcoming.length +
        ' upcoming, then ' +
        review.length +
        ' for review. ' +
        (ranked.guarded ? 'Schedule protection kept the standard deadline order. ' : '') +
        'Two ratings for an action are needed to learn from similar tasks.',
      rows.map((t, i) => ({
        ...describe(t),
        detail: 'Standard #' + positions.get(t.id) + ' → preview #' + (i + 1) + ' · ' + pref(t).reason,
      })),
    )
  }
  const warning = shortfall
    ? 'Estimated work exceeds available time by ' + shortfall + ' min before ' + stamp(conflictAt) + '. '
    : ''
  if (topic === 'risk') {
    const risky = upcoming.filter((r) => r.band === 0 || (shortfall && r.due <= conflictAt))
    return reply(
      warning +
        risky.length +
        ' time-sensitive tasks and ' +
        review.length +
        ' to verify. Unknown effort and snoozed work are excluded from time estimates.',
      [...risky.map((r) => describe(r.task)), ...review.map(describe)],
    )
  }
  if (topic !== 'plan') return reply('Try asking about your next task or an upcoming deadline.')
  if (!upcoming.length)
    return reply(
      review.length
        ? 'Check these deadlines first. I can’t recommend a reliable start time yet.'
        : 'All active work is snoozed.',
      review.map(describe),
    )
  const budget = question.match(/\b(\d{1,4})\s*(minutes?|mins?|hours?|hrs?)\b/i)
  const minutes = budget ? Number(budget[1]) * (budget[2].toLowerCase().startsWith('h') ? 60 : 1) : null
  const first = upcoming[0].task
  const suggestion =
    minutes === null
      ? 'Start with “' + first.title + '”.'
      : !first.minutes
        ? 'Estimate the first task before deciding if it fits.'
        : first.minutes > minutes
          ? 'The first task needs more than ' + minutes + ' minutes. Plan a partial session.'
          : 'The first task fits your ' + minutes + '-minute budget by estimate.'
  return reply(
    warning +
      suggestion +
      ' ' +
      (ranked.protect ? 'Deadline order protects the schedule. ' : '') +
      review.length +
      ' to verify, ' +
      snoozed +
      ' snoozed.',
    upcoming.slice(0, 3).map((r) => describe(r.task)),
  )
}
