import type { Answer } from './answers'
import type { Session } from './LiveInbox'
import type { Saved, Changes } from './SavedTasks'

export type Command = Changes & {
  action: 'complete' | 'edit' | 'snooze' | 'remind' | 'focus_on' | 'focus_off' | 'rate'
  task_id?: string
  revision?: number
  version: number
}
export type Proposal = Answer & { command?: Command; retry?: string; day?: string; summary?: string }

const numbers = [
  'zero',
  'one',
  'two',
  'three',
  'four',
  'five',
  'six',
  'seven',
  'eight',
  'nine',
  'ten',
  'eleven',
  'twelve',
]
function number(word: string) {
  if (/^\d+$/.test(word)) return Number(word)
  if (word === 'a' || word === 'an') return 1
  return (
    (
      { fifteen: 15, twenty: 20, thirty: 30, forty: 40, 'forty-five': 45, sixty: 60 } as Record<
        string,
        number
      >
    )[word] ?? numbers.indexOf(word)
  )
}

function duration(value: string) {
  const m = value.toLowerCase().match(/^([\w-]+)\s*(minutes?|mins?|hours?|hrs?)$/)
  if (!m) return 0
  const amount = number(m[1]) * (m[2].startsWith('h') ? 60 : 1)
  return amount >= 1 && amount <= 1440 ? amount : 0
}

const display = (ms: number) =>
  new Date(ms).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  })

function time(value: string, now: number) {
  const text = value
    .toLowerCase()
    .replace(/\b([ap])\.m\.?$/, '$1m')
    .replace(/^until /, '')
    .replace(/^at /, '')
  const minutes = duration(text.replace(/^(in|for) /, ''))
  if (minutes) return now + minutes * 60000
  const clock = text.match(/^(?:(today|tomorrow) (?:at )?)?(\d{1,2}|[a-z]+?)(?::(\d\d))?\s*([ap]m)?$/)
  if (!clock) return
  let hour = number(clock[2])
  const minute = Number(clock[3] ?? 0)
  if (!Number.isInteger(hour) || hour < 0 || hour > 23 || minute > 59) return
  if (clock[4]) {
    if (hour < 1 || hour > 12) return
    hour = (hour % 12) + (clock[4] === 'pm' ? 12 : 0)
  } else if (!clock[3] || (hour >= 1 && hour <= 12 && !clock[2].startsWith('0'))) return
  const date = new Date(now)
  if (clock[1] === 'tomorrow') date.setDate(date.getDate() + 1)
  date.setHours(hour, minute, 0, 0)
  if (date.getHours() !== hour || date.getTime() <= now) return
  return date.getTime()
}

const tidy = (text: string) =>
  text
    .toLowerCase()
    .replace(/^(?:my|the) /, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
function resolve(target: string, tasks: Saved[], previous?: Answer): Saved[] {
  const term = tidy(target)
  const ordinal = term.match(
    /^(?:task |number )?(first|second|third|fourth|fifth|one|two|three|four|five|\d+)(?: one| task| item)?$/,
  )
  const single = /^(it|this|that|that one|this one|that task|this task)$/.test(term)
  if (ordinal || single) {
    if (single && previous?.refs.length !== 1) return []
    const index = ordinal ? ['first', 'second', 'third', 'fourth', 'fifth'].indexOf(ordinal[1]) : -1
    const list = single ? previous?.refs : (previous?.selection?.list ?? previous?.refs)
    const ref = list?.[single ? 0 : index >= 0 ? index : number(ordinal![1]) - 1]?.task
    return tasks.filter((t) => t.id === ref?.id && t.revision === ref.revision)
  }
  const exact = tasks.filter((t) => tidy(t.title) === term)
  if (exact.length || term.length < 3) return exact
  return tasks.filter((t) => (' ' + tidy(t.title) + ' ').includes(' ' + term + ' '))
}

// Only the user's words enter this parser. A generated answer cannot create a command.
export function propose(
  session: Session,
  input: string,
  previous?: Proposal,
  now = Date.now(),
): Proposal | undefined {
  const version = session.version
  const active = (session.tasks ?? []).filter((t) => t.state === 'active')
  const say = (text: string, choices: Saved[] = []): Proposal => ({
    text,
    refs: choices.map((task) => ({
      task,
      title: task.title,
      detail: task.due ? display(Date.parse(task.due)) : 'No deadline',
    })),
  })
  const preview = (summary: string, command: Command): Proposal => ({
    text: summary + ' Use the confirmation button to apply this change.',
    summary,
    command,
    refs: [],
  })
  let q = input
    .trim()
    .replace(/[.!?]+$/, '')
    .replace(/^(?:(?:can|could|would) you )?(?:please[ ,]+)?/i, '')
    .replace(/\s+/g, ' ')
  if (previous?.retry) {
    const day =
      previous.day && !/^(tomorrow|today|in|for)\b/i.test(q) && !duration(q) ? previous.day + ' ' : ''
    const prefix = /^(tomorrow|today|in|at)\b/i.test(q) ? '' : duration(q) ? 'in ' : 'at '
    const when = day + prefix + q
    if (time(when, now)) q = previous.retry + ' ' + when
  }
  const reminder = q.match(/^(?:remind me to|(?:create|add|set) (?:a )?reminder (?:to|for)) (.+)$/i)
  if (reminder) {
    const parts = reminder[1].match(
      /^(.+?)\s+(today\b.*|tomorrow\b.*|at (?:\d.*|[a-z]+(?:\s*[ap]\.?m\.?)?)|in (?:[\w-]+) (?:minutes?|hours?|mins?|hrs?))$/i,
    )
    const title = (parts?.[1] ?? reminder[1]).replace(/,$/, '').trim()
    if (!title || title.length > 100) return say('Please use a reminder title of 1 to 100 characters.')
    const due = parts && time(parts[2], now)
    if (!due)
      return {
        ...say(
          'When should I remind you to ' +
            title +
            '? Give a future time, like tomorrow at 3 PM or in 20 minutes.',
        ),
        retry: 'Remind me to ' + title,
        day: parts?.[2].match(/^(today|tomorrow)\b/i)?.[1],
      }
    const note =
      session.monitor?.enabled && session.monitor.desktop && !session.paused
        ? 'Desktop alerts depend on monitoring and focus.'
        : 'Desktop alerts are off. This saves a local reminder only.'
    return preview('Remind you to ' + title + ' at ' + display(due) + '. ' + note, {
      action: 'remind',
      title,
      due: new Date(due).toISOString(),
      version,
    })
  }
  const focus = q.match(
    /^(start|enable|end|stop|disable) (?:a )?(gaming|focus)(?: mode| session)?(?: for (.+))?$/i,
  )
  if (focus) {
    if (!session.monitor?.enabled || session.paused)
      return say(
        'Turn on Monitor saved tasks and resume checks before changing focus. No settings changed.',
      )
    if (/^(end|stop|disable)$/i.test(focus[1]))
      return preview('End focus and resume normal alert checks.', { action: 'focus_off', version })
    const minutes = focus[3] ? duration(focus[3]) : 30
    if (!minutes) return say('Choose a focus duration between one minute and 24 hours.')
    return preview(
      'Hold alerts for ' + minutes + ' minutes, until about ' + display(now + minutes * 60000) + '.',
      { action: 'focus_on', minutes, version },
    )
  }
  const done = q.match(
    /^mark (.+?) (?:as )?(done|complete|completed|important|useful now|later|irrelevant|incorrect)$/i,
  )
  const snooze = q.match(/^snooze (.+?) (until .+|for .+)$/i)
  const direct = q.match(/^(complete|finish|prioritize|prioritise) (.+)$/i)
  if (!done && !snooze && !direct) {
    if (/^snooze\b/i.test(q))
      return say('Try “Snooze the second task for 20 minutes” after asking for a list.')
    return
  }
  const target = done?.[1] ?? snooze?.[1] ?? direct![2]
  const choices = resolve(target, active, previous)
  if (choices.length !== 1)
    return say(
      choices.length
        ? 'Several tasks match. Repeat your command with a number from this list.'
        : 'I couldn’t identify one active task. Use its title or ask for a list first.',
      choices,
    )
  const task = choices[0]
  const base = { version, task_id: task.id, revision: task.revision }
  const name = '“' + task.title + '”'
  if (snooze) {
    const wake = time(snooze[2], now)
    if (!wake)
      return {
        ...say('When should ' + name + ' return? Give a future time such as tomorrow at 9 AM.', choices),
        retry: 'Snooze the first task until',
        day: snooze[2].match(/^until (today|tomorrow)\b/i)?.[1],
      }
    if (task.due && wake >= Date.parse(task.due))
      return say('Choose a time before the deadline or correct the deadline first.', choices)
    return preview('Snooze ' + name + ' until ' + display(wake) + '.', {
      ...base,
      action: 'snooze',
      wake: new Date(wake).toISOString(),
    })
  }
  const intent = (done?.[2] ?? direct![1]).toLowerCase()
  if (['important', 'prioritize', 'prioritise'].includes(intent))
    return preview('Mark ' + name + ' important.', {
      ...base,
      action: 'edit',
      title: task.title,
      important: true,
    })
  if (['useful now', 'later', 'irrelevant', 'incorrect'].includes(intent))
    return preview('Rate ' + name + ' as ' + intent + '. This replaces its previous rating.', {
      ...base,
      action: 'rate',
      feedback: intent === 'useful now' ? 'now' : (intent as 'later' | 'irrelevant' | 'incorrect'),
    })
  return preview('Mark ' + name + ' complete and stop its reminders.', { ...base, action: 'complete' })
}
