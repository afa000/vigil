import { useEffect, useRef, useState } from 'react'
import { Mic, Square, Volume2 } from 'lucide-react'

type Job = {
  controller: AbortController
  context: AudioContext
  stream?: MediaStream
  timer?: number
  release?: () => void
}

function close(job: Job) {
  clearTimeout(job.timer)
  job.stream?.getTracks().forEach((track) => track.stop())
  if (job.context.state !== 'closed') void job.context.close()
}

export function useVoice(
  token: string,
  disabled: boolean,
  draft: string,
  setDraft: (value: string) => void,
  reply?: string,
) {
  const current = useRef<Job | null>(null)
  const [phase, setPhase] = useState<'idle' | 'starting' | 'listening' | 'processing' | 'speaking'>('idle')
  const [note, setNote] = useState('')
  const holding = phase === 'starting' || phase === 'listening'
  const capturing = holding || phase === 'processing'

  function stop(message = '') {
    const job = current.current
    current.current = null
    if (job) {
      job.controller.abort()
      close(job)
    }
    setPhase('idle')
    setNote(message)
  }

  useEffect(() => {
    const cancel = () => {
      if (current.current) stop()
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') cancel()
    }
    window.addEventListener('blur', cancel)
    window.addEventListener('keydown', escape)
    document.addEventListener('visibilitychange', cancel)
    return () => {
      window.removeEventListener('blur', cancel)
      window.removeEventListener('keydown', escape)
      document.removeEventListener('visibilitychange', cancel)
      cancel()
    }
  }, [])

  async function post(job: Job, body: string | Blob) {
    const speak = typeof body === 'string'
    const res = await fetch('/api/voice/' + (speak ? 'speak' : 'listen'), {
      method: 'POST',
      body,
      signal: job.controller.signal,
      headers: { 'X-Vigil': token, 'Content-Type': speak ? 'text/plain' : 'application/octet-stream' },
    })
    if (!res.ok) {
      const error = await res.json()
      if (current.current === job) stop(error.detail || 'Try again or use text chat.')
      throw new Error()
    }
    return res
  }

  async function start(speak = false) {
    if (disabled || current.current || (!speak && draft)) return
    setNote('')
    let job: Job
    try {
      job = { controller: new AbortController(), context: new AudioContext({ sampleRate: 16000 }) }
    } catch {
      stop('Audio is unavailable in this browser. Use text chat.')
      return
    }
    current.current = job
    const context = job.context
    setPhase(speak ? 'speaking' : 'starting')
    try {
      await context.resume()
      if (current.current !== job) return
      if (speak && reply) {
        const response = await post(job, reply)
        const buffer = await context.decodeAudioData(await response.arrayBuffer())
        if (current.current !== job) return
        const source = context.createBufferSource()
        source.buffer = buffer
        source.connect(context.destination)
        source.onended = () => {
          if (current.current === job) stop()
        }
        source.start()
        return
      }
      await context.audioWorklet.addModule('/capture.js')
      if (current.current !== job) return
      job.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } })
      if (current.current !== job) return close(job)
      const node = new AudioWorkletNode(context, 'capture')
      const chunks: ArrayBuffer[] = []
      let size = 0
      const finish = async () => {
        if (current.current !== job || !job.release) return
        job.release = undefined
        node.port.close()
        close(job)
        if (size < 6400) return stop('Hold longer and speak after Listening appears.')
        setPhase('processing')
        try {
          const response = await post(job, new Blob(chunks))
          const { transcript, recognizer } = await response.json()
          if (current.current !== job) return
          setDraft(transcript)
          const engine = recognizer === 'whisper' ? 'Whisper' : 'Windows speech'
          stop(engine + ' · Check your words before sending.')
        } catch {
          if (current.current === job) stop('Could not transcribe. Try typing instead.')
        }
      }
      node.port.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
        const chunk = data.slice(0, 384000 - size)
        size += chunk.byteLength
        chunks.push(chunk)
        if (size >= 384000) void finish()
      }
      context.createMediaStreamSource(job.stream).connect(node).connect(context.destination)
      job.release = finish
      job.timer = window.setTimeout(finish, 12000)
      setPhase('listening')
    } catch {
      if (current.current === job)
        stop(
          speak
            ? 'Playback unavailable. Read the reply above.'
            : 'Check microphone permission and try again.',
        )
    }
  }

  function release() {
    if (current.current?.release) current.current.release()
    else if (phase === 'starting') stop('Once microphone access is allowed, hold again.')
  }
  const controls = (
    <div className="voice">
      <button
        type="button"
        className="secondary talk"
        disabled={!holding && (disabled || !!draft || phase !== 'idle')}
        aria-pressed={holding}
        onPointerDown={(e) => {
          if (!e.isPrimary || e.button !== 0) return
          e.currentTarget.setPointerCapture(e.pointerId)
          void start()
        }}
        onPointerUp={(e) => {
          if (e.isPrimary) release()
        }}
        onPointerCancel={() => stop()}
        onLostPointerCapture={() => {
          if (current.current?.release) stop()
        }}
        onContextMenu={(e) => e.preventDefault()}
        onKeyDown={(e) => {
          if (e.key === ' ' || e.key === 'Enter') {
            e.preventDefault()
            if (!e.repeat) void start()
          }
        }}
        onKeyUp={(e) => {
          if (e.key === ' ' || e.key === 'Enter') release()
        }}
        onBlur={() => {
          if (holding) stop()
        }}
      >
        <Mic /> Hold to talk
      </button>
      {reply && (
        <button
          className="secondary"
          disabled={disabled || capturing}
          onClick={() => (phase === 'speaking' ? stop() : void start(true))}
        >
          {phase === 'speaking' ? (
            <>
              <Square /> Stop speaking
            </>
          ) : (
            <>
              <Volume2 /> Read reply
            </>
          )}
        </button>
      )}
      <small role="status">
        {phase === 'listening'
          ? 'Listening… Release to review · Esc to cancel'
          : phase === 'starting'
            ? 'Starting microphone…'
            : phase === 'processing'
              ? 'Transcribing locally…'
              : phase === 'speaking'
                ? 'Reading the latest reply…'
                : note ||
                  (draft ? 'Clear the question to use voice.' : 'Local English speech · 12 seconds max')}
      </small>
    </div>
  )
  return { controls, capturing, stop }
}
