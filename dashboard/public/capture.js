// The context resamples to 16 kHz. Leave the output silent.
class Capture extends AudioWorkletProcessor {
  process(inputs) {
    const samples = inputs[0]?.[0]
    if (samples) {
      const pcm = Int16Array.from(samples, (v) => Math.max(-32768, Math.min(32767, v * 32768)))
      this.port.postMessage(pcm.buffer, [pcm.buffer])
    }
    return true
  }
}
registerProcessor('capture', Capture)
