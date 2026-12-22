import { expect, test } from '@playwright/test'
import { plan } from '../src/plan'
import { preferences } from '../src/preferences'
import type { Saved } from '../src/SavedTasks'

const now = new Date(2030, 0, 1, 8).getTime()
const at = (minutes: number) => new Date(now + minutes * 60000).toISOString()
const task = (id: string, due: number | null, minutes: number | null = null, important = false): Saved => ({
  id,
  title: id,
  action: id,
  revision: 1,
  due: due === null ? null : at(due),
  minutes,
  important,
  wake: null,
  state: 'active',
})

test('two explicit ratings transfer to a new task of the same kind only', () => {
  const history = [1, 2].map((i) => ({
    ...task('old' + i, null),
    action: 'paperwork',
    state: 'done' as const,
    feedback: 'now' as const,
  }))
  const newTask = { ...task('unseen', 240), action: 'paperwork' }
  const other = task('other', 125)
  const tasks = [other, newTask, ...history]
  expect(preferences(history.slice(0, 1))(newTask).score).toBe(0)
  expect(preferences(history)(newTask).score).toBe(0.25)
  expect(preferences(history)(other).score).toBe(0)
  expect(plan(tasks, now).upcoming[0].task.id).toBe('other')
  expect(plan(tasks, now, true).upcoming[0].task.id).toBe('unseen')
  expect(preferences([history[0], { ...history[1], feedback: 'incorrect' }])(newTask).score).toBe(0)
  expect(preferences([history[0], { ...history[1], feedback: 'later' }])(newTask).score).toBe(0)
})

test('preferences preserve urgent order, importance and deadline feasibility', () => {
  const tasks = [
    { ...task('a', 20), feedback: 'irrelevant' as const },
    { ...task('b', 40), feedback: 'now' as const },
    task('c', 160, null, true),
    { ...task('d', 130), feedback: 'now' as const },
  ]
  expect(plan(tasks, now, true).upcoming.map((r) => r.task.id)).toEqual(['a', 'b', 'c', 'd'])
  const guarded = plan([task('short', 125, 10), { ...task('long', 300, 150), feedback: 'now' }], now, true)
  expect(guarded.guarded).toBe(true)
  expect(guarded.upcoming[0].task.id).toBe('short')
})

test('latest start leads in the next hour, then importance within a time band', () => {
  const tasks = [
    task('slot', 60, 5, true),
    task('assessment', 75, 50),
    task('form', 150),
    task('project', 210, 15, true),
    task('later', 1441, null, true),
  ]
  expect(plan(tasks, now).upcoming.map((r) => r.task.id)).toEqual([
    'assessment',
    'slot',
    'project',
    'form',
    'later',
  ])
  expect(plan(tasks, now + 65 * 60000).upcoming[0].task.id).toEqual('assessment')
})

test('deadline order avoids blocking a quick confirmation behind a long assessment', () => {
  const result = plan([task('assessment', 120, 90), task('slot', 75, 10)], now)
  expect(result.protect).toBe(true)
  expect(result.upcoming.map((r) => r.task.id)).toEqual(['slot', 'assessment'])
  expect(result.beginBy).toBe(now + 20 * 60000)
  expect(result.shortfall).toBe(0)
  expect(plan([task('unknown', 75)], now).beginBy).toBeNull()
})

test('review, wake and midnight boundaries use the local calendar', () => {
  const tasks = [
    task('past', 0),
    task('no date', null),
    task('midnight', 960),
    task('today', 959),
    { ...task('wake', 45), wake: at(1) },
    { ...task('done', 5), state: 'done' as const },
    { ...task('dismissed', 3), state: 'dismissed' as const },
  ]
  const result = plan(tasks, now)
  expect(result.today).toBe(1)
  expect(result.snoozed).toBe(1)
  expect(result.review.map((t) => t.id)).toEqual(['past', 'no date'])
  expect(result.upcoming.map((r) => r.task.id)).toEqual(['today', 'midnight'])
  expect(plan(tasks, now + 60000).upcoming[0].task.id).toBe('wake')
  expect(plan(tasks, now + 960 * 60000).today).toBe(0)
})

test('overlap warning uses the largest cumulative deficit even beyond the top three', () => {
  const result = plan(
    [task('a', 30, 20), task('b', 40, 15), task('c', 50, 15), task('d', 60, 30), task('unknown', 90)],
    now,
  )
  expect(result.shortfall).toBe(20)
  expect(result.conflictAt).toBe(now + 3600000)
  expect(plan([task('a', 30, 30), task('b', 60, 30)], now).shortfall).toBe(0)
})
