import { useEffect, useRef, useState } from 'react'
import { MessagesSquare, Send } from 'lucide-react'
import { answer } from './answers'
import { propose, type Proposal, type Command } from './taskCommands'
import type { Session } from './LiveInbox'
import type { Saved } from './SavedTasks'
import { labels, type Rating } from './preferences'
import { Modal } from './ui'
import { useVoice } from './Voice'

type Turn = { question: string; response: Proposal; topic: string; method: string }
type Props = {
  session: Session
  token: string
  busy: boolean
  rate: (task: Saved, feedback: Rating) => void
  apply: (command: Command) => void
}
export default function Assistant({ session, token, busy, rate, apply }: Props) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [issue, setIssue] = useState('')
  const [confirmation, setConfirmation] = useState<{ task: Saved; rating: Rating }>()
  const request = useRef<AbortController | null>(null)
  const log = useRef<HTMLDivElement>(null)
  const last = turns.at(-1)
  const [change, setChange] = useState<Command>()
  const expires = useRef(0)
  const voice = useVoice(
    token,
    busy || pending,
    draft,
    setDraft,
    last?.response.command && !change ? undefined : last?.response.text,
    ask,
    !!change,
  )
  useEffect(() => {
    if (!change) return
    const timer = window.setTimeout(() => {
      setChange(undefined)
      setIssue('Change expired. Ask again to prepare a fresh preview.')
    }, 60000)
    return () => clearTimeout(timer)
  }, [change])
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
    setChange(undefined)
  }
  async function ask(value: string, handsFree?: AbortSignal) {
    const question = value.trim()
    if (!question || change || pending || busy || (!handsFree && voice.capturing)) return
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
      const local = propose(session, question, last?.response)
      if (local) {
        setTurns([...turns.slice(-7), { question, response: local, topic: '', method: 'command' }])
        expires.current = Date.now() + 60000
        setChange(local.command)
        return { text: local.text, stopAfter: !!local.command }
      }
      const res = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Vigil': token },
        body: JSON.stringify({ question, previous: last?.topic || undefined }),
        signal: controller.signal,
      })
      if (!res.ok) throw new Error()
      const { topic, method } = await res.json()
      if (controller.signal.aborted) return
      const response = answer(session, question, topic, last?.response)
      setTurns([...turns.slice(-7), { question, response, topic, method }])
      return { text: response.text, stopAfter: false, follow: response.refs.length > 0 }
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
      {!last && !pending && <p>Ask what needs attention or try “Remind me to practice in 20 minutes.”</p>}
      <div role="log" aria-label="Conversation" ref={log}>
        {turns.map((turn, i) => (
          <div className="turn" key={i}>
            <p className="question">{turn.question}</p>
            <small>
              Vigil ·{' '}
              {turn.method === 'Gemma'
                ? 'Local Gemma'
                : turn.method === 'command'
                  ? 'Task assistant'
                  : 'Local rules'}
            </small>
            <p>
              {turn.response.command ? 'Proposed change · ' + turn.response.summary : turn.response.text}
            </p>
            {turn.response.refs.length > 0 && (
              <ol start={(turn.response.selection?.index ?? 0) + 1}>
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
                        disabled={busy || pending || voice.capturing || !!change}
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
      {change && (
        <div className="preferencePanel" role="group" aria-label="Review task change">
          <strong>Review change</strong>
          <p>{last?.response.summary}</p>
          <small>Expires in one minute. Voice cannot confirm changes.</small>
          <div className="actions">
            <button
              className="secondary"
              onClick={() => {
                voice.stop()
                setChange(undefined)
                setIssue('Canceled. Nothing changed.')
              }}
            >
              Cancel change
            </button>
            <button
              className="primary"
              disabled={busy}
              onClick={() => {
                voice.stop()
                setChange(undefined)
                if (Date.now() >= expires.current) {
                  setIssue('Change expired. Please ask again.')
                  return
                }
                apply(change)
              }}
            >
              Confirm change
            </button>
          </div>
        </div>
      )}
      <div className="suggestions">
        {[
          ...(last?.response.refs.length === 1 ? ['Why that one?'] : []),
          ...(last?.response.refs.length === 1 && last.response.refs[0].task
            ? ['What’s its deadline?']
            : []),
          ...((last?.response.refs.length ?? 0) > 1 ? ['What about the second one?'] : []),
          ...(last?.response.selection ? ['Show the list again'] : []),
          'What should I do next?',
          'What’s at risk?',
          session.preview ? 'What did my emails say?' : 'How does feedback affect my list?',
        ].map((q) => (
          <button
            className="secondary"
            key={q}
            disabled={pending || busy || voice.capturing || !!change}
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
          disabled={pending || voice.capturing || !!change}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="I have 30 minutes. Where should I start?"
        />
        <button
          className="primary"
          aria-label="Send question"
          disabled={pending || busy || voice.capturing || !!change || !draft.trim()}
        >
          <Send />
        </button>
      </form>
      {voice.controls}
      <small>
        Task commands stay in the dashboard until confirmed. Questions and the previous topic can go to
        local Gemma. Chat stays in this view and clears on reload or when tasks or the preview change.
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
