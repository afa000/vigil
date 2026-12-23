import { expect, test } from '@playwright/test'
import { answer } from '../src/answers'
import { propose } from '../src/taskCommands'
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
  expect(answer(structuredClone(session), 'Why the first one?', 'why', review, now).text).toContain(
    'deadline check',
  )
})
test('a selection keeps the list order, including for confirmed command previews', () => {
  const list = answer(session, '', 'review', undefined, now)
  const ambiguous = answer(session, 'When is it due?', 'why', list, now)
  expect(ambiguous.text).toContain('Which item')
  const second = answer(session, 'What about the second one?', 'why', ambiguous, now)
  const due = answer(session, 'When is it due?', 'why', second, now)
  expect(due.text).toContain('Item 2. No confirmed deadline')
  expect(due.refs[0].task?.id).toBe('1')
  expect(propose(session, 'Mark it done', due, now)?.command?.task_id).toBe('1')
  expect(propose(session, 'Mark the first task done', due, now)?.command?.task_id).toBe('0')
  const first = answer(session, 'What about the previous one?', 'why', due, now)
  expect(answer(session, 'Is it overdue?', 'why', first, now).text).toContain('deadline passed')
  expect(answer(session, 'How long will it take?', 'why', first, now).text).toContain('20 minutes')
  expect(answer(session, 'What about the next one?', 'why', first, now).refs).toEqual(second.refs)
  expect(answer(session, 'Show the list again', 'why', first, now).refs).toEqual(list.refs)
  expect(answer(session, 'What about the next one?', 'why', second, now).text).toContain('outside')
  const changed = structuredClone(session)
  changed.tasks![1].revision++
  expect(answer(changed, 'Is it important?', 'why', second, now).text).toContain('changed')
  expect(propose(changed, 'Mark it done', second, now)?.command).toBeUndefined()
  const fresh = answer(session, '', 'snoozed', second, now)
  expect(answer(session, 'Is it snoozed?', 'why', fresh, now).text).toContain('Snoozed until')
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
  const detail = answer(session, 'When is it due?', 'why', answer(empty, '', 'inbox'), now)
  expect(detail.text).toContain('proposal')
  expect(propose(session, 'Mark it done', detail, now)?.command).toBeUndefined()
  expect(answer(empty, '', 'plan').refs).toEqual([])
  expect(answer(empty, '', 'help').text).toContain('can’t send')
})
