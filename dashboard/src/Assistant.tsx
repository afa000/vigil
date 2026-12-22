import { useEffect, useRef, useState } from 'react'
import { MessagesSquare, Send } from 'lucide-react'
import { answer, type Answer } from './answers'
import type { Session } from './LiveInbox'
import type { Saved } from './SavedTasks'
import { labels, type Rating } from './preferences'
import { Modal } from './ui'
import { useVoice } from './Voice'

type Turn = { question: string; response: Answer; topic: string; method: string }
type Props = {
  session: Session
  token: string
  busy: boolean
  rate: (task: Saved, feedback: Rating) => void
}
export default function Assistant({ session, token, busy, rate }: Props) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [issue, setIssue] = useState('')
  const [confirmation, setConfirmation] = useState<{ task: Saved; rating: Rating }>()
  const request = useRef<AbortController | null>(null)
  const log = useRef<HTMLDivElement>(null)
  const last = turns.at(-1)
  const voice = useVoice(token, busy || pending, draft, setDraft, last?.response.text, ask)
  useEffect(() => () => request.current?.abort(), [])
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [turns, pending])
  function clear() {
    voice.stop()
    request.current?.abort()
    setTurns([])
    setPending(false)
    setDraft('')
    setIssue('')
  }
  async function ask(value: string, handsFree?: AbortSignal): Promise<string | undefined> {
    const question = value.trim()
    if (!question || pending || busy || (!handsFree && voice.capturing)) return
    if (!handsFree) voice.stop()
    const controller = new AbortController()
    const cancel = () => {
      controller.abort()
      setPending(false)
    }
    handsFree?.addEventListener('abort', cancel)
    request.current = controller
    setPending(true)
    setIssue('')
    setDraft('')
    try {
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Vigil': token },
        body: JSON.stringify({ question, previous: last?.topic }),
        signal: controller.signal,
      })
      if (!res.ok) throw new Error()
      const { topic, method } = await res.json()
      if (controller.signal.aborted) return
      const response = answer(session, question, topic, last?.response)
      setTurns([...turns.slice(-7), { question, response, topic, method }])
      return response.text
    } catch {
      if (!controller.signal.aborted) {
        setIssue('Could not reach Vigil. Refresh the dashboard and try again.')
        setDraft(question)
      }
    } finally {
      handsFree?.removeEventListener('abort', cancel)
      if (!controller.signal.aborted) setPending(false)
    }
  }
  function jump(id: string) {
    const row = document.getElementById(id)
    row?.focus({ preventScroll: true })
    row?.scrollIntoView({ block: 'center' })
  }
  return (
    <section aria-label="Ask Vigil" className="card inboxBox assistant">
      <div className="spread">
        <h2>
          <MessagesSquare />
          Ask Vigil
        </h2>
        {(last || pending || draft || issue || voice.capturing) && (
          <button className="link" onClick={clear}>
            Clear chat
          </button>
        )}
      </div>
      {!last && !pending && <p>Planning a game tonight? Ask what needs attention before you play.</p>}
      <div role="log" aria-label="Conversation" ref={log}>
        {turns.map((turn, i) => (
          <div className="turn" key={i}>
            <p className="question">{turn.question}</p>
            <small>Vigil · {turn.method === 'Gemma' ? 'Local Gemma' : 'Local rules'}</small>
            <p>{turn.response.text}</p>
            {turn.response.refs.length > 0 && (
              <ol>
                {turn.response.refs.map((r, j) => (
                  <li key={j}>
                    <button
                      className="link"
                      onClick={() => jump(r.task ? 'saved-' + r.task.id : 'mail-preview')}
                    >
                      {r.title}
                    </button>
                    <small>{r.detail}</small>
                    {turn === last && r.task && (
                      <button
                        className="link"
                        disabled={busy || pending || voice.capturing}
                        onClick={() =>
                          setConfirmation({ task: r.task!, rating: r.task?.feedback ?? 'now' })
                        }
                      >
                        Rate this task
                      </button>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </div>
        ))}
        {pending && <p>Checking your question locally…</p>}
      </div>
      {issue && <p role="alert">{issue}</p>}
      <div className="suggestions">
        {[
          ...(last?.response.refs.length ? ['Why that one?'] : []),
          'What should I do next?',
          'What’s at risk?',
          session.preview ? 'What did my emails say?' : 'How does feedback affect my list?',
        ].map((q) => (
          <button
            className="secondary"
            key={q}
            disabled={pending || busy || voice.capturing}
            onClick={() => ask(q)}
          >
            {q}
          </button>
        ))}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void ask(draft)
        }}
      >
        <input
          aria-label="Ask a question"
          autoComplete="off"
          maxLength={500}
          value={draft}
          disabled={pending || voice.capturing}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="I have 30 minutes. Where should I start?"
        />
        <button
          className="primary"
          aria-label="Send question"
          disabled={pending || busy || voice.capturing || !draft.trim()}
        >
          <Send />
        </button>
      </form>
      {voice.controls}
      <small>
        Only your question and the previous topic go to local Gemma. Rules take over if unavailable. Chat
        stays in this view and clears on reload or when tasks or the preview change.
      </small>
      {confirmation && (
        <Modal title="Save feedback?" close={() => setConfirmation(undefined)}>
          <p>{confirmation.task.title}</p>
          <label>
            Feedback{' '}
            <select
              aria-label="Feedback choice"
              value={confirmation.rating}
              onChange={(e) => setConfirmation({ ...confirmation, rating: e.target.value as Rating })}
            >
              {(Object.keys(labels) as Rating[]).map((r) => (
                <option value={r} key={r}>
                  {labels[r]}
                </option>
              ))}
            </select>
          </label>
          <p>
            This replaces any previous rating on this computer and clears this conversation. Deadlines and
            notifications stay unchanged.
          </p>
          <div className="actions">
            <button className="secondary" onClick={() => setConfirmation(undefined)}>
              Cancel
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                rate(confirmation.task, confirmation.rating)
                setConfirmation(undefined)
              }}
            >
              Save feedback
            </button>
          </div>
        </Modal>
      )}
    </section>
  )
}
