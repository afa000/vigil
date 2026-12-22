import { test, expect } from '@playwright/test'
import { utterance } from '../src/utterance'

const frame = (level: number) => new Int16Array(128).fill(level).buffer

test('room noise and an isolated click do not prevent an end of speech', async () => {
  let starts = 0
  const collect = utterance(650, () => starts++)
  for (let i = 0; i < 150; i++) expect(collect(frame(710))).toBeUndefined()
  expect(starts).toBe(0)
  for (let i = 0; i < 80; i++) collect(frame(5800))
  expect(starts).toBe(1)
  let clip
  for (let i = 0; i < 120 && !clip; i++) clip = collect(frame(i === 65 ? 3000 : 700))
  expect(clip).toBeInstanceOf(Blob)
  expect(clip!.size).toBeLessThan(384000)
})

test('brief clicks and continuous sound do not submit a question', () => {
  const click = utterance(30, () => {})
  for (let i = 0; i < 8; i++) click(frame(5000))
  let result
  for (let i = 0; i < 100; i++) result = click(frame(0))
  expect(result).toBeNull()
  const noise = utterance(30, () => {})
  for (let i = 0; i < 1500; i++) result = noise(frame(3000))
  expect(result).toBeNull()
})
