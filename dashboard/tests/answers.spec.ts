import { expect, test } from '@playwright/test'
import { answer } from '../src/answers'
import type { Session } from '../src/LiveInbox'
const now = new Date(2031, 1, 10, 9).getTime()
const at = (m: number) => new Date(now + 60000 * m).toISOString()
const session: Session = {
  configured: false,
  connected: false,
  version: 1,
  expires: 0,
  labels: {},
  preview: null,
  paused: false,
  tasks: [-5, null, 40, 180, 240, 300].map((m, i) => ({
    title: 'Task ' + i,
    id: String(i),
    action: 'Task ' + i,
    state: 'active',
    due: m === null ? null : at(m),
    minutes: 20,
    wake: i === 5 ? at(30) : null,
    revision: 1,
  })),
}
test('answers and follow-ups reference the same saved tasks', () => {
  const initial = answer(session, 'I have 15 minutes', 'plan', undefined, now)
  expect(initial.text).toContain('partial session')
  expect(initial.refs.map((r) => r.task?.id)).toEqual(['2', '3', '4'])
  expect(answer(session, 'Why the second one?', 'why', initial, now).refs[0].task?.id).toBe('3')
  expect(answer(session, 'Why #99?', 'why', initial, now).text).toContain('outside')
  expect(answer(session, 'Why?', 'why', undefined, now).refs).toHaveLength(0)
  expect(answer(session, '', 'overdue', undefined, now).refs).toHaveLength(1)
  expect(answer(session, '', 'risk', undefined, now).refs).toHaveLength(3)
  expect(answer(session, '', 'today', undefined, now).refs).toHaveLength(3)
  expect(answer(session, '', 'snoozed', undefined, now).refs).toHaveLength(1)
  expect(answer(session, '', 'review', undefined, now).refs).toHaveLength(2)
  const review = answer(session, '', 'review', undefined, now)
  expect(answer(structuredClone(session), 'Why that one?', 'why', review, now).text).toContain(
    'deadline check',
  )
})
test('preferences are opt-in and preview proposals stay separate', () => {
  const tasks = session.tasks!.map((t) => (t.id === '4' ? { ...t, feedback: 'now' as const } : t))
  const current = { ...session, tasks }
  expect(answer(current, '', 'preferences', undefined, now).refs[1].task?.id).toBe('4')
  expect(answer(current, '', 'plan', undefined, now).refs[1].task?.id).toBe('3')
  const preview = {
    label: 'test',
    days: 7,
    checked: at(0),
    count: 2,
    threads: 2,
    items: [],
    groups: [{ action: 'Check form', method: 'model' as const, indices: [0, 1], state: 'Likely repeat' }],
  }
  const empty = { ...session, tasks: [], preview }
  expect(answer(empty, '', 'inbox').refs[0].task).toBeUndefined()
  expect(answer(empty, '', 'plan').refs).toEqual([])
  expect(answer(empty, '', 'help').text).toContain('can’t send')
})
