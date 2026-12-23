import { test, expect } from '@playwright/test'
import { propose } from '../src/taskCommands'
import { answer } from '../src/answers'
import type { Session } from '../src/LiveInbox'
import type { Saved } from '../src/SavedTasks'

const now = new Date(2031, 1, 10, 9).getTime()
const at = (minutes: number) => new Date(now + minutes * 60000).toISOString()
const tasks: Saved[] = ['Portfolio application', 'Summer application', 'Practice'].map((title, i) => ({
  title,
  action: title,
  id: String(i),
  revision: 2,
  state: 'active',
  due: i === 2 ? at(60) : null,
  wake: null,
}))
const session: Session = {
  connected: false,
  configured: false,
  paused: false,
  labels: {},
  version: 3,
  expires: 0,
  preview: null,
  tasks,
}

test('commands refer to the last answer and require an exact current revision', () => {
  const list = answer(session, '', 'review', undefined, now)
  const target = list.refs[1].task!
  const command = propose(session, 'Mark the second task as important.', list, now)?.command
  expect(command).toEqual({
    action: 'edit',
    task_id: target.id,
    revision: 2,
    title: target.title,
    important: true,
    version: 3,
  })
  const stale = structuredClone(session)
  stale.tasks!.forEach((t) => t.revision++)
  expect(propose(stale, 'Complete the second one', list, now)?.command).toBeUndefined()
  expect(propose(session, 'Complete that task', list, now)?.command).toBeUndefined()
  const one = answer(session, 'Why the second one?', 'why', list, now)
  expect(propose(session, 'Mark that task as completed', one, now)?.command?.task_id).toBe(target.id)
  expect(propose(session, 'Mark it useful now', one, now)?.command?.feedback).toBe('now')
  expect(propose(session, 'Mark it as later', one, now)?.command?.feedback).toBe('later')
})

test('ask for clarification instead of choosing an ambiguous task or time', () => {
  const choices = propose(session, 'Prioritize my application', undefined, now)!
  expect(choices.command).toBeUndefined()
  expect(choices.refs).toHaveLength(2)
  expect(propose(session, 'Prioritize number two', choices, now)?.command?.task_id).toBe('1')
  const unclear = propose(session, 'Remind me to send my resume tomorrow at 3', undefined, now)!
  expect(unclear.command).toBeUndefined()
  expect(propose(session, '3 PM', unclear, now)?.command?.due).toBe(at(30 * 60))
  expect(propose(session, 'Tomorrow at 3 PM', unclear, now)?.command).toEqual({
    action: 'remind',
    due: at(30 * 60),
    title: 'send my resume',
    version: 3,
  })
  expect(propose(session, 'Remind me to practice in twenty minutes.', undefined, now)?.command?.due).toBe(
    at(20),
  )
  expect(
    propose(session, 'Remind me to apply at Google tomorrow at 3 p.m.', undefined, now)?.command?.title,
  ).toBe('apply at Google')
  expect(propose(session, 'Remind me to prepare today at 8 AM', undefined, now)?.command).toBeUndefined()
  expect(propose(session, 'Remind me to practice in 1.5 hours', undefined, now)?.command).toBeUndefined()
})

test('snooze and focus respect time limits and settings', () => {
  const ask = (q: string) => propose(session, q, undefined, now)
  expect(ask('Snooze practice for thirty minutes')?.command?.wake).toBe(at(30))
  expect(ask('Snooze practice until 10 AM')?.command).toBeUndefined()
  const unclear = ask('Snooze practice until 5')
  expect(unclear?.command).toBeUndefined()
  expect(propose(session, '9:30 AM', unclear, now)?.command?.wake).toBe(at(30))
  expect(ask('Start gaming mode for two hours')?.command).toBeUndefined()
  const on = { ...session, monitor: { enabled: true } as Session['monitor'] }
  expect(propose(on, 'Start gaming mode for two hours', undefined, now)?.command).toEqual({
    action: 'focus_on',
    minutes: 120,
    version: 3,
  })
  expect(propose(on, 'Start gaming mode for 25 hours', undefined, now)?.command).toBeUndefined()
  expect(propose(on, 'End focus', undefined, now)?.command?.action).toBe('focus_off')
  for (const q of [
    'Confirm change',
    'Delete everything',
    'Do not complete practice',
    'Send an email',
    'What needs review?',
  ]) {
    expect(ask(q)).toBeUndefined()
  }
})
