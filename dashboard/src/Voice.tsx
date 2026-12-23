import { useEffect, useRef, useState } from 'react'
import { Mic, Square, Volume2 } from 'lucide-react'
import { levelOf, roomNoise, utterance } from './utterance'

type Job = {
  controller: AbortController
  context: AudioContext
  stream?: MediaStream
  timer?: number
  followTimer?: number
  release?: () => void
}

function close(job: Job) {
  clearTimeout(job.timer)
  clearTimeout(job.followTimer)
  job.stream?.getTracks().forEach((track) => track.stop())
  if (job.context.state !== 'closed') void job.context.close()
}

export function useVoice(
  token: string,
  disabled: boolean,
  draft: string,
  setDraft: (value: string) => void,
  reply?: string,
  ask?: (
    question: string,
    signal: AbortSignal,
  ) => Promise<{ text: string; stopAfter: boolean; follow?: boolean } | undefined>,
  review = false,
) {
  const current = useRef<Job | null>(null)
  const latestAsk = useRef(ask)
  useEffect(() => {
    latestAsk.current = ask
  }, [ask])
  const [handsFree, setHandsFree] = useState(false)
  const [quick, setQuick] = useState(false)
  const [phase, setPhase] = useState<'idle' | 'starting' | 'listening' | 'processing' | 'speaking'>('idle')
  const [note, setNote] = useState('')
  const holding = phase === 'starting' || phase === 'listening'
  const capturing = handsFree || holding || phase === 'processing'

  function stop(message = '') {
    const job = current.current
    current.current = null
    if (job) {
      job.controller.abort()
      close(job)
    }
    setPhase('idle')
    setHandsFree(false)
    setQuick(false)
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

  async function post(job: Job, body: string | Blob, wake = false, follow = false) {
    const speak = typeof body === 'string'
    const res = await fetch('/api/voice/' + (speak ? 'speak' : wake ? 'wake' : 'listen'), {
      method: 'POST',
      body,
      signal: job.controller.signal,
      headers: {
        'X-Vigil': token,
        'Content-Type': speak ? 'text/plain' : 'application/octet-stream',
        ...(follow && { 'X-Vigil-Followup': '1' }),
      },
    })
    if (!res.ok) {
      const error = await res.json()
      if (current.current === job) stop(error.detail || 'Try again or use text chat.')
      throw new Error()
    }
    return res
  }

  async function play(job: Job, text: string, ended: () => void) {
    const response = await post(job, text)
    const context = job.context
    const buffer = await context.decodeAudioData(await response.arrayBuffer())
    if (current.current !== job) return
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    source.onended = () => {
      if (current.current === job) ended()
    }
    source.start()
  }

  function listenForWake(job: Job, node: AudioWorkletNode) {
    const track = job.stream!.getAudioTracks()[0]
    const ready = 'Listening for “Hey Vigil” · Esc to stop'
    let noise: ReturnType<typeof roomNoise>
    track.onended = () => {
      if (current.current === job) stop('Microphone disconnected.')
    }
    job.timer = window.setTimeout(() => stop('Hands-free ended after five minutes.'), 300000)
    function arm(message = ready, follow = false) {
      if (current.current !== job) return
      const until = follow ? performance.now() + 8000 : 0
      let eligible = false
      setNote(follow ? 'Follow-up open for 8 seconds · Ask about an item without “Hey Vigil”' : message)
      if (follow) job.followTimer = window.setTimeout(() => setNote(ready), 8000)
      const collect = utterance(noise, () => {
        eligible = performance.now() < until
        clearTimeout(job.followTimer)
        setNote('Hearing speech… Pause after your question.')
      })
      track.enabled = true
      node.port.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
        if (current.current !== job) return
        const clip = collect(data)
        if (clip === undefined) return
        node.port.onmessage = null
        track.enabled = false
        if (!clip) return arm()
        void respond(clip, eligible)
      }
    }
    async function respond(clip: Blob, follow: boolean) {
      try {
        setNote(follow ? 'Checking follow-up locally…' : 'Checking for “Hey Vigil” locally…')
        const res = await post(job, clip, true, follow)
        const { action, question } = await res.json()
        if (current.current !== job) return
        if (action === 'stop') return stop('Hands-free off.')
        if (action === 'repeat') return arm('Say “Hey Vigil” and your question together.')
        if (action !== 'ask' || !question) return arm(ready + ' · Last clip ignored')
        setNote('Microphone paused · Getting your answer…')
        const result = await latestAsk.current?.(question, job.controller.signal)
        if (current.current !== job) return
        if (!result) return stop('Hands-free paused. Try again.')
        setNote('Microphone paused · Speaking…')
        await play(job, result.text, () =>
          result.stopAfter
            ? stop('Hands-free off. Review your change.')
            : window.setTimeout(() => arm(ready, quick && result.follow), 350),
        )
      } catch {
        if (current.current === job) stop('Hands-free interrupted. Try hold to talk.')
      }
    }
    setNote('Checking room noise… Wait for Listening.')
    const levels: number[] = []
    node.port.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
      if (current.current !== job) return
      levels.push(levelOf(new Int16Array(data)))
      if (levels.length === 90) {
        levels.sort((a, b) => a - b)
        noise = roomNoise(levels[36])
        arm()
      }
    }
  }

  async function start(speak = false, wake = false) {
    if (disabled || current.current || (!speak && (draft || review))) return
    setNote('')
    let job: Job
    try {
      job = { controller: new AbortController(), context: new AudioContext({ sampleRate: 16000 }) }
    } catch {
      stop('Audio is unavailable in this browser. Use text chat.')
      return
    }
    current.current = job
    setHandsFree(wake)
    const context = job.context
    setPhase(speak ? 'speaking' : 'starting')
    try {
      await context.resume()
      if (current.current !== job) return
      if (speak && reply) {
        return await play(job, reply, () => stop())
      }
      await context.audioWorklet.addModule('/capture.js')
      if (current.current !== job) return
      job.stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, ...(wake && { noiseSuppression: true, echoCancellation: true }) },
      })
      if (current.current !== job) return close(job)
      const node = new AudioWorkletNode(context, 'capture')
      if (wake) {
        context.createMediaStreamSource(job.stream).connect(node).connect(context.destination)
        setPhase('idle')
        return listenForWake(job, node)
      }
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
        disabled={review || handsFree || (!holding && (disabled || !!draft || phase !== 'idle'))}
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
      <button
        type="button"
        className="secondary talk"
        aria-pressed={handsFree}
        disabled={!handsFree && (disabled || review || !!draft || phase !== 'idle')}
        onClick={() => (handsFree ? stop('Hands-free off.') : void start(false, true))}
      >
        {handsFree ? (
          <>
            <Square /> Stop listening
          </>
        ) : (
          'Enable hands-free'
        )}
      </button>
      <button
        type="button"
        className="secondary talk"
        aria-pressed={quick}
        disabled={disabled || review || handsFree || !!draft || phase !== 'idle'}
        onClick={() => setQuick(!quick)}
      >
        Quick follow-ups {quick ? 'on' : 'off'}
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
      <small className="wakeHint">
        Say “Hey Vigil, what needs review?” in one breath. Hands-free listens for five minutes in this tab.
        Nearby speech is transcribed locally. Matching questions send automatically and replies play aloud.{' '}
        Quick follow-ups let anyone nearby ask about a listed item without “Hey Vigil” for 8 seconds after a
        reply. Changes still need the wake phrase and a click.
      </small>
    </div>
  )
  return { controls, capturing, stop }
}
