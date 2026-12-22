// 16 kHz mono. Keep the start of a word even when its first sound is quiet.
export function levelOf(samples: Int16Array) {
  let power = 0
  for (const sample of samples) power += sample * sample
  return Math.sqrt(power / samples.length)
}

export function utterance(floor: number, started: () => void) {
  const preRoll: ArrayBuffer[] = []
  const frames: ArrayBuffer[] = []
  let buffered = 0
  let total = 0
  let voiced = 0
  let quiet = 0
  let peak = 0
  return (data: ArrayBuffer) => {
    const samples = new Int16Array(data)
    const level = levelOf(samples)
    // Allow room noise and isolated clicks during the pause after speech.
    const loud = level > Math.max(300, floor * 2.4, peak * 0.15)
    if (!frames.length) {
      preRoll.push(data)
      buffered += samples.length
      while (buffered > 4800) buffered -= preRoll.shift()!.byteLength / 2
      if (!loud) {
        floor = 0.99 * floor + 0.01 * level
        voiced = Math.max(0, voiced - samples.length)
        return
      }
      voiced += samples.length
      if (voiced < 640) return
      frames.push(...preRoll)
      total = buffered
      started()
      return
    }
    frames.push(data.slice(0, (192000 - total) * 2))
    total += samples.length
    peak = Math.max(peak * 0.998, level)
    if (loud) voiced += samples.length
    quiet = loud ? Math.max(0, quiet - 8 * samples.length) : quiet + samples.length
    if (quiet >= 12800 || total >= 192000) {
      // A click or a continuous 12-second noise should never submit a partial question.
      return voiced >= 2400 && total < 192000 ? new Blob(frames) : null
    }
  }
}
