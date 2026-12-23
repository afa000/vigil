import { test, expect } from '@playwright/test'
import { roomNoise, utterance } from '../src/utterance'

const frame = (level: number) => new Int16Array(128).fill(level).buffer

test('room noise and an isolated click do not prevent an end of speech', async () => {
  let starts = 0
  const collect = utterance(roomNoise(650), () => starts++)
  for (let i = 0; i < 150; i++) expect(collect(frame(710))).toBeUndefined()
  expect(starts).toBe(0)
  for (let i = 0; i < 80; i++) collect(frame(i % 2 ? 5800 : 3100))
  expect(starts).toBe(1)
  let clip
  for (let i = 0; i < 120 && !clip; i++) clip = collect(frame(i === 65 ? 3000 : 700))
  expect(clip).toBeInstanceOf(Blob)
  expect(clip!.size).toBeLessThan(384000)
})

test('brief clicks and continuous sound do not submit a question', () => {
  const click = utterance(roomNoise(30), () => {})
  for (let i = 0; i < 8; i++) click(frame(5000))
  let result
  for (let i = 0; i < 100; i++) result = click(frame(0))
  expect(result).toBeNull()
  const noise = utterance(roomNoise(30), () => {})
  result = undefined
  for (let i = 0; i < 1500 && result !== null; i++) result = noise(frame(3000))
  expect(result).toBeNull()
})

test('a fan can start after calibration without blocking the next two questions', () => {
  const noise = roomNoise(80)
  const clips: Blob[] = []
  let collect = utterance(noise, () => {})
  function feed(level: number) {
    const result = collect(frame(level))
    if (result === undefined) return
    if (result) clips.push(result)
    collect = utterance(noise, () => {})
  }
  for (let i = 0; i < 250; i++) feed(950 + (i % 3) * 35)
  expect(clips).toHaveLength(0)
  for (let turn = 1; turn <= 2; turn++) {
    for (let i = 0; i < 110; i++) feed(i % 2 ? 2300 : 4200)
    for (let i = 0; i < 150; i++) feed(i % 18 < 2 ? 9300 : 980)
    expect(clips).toHaveLength(turn)
  }
})

test('a fan starting during speech does not keep the microphone waiting', () => {
  const collect = utterance(roomNoise(90), () => {})
  for (let i = 0; i < 150; i++) collect(frame(i % 2 ? 6100 : 1800))
  let result
  for (let i = 0; i < 225 && result === undefined; i++) result = collect(frame(1300))
  expect(result).toBeInstanceOf(Blob)
})

test('a varied continuous clip is discarded at the limit', () => {
  const collect = utterance(roomNoise(40), () => {})
  for (let i = 0; i < 1499; i++) expect(collect(frame(i % 2 ? 6000 : 1200))).toBeUndefined()
  expect(collect(frame(6000))).toBeNull()
})

test('quieter beats after a question let the clip close', () => {
  const collect = utterance(roomNoise(95), () => {})
  for (let i = 0; i < 150; i++) collect(frame(i % 2 ? 6100 : 2300))
  let result
  for (let i = 0; i < 120 && result === undefined; i++) {
    result = collect(frame(i % 45 < 10 ? 950 : 150))
  }
  expect(result).toBeInstanceOf(Blob)
})
