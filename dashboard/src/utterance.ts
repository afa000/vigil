// 16 kHz mono. Keep the start of a word even when its first sound is quiet.
export function levelOf(samples: Int16Array) {
  let power = 0
  for (const sample of samples) power += sample * sample
  return Math.sqrt(power / samples.length)
}

// AudioWorklet supplies 128 samples (8 ms). Remember only levels across turns.
export function roomNoise(initial: number) {
  let floor = initial
  const levels: number[] = []
  return (level: number) => {
    levels.push(level)
    if (levels.length === 80) {
      const sorted = [...levels].sort((a, b) => a - b)
      levels.splice(0, 10)
      // A stable new sound, e.g. a fan switching on, can be much louder
      // than the initial calibration. Avoid learning varying speech as noise.
      if (sorted[72] <= sorted[8] * 1.55 + 60) floor = sorted[48]
      else if (sorted[12] < floor) floor = 0.7 * floor + 0.3 * sorted[12]
    }
    return floor
  }
}

export function utterance(noise: ReturnType<typeof roomNoise>, started: () => void) {
  const preRoll: ArrayBuffer[] = []
  const frames: ArrayBuffer[] = []
  let buffered = 0
  let total = 0
  let voiced = 0
  let quiet = 0
  let burst = 0
  let peak = 0
  return (data: ArrayBuffer) => {
    const samples = new Int16Array(data)
    const level = levelOf(samples)
    const floor = noise(level)
    // Once speech begins, quieter beats should not keep the clip open.
    const loud = level >= Math.max(250, floor * 1.85, peak * 0.2)
    if (!frames.length) {
      preRoll.push(data)
      buffered += samples.length
      while (buffered > 7200) buffered -= preRoll.shift()!.byteLength / 2
      if (!loud) {
        voiced = Math.max(0, voiced - samples.length)
        return
      }
      voiced += samples.length
      if (voiced < 640) return
      peak = level
      frames.push(...preRoll)
      total = buffered
      started()
      return
    }
    frames.push(data.slice(0, (192000 - total) * 2))
    total += samples.length
    // Ignore short transients during a pause. Only a sustained burst
    // restarts the pause timer or changes the speech-level estimate.
    burst = loud ? Math.min(512, burst + samples.length) : Math.max(0, burst - samples.length * 2)
    if (burst >= 512) {
      peak = Math.max(peak * 0.999, level)
      voiced += samples.length
      quiet = 0
    } else {
      quiet += samples.length
    }
    if (total >= 10240 && peak <= floor * 1.85) return null
    if (quiet >= 12800 || total >= 192000) {
      // A click or a continuous 12-second noise should never submit a partial question.
      return voiced >= 2400 && total < 192000 ? new Blob(frames) : null
    }
  }
}
