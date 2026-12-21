import { useEffect, useState } from 'react'
import {
  Mail,
  ShieldCheck,
  Timer,
  Eye,
  RefreshCw,
  Pause,
  Play,
  ChevronRight,
  LockKeyhole,
  Trash2,
  Unplug,
  CircleAlert,
  Bell,
} from 'lucide-react'
import { Modal } from './ui'
import Dusk from './Dusk'
import SavedTasks, { type Saved, type Changes } from './SavedTasks'
import './inbox.css'

type Proposal = {
  action: string
  outcome: string
  reason: string
  due: string | null
  estimate?: string
  timingSpan?: [number, number]
  method?: 'rules' | 'model'
  thread?: number
  failed?: boolean
  task?: boolean
}
type Session = {
  monitor?: {
    enabled: boolean
    desktop: boolean
    watch: boolean
    windows: boolean
    focus: number
    last_mail: number
    next_mail: number
    checked: number
    ready: number
    held: number
    polls: number
    changes: number
    sent: number
    delivery: string
    mail_note: string
    error: string
  }
  tasks?: Saved[]
  connected: boolean
  configured: boolean
  paused: boolean
  version: number
  expires: number
  labels: Record<string, string>
  preview: null | {
    label: string
    days: number
    checked: string
    count: number
    threads: number
    items: Proposal[]
    groups?: {
      action: string
      method: 'rules' | 'model'
      state: string
      indices: number[]
      evidence?: { line: number }
      saved?: string[]
      partial?: boolean
    }[]
    comparison?: { model: string; seconds: number; failed: number } | null
  }
}
const verdict: Record<string, string> = {
  ALERT: 'Would alert',
  REVIEW: 'Needs review',
  DIGEST: 'Later',
  CANCELED: 'Withdrawn',
}
const localTime = (value: string | number) =>
  new Date(value).toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
  })

export default function LiveInbox({ token }: { token: string }) {
  const [session, setSession] = useState<Session>()
  const [label, setLabel] = useState('')
  const [days, setDays] = useState(7)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(
    location.hash === '#inbox-denied'
      ? 'Google sign-in was canceled or expired. Try again when ready.'
      : '',
  )
  const [confirm, setConfirm] = useState('')
  const [source, setSource] = useState<{
    quote: string
    timing?: string
    received: string
    item: Proposal
  }>()
  const [message, setMessage] = useState('')
  const [consent, setConsent] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const preview = session?.preview
  const m = session?.monitor
  const focused = !!m && m.focus * 1000 > Date.now()
  const comparison = preview?.comparison
  const [comparing, setComparing] = useState(false)
  const taskSummary = (method: string) => {
    const count =
      preview?.items.filter((i) => i.method === method && i.task && i.outcome !== 'CANCELED').length ?? 0
    return count + (count === 1 ? ' proposal' : ' proposals')
  }
  async function act(
    action: string,
    index = 0,
    fields: Changes & { task_id?: string; revision?: number } = {},
  ) {
    setBusy(true)
    setComparing(action === 'compare')
    if (action !== 'status') setError('')
    setMessage('')
    setConfirm('')
    setSource(undefined)
    try {
      const res = await fetch('/api/inbox', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Vigil': token },
        body: JSON.stringify({ action, index, version: session?.version || 0, label, days, ...fields }),
      })
      const body = await res.json()
      if (!res.ok)
        throw new Error(
          typeof body.detail === 'string' ? body.detail : 'Check your selection and try again.',
        )
      if (action === 'connect') {
        location.assign(body.url)
        return
      }
      if ((action === 'source' || action === 'receipt') && preview) {
        const group = action === 'receipt' ? preview.groups?.[index] : undefined
        setSource({
          quote: body.quote,
          timing: body.timing,
          received: body.received,
          item: group
            ? {
                action: group.action,
                outcome: group.state,
                due: null,
                reason: group.state + ' · Later message. Verify it refers to the same request.',
              }
            : preview.items[index],
        })
        return
      }
      setSession(body)
      if (
        ['save', 'dismiss', 'edit', 'complete', 'restore', 'snooze', 'archive', 'forget'].includes(action)
      )
        setMessage(
          action === 'forget' ? 'Local task and decision removed.' : 'Decision saved on this computer.',
        )
      setLoaded(action === 'labels' || Object.keys(body.labels).length > 0)
      if (action === 'status') {
        setLabel(body.preview?.label || '')
        setDays(body.preview?.days || 7)
      } else if (action === 'clear' || action === 'disconnect') {
        setLabel('')
        setConsent(false)
        setMessage(
          action === 'clear'
            ? 'Preview and label list cleared. Gmail is unchanged.'
            : 'Disconnected. This session and its preview have been cleared.',
        )
        if (body.revoked === false)
          setError(
            'Vigil cleared this session. Google revocation was not confirmed. Remove access in your Google Account.',
          )
      } else if (action === 'labels' && !body.labels[label]) setLabel('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Connection interrupted. Refresh your inbox.')
    } finally {
      setBusy(false)
      setComparing(false)
    }
  }
  useEffect(() => {
    void act('status')
  }, [])
  useEffect(() => {
    if (!m?.enabled || busy) return
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const res = await fetch('/api/inbox', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Vigil': token },
          body: JSON.stringify({ action: 'status' }),
          signal: controller.signal,
        })
        if (!res.ok) throw new Error()
        const next = await res.json()
        if (!controller.signal.aborted) {
          if (next.version !== session?.version) setSource(undefined)
          setSession(next)
        }
      } catch {
        if (!controller.signal.aborted) setError('Monitoring status unavailable. Refresh to check.')
      }
    }, 3000)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [session, m, busy, token])
  useEffect(() => {
    if (!session?.connected) return
    const timeout = setTimeout(
      () => {
        setSession(undefined)
        setSource(undefined)
        setConfirm('')
        setLabel('')
        setConsent(false)
        setError('Session expired. Sign in again to check Gmail.')
        void act('status')
      },
      Math.max(0, session.expires * 1000 - Date.now() + 300),
    )
    return () => clearTimeout(timeout)
  }, [session])
  return (
    <div className="live stack">
      <section className="banner">
        <Dusk />
        <div className="greeting">
          <div>
            <ShieldCheck />
            Read-only Gmail pilot
          </div>
          <h2>
            {session?.connected
              ? session.paused
                ? 'Checks paused'
                : 'Gmail connected'
              : 'Connect your inbox'}
          </h2>
          <p>Review proposed reminders before any alerts go out.</p>
        </div>
      </section>
      {error && (
        <div role="alert" className="warning">
          <CircleAlert />
          {error}
          <button
            className="link"
            onClick={() => {
              setError('')
              void act('status')
            }}
          >
            Refresh
          </button>
        </div>
      )}
      {message && (
        <p role="status" className="success">
          {message}
        </p>
      )}
      {!session && !error && <p>Checking connection…</p>}
      {session && m && (
        <section aria-label="Background monitoring" className="card inboxBox">
          <div className="spread">
            <h2>
              <Bell />{' '}
              {m.enabled ? (m.desktop ? 'Desktop alerts on' : 'Quiet monitoring') : 'Monitoring off'}
            </h2>
            <button
              className="secondary"
              disabled={busy || session.paused}
              onClick={() => act(m.enabled ? 'monitor_stop' : 'monitor_start')}
            >
              {m.enabled ? 'Stop monitoring' : 'Monitor saved tasks'}
            </button>
          </div>
          <p>
            Check saved deadlines every 5 seconds while the local server runs, even with this tab closed.
            Only active tasks due within an hour can trigger a generic Windows alert.
          </p>
          {m.enabled && (
            <>
              <div className="evidenceLinks">
                {m.windows && (
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => act(m.desktop ? 'alerts_off' : 'alerts_on')}
                  >
                    {m.desktop ? 'Disable desktop alerts' : 'Enable desktop alerts'}
                  </button>
                )}
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => act(focused ? 'focus_off' : 'focus_on')}
                >
                  {focused ? 'End focus' : 'Focus 30 min'}
                </button>
              </div>
              {focused && (
                <p>
                  All alerts held until {localTime(m.focus * 1000)}. Deadlines that pass during focus stay
                  silent.
                </p>
              )}
              <p>
                {m.checked
                  ? 'Checked ' + new Date(m.checked * 1000).toLocaleTimeString()
                  : 'Waiting for first check'}{' '}
                · {m.ready} ready · {m.held} held · {m.sent} submitted
              </p>
              {m.delivery && <small>{m.delivery}</small>}
              {m.error && <p role="alert">{m.error}</p>}
            </>
          )}
          {preview && !session.paused && (
            <div className="modelChoice">
              <div>
                <strong>
                  {m.watch ? 'Watching' : 'Last preview'} · {session.labels[preview.label]} · {preview.days}{' '}
                  days · {comparison ? 'Rules + local model' : 'Rules'}
                </strong>
                <p>
                  Check every 5 minutes. Changes refresh proposals for review. Saved tasks stay untouched.
                </p>
                {m.watch && (
                  <>
                    <p>{m.mail_note}</p>
                    <small>
                      Checks {m.polls} · Changes {m.changes}{' '}
                      {m.last_mail > 0 && '· Last ' + new Date(m.last_mail * 1000).toLocaleTimeString()}{' '}
                      {m.next_mail > 0 && '· Next ' + new Date(m.next_mail * 1000).toLocaleTimeString()}
                    </small>
                  </>
                )}
              </div>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => act(m.watch ? 'unwatch' : 'watch')}
              >
                {m.watch ? 'Stop watching' : 'Watch this selection'}
              </button>
            </div>
          )}
          <small>
            Sign-in, pause, disconnect, session expiry or server shutdown stops monitoring. Clearing the
            preview stops only the Gmail watch.
          </small>
        </section>
      )}
      {session && (
        <SavedTasks
          tasks={session.tasks ?? []}
          busy={busy}
          format={localTime}
          change={(task, action, fields) =>
            void act(action, 0, { ...fields, task_id: task.id, revision: task.revision })
          }
        />
      )}
      {session && !session.connected && (
        <div className="columns">
          <section className="card inboxBox">
            <h2>
              <Mail />
              Read one label at a time
            </h2>
            <p>
              Google’s read-only permission allows Vigil to view messages and settings across your mailbox.
              The label filter is enforced by Vigil.
            </p>
            <p>
              After sign-in, load your custom label names and choose a label and date range. Each check
              reads up to 50 matching messages. Local rules look for requests, deadline changes and
              cancellations.
            </p>
            <p>
              Vigil keeps the access token, label list and proposed tasks in memory for up to an hour.
              Bodies are discarded after processing. Opening evidence fetches the message again. Loading
              labels also checks your account to match saved decisions.
            </p>
            {session.configured ? (
              <>
                <label className="consent">
                  <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                  I understand the mailbox permission and want to connect Gmail.
                </label>
                <button className="primary" disabled={!consent || busy} onClick={() => act('connect')}>
                  Continue to Google <ChevronRight />
                </button>
              </>
            ) : (
              <div className="setup">
                <strong>Desktop client needed</strong>
                <p>
                  Save the Google Desktop OAuth file as <code>%LOCALAPPDATA%\Vigil\client_secret.json</code>{' '}
                  on Windows. Keep it outside the project.
                </p>
                <button className="secondary" disabled={busy} onClick={() => act('status')}>
                  <RefreshCw />
                  Check setup
                </button>
              </div>
            )}
          </section>
          <section className="card inboxBox">
            <h2>
              <LockKeyhole />
              Your controls
            </h2>
            <h3>Choose specific mail</h3>
            <p>
              Create a custom Gmail label for a few recruiting emails. Include any updates you want Vigil to
              consider.
            </p>
            <h3>Nothing sent or changed</h3>
            <p>
              Gmail stays read-only. Local comparison, monitoring and desktop alerts are optional. The demo
              database stays separate.
            </p>
            <h3>Clear or disconnect</h3>
            <p>
              Clear the preview any time. Disconnect to clear the session and ask Google to revoke this
              project’s access.
            </p>
            <a href="https://myaccount.google.com/connections" rel="noreferrer" target="_blank">
              Manage Google access
            </a>
          </section>
        </div>
      )}
      {session?.connected && (
        <>
          <section className="card inboxBox">
            <div className="spread">
              <h2>
                <Mail />
                Message selection
              </h2>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => act(session.paused ? 'resume' : 'pause')}
              >
                {session.paused ? <Play /> : <Pause />}
                {session.paused ? 'Resume Gmail' : 'Pause Gmail'}
              </button>
            </div>
            <p>
              {m?.watch && 'Stop watching to scan again. '}Use a dedicated label, including any follow-up
              messages. Only matching messages count, even in the same thread.
            </p>
            <div className="selection">
              <button className="secondary" disabled={busy || session.paused} onClick={() => act('labels')}>
                <RefreshCw />
                {loaded ? 'Refresh labels' : 'Load labels'}
              </button>
              <label>
                Gmail label
                <select
                  disabled={busy || session.paused || !loaded}
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                >
                  <option value="">Choose a label</option>
                  {Object.entries(session.labels).map(([id, name]) => (
                    <option key={id} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Received
                <select
                  disabled={busy || session.paused}
                  value={days}
                  onChange={(e) => setDays(Number(e.target.value))}
                >
                  <option value={1}>Last day</option>
                  <option value={7}>Last 7 days</option>
                  <option value={30}>Last 30 days</option>
                </select>
              </label>
              <button
                className="primary"
                disabled={busy || !label || session.paused || m?.watch}
                onClick={() => act('check')}
              >
                <Eye />
                {busy && !comparing ? 'Working…' : 'Check messages'}
              </button>
            </div>
            <div className="modelChoice">
              <div>
                <strong>Compare with Gemma 4 12B</strong>
                <p>
                  Send up to five messages to Ollama on this computer. Both methods read the same selection.
                  Verify proposals against the source before acting.
                </p>
              </div>
              <button
                className="secondary"
                disabled={busy || !label || session.paused || m?.watch}
                onClick={() => act('compare')}
              >
                {comparing ? 'Comparing…' : 'Compare locally'}
              </button>
            </div>
            {loaded && !Object.keys(session.labels).length && (
              <p>Create a custom label in Gmail and refresh labels.</p>
            )}
            <small>
              <Timer /> Session ends by {localTime(session.expires * 1000)}.
            </small>
          </section>
          <section className="card inboxBox">
            <h2>{comparison ? 'Rules and local model' : 'Reminder preview'}</h2>
            {preview ? (
              <>
                <p>
                  {session.labels[preview.label] || 'Previous label'} · {preview.days} day window ·{' '}
                  {preview.count} messages across {preview.threads} threads
                </p>
                <small>
                  Last successful check {localTime(preview.checked)}. Decisions reflect that moment, outside
                  focus.
                </small>
                {preview.items.length === 0 && (
                  <p>No matching messages. Try another label or date range.</p>
                )}
                {comparison && (
                  <div className="compareStats" role="status">
                    <strong>Rules · {taskSummary('rules')}</strong>
                    <strong>Gemma · {taskSummary('model')}</strong>
                    <small>
                      {comparison.model} · {comparison.seconds} s model time · {comparison.failed} of{' '}
                      {preview.threads} threads failed
                    </small>
                  </div>
                )}
                {!!preview.groups?.length && (
                  <section className="reconciled" aria-label="Reconciled tasks">
                    <h3>Reconciled tasks</h3>
                    <p>
                      Check likely matches before acting. Save or dismiss stores the task, deadline and
                      source fingerprints locally, even after disconnecting. Estimates stay out of saved
                      deadlines.
                    </p>
                    {(['rules', 'model'] as const).map((method) => {
                      const groups = preview.groups!.filter((g) => g.method === method)
                      if (!groups.length) return null
                      const done = groups.filter((g) => g.state === 'Completed').length
                      return (
                        <div key={method}>
                          <strong>
                            {method === 'model' ? 'Gemma' : 'Rules'} · {groups.length}{' '}
                            {groups.length === 1 ? 'group' : 'groups'} · {done}{' '}
                            {done === 1 ? 'completion' : 'completions'} inferred from mail
                          </strong>
                          {groups.map((group) => {
                            const row = preview.items[group.indices[group.indices.length - 1]]
                            const matches = session.tasks?.filter((t) => group.saved?.includes(t.id)) ?? []
                            return (
                              <div className="reconcileRow" key={group.indices[0]}>
                                <div>
                                  <strong>{group.action}</strong>
                                  <small>
                                    {group.state === 'Open' ? verdict[row.outcome] : group.state}
                                    {group.indices.length > 1 &&
                                      ' · ' + group.indices.length + ' matching requests'}
                                    {group.state === 'Open' && row.due && ' · ' + localTime(row.due)}
                                  </small>
                                  {matches.map((t) => (
                                    <small key={t.id}>
                                      Saved · {t.title} · {t.state}
                                      {t.due !== row.due ? ' · Deadline differs from proposal' : ''}
                                    </small>
                                  ))}
                                  {group.partial && (
                                    <small>
                                      Partial match · Review the individual sources before changing your
                                      decision.
                                    </small>
                                  )}
                                </div>
                                <div className="evidenceLinks">
                                  {!matches.length && (
                                    <>
                                      <button
                                        className="secondary"
                                        disabled={busy || session.paused}
                                        onClick={() => act('save', preview.groups!.indexOf(group))}
                                      >
                                        Save task
                                      </button>
                                      <button
                                        className="link"
                                        disabled={busy || session.paused}
                                        onClick={() => act('dismiss', preview.groups!.indexOf(group))}
                                      >
                                        Dismiss
                                      </button>
                                    </>
                                  )}
                                  {group.indices.map((i, n) => (
                                    <button
                                      className="link"
                                      key={i}
                                      disabled={busy || session.paused}
                                      onClick={() => act('source', i)}
                                    >
                                      {comparison
                                        ? 'Thread ' + preview.items[i].thread
                                        : 'Request ' + (n + 1)}
                                    </button>
                                  ))}
                                  {group.evidence && (
                                    <button
                                      className="link"
                                      disabled={busy || session.paused}
                                      onClick={() => act('receipt', preview.groups!.indexOf(group))}
                                    >
                                      Later evidence
                                    </button>
                                  )}
                                </div>
                              </div>
                            )
                          })}
                        </div>
                      )
                    })}
                    <h3>Original proposals</h3>
                    <p>
                      These show each extractor’s decision before checking for repeats and later updates.
                    </p>
                  </section>
                )}
                {preview.items.map((item, index) => (
                  <button
                    className="task"
                    disabled={session.paused || busy}
                    key={index}
                    onClick={() => act('source', index)}
                  >
                    <span className="grow">
                      {comparison && (
                        <small className="method">
                          Thread {item.thread} · {item.method === 'model' ? 'Gemma' : 'Rules'}
                          {item.failed ? ' · Failed' : ''}
                        </small>
                      )}
                      <strong>{item.action}</strong>
                      <small>
                        {item.estimate
                          ? 'Estimated expiry · ' + localTime(item.estimate)
                          : item.due
                            ? (item.timingSpan ? 'From receipt · ' : '') + localTime(item.due)
                            : item.reason}
                      </small>
                    </span>
                    <span className={'flag ' + item.outcome}>{verdict[item.outcome]}</span>
                    <ChevronRight className="arrow" />
                  </button>
                ))}
                <p>
                  Open a row to fetch its source excerpt. Check Gmail directly before relying on a deadline.
                </p>
              </>
            ) : (
              <p>Choose a label and check messages to see proposals. Your demo reminders stay separate.</p>
            )}
          </section>
          <div className="actions">
            <button
              className="secondary"
              disabled={busy || (!preview && !loaded)}
              onClick={() => setConfirm('clear')}
            >
              <Trash2 />
              Clear preview
            </button>
            <button className="secondary" disabled={busy} onClick={() => setConfirm('disconnect')}>
              <Unplug />
              Disconnect
            </button>
          </div>
          {source && (
            <Modal title={source.item.action} close={() => setSource(undefined)}>
              <p>{source.item.reason}</p>
              {source.timing && (
                <>
                  <h3>{source.item.estimate ? 'Estimated expiry' : 'Deadline from receipt'}</h3>
                  <p>
                    {localTime(source.item.estimate || source.item.due!)} · Calculated from the time Gmail
                    received the message. Each day counts as 24 hours.
                  </p>
                  <blockquote dir="auto">{source.timing}</blockquote>
                </>
              )}
              <details open>
                <summary>
                  <Mail />
                  Message excerpt
                </summary>
                <small>{localTime(source.received)}</small>
                <blockquote dir="auto">{source.quote}</blockquote>
              </details>
            </Modal>
          )}
          {confirm && (
            <Modal
              title={confirm === 'clear' ? 'Clear preview?' : 'Disconnect Gmail?'}
              close={() => setConfirm('')}
            >
              <p>
                {confirm === 'clear'
                  ? 'Remove the local results and label list. Keep this session connected.'
                  : 'Clear this local session and ask Google to revoke all access granted to this Google Cloud project.'}{' '}
                Your original emails stay in Gmail. Saved tasks and dismissals stay on this computer.
              </p>
              <div className="actions">
                <button className="secondary" onClick={() => setConfirm('')}>
                  Cancel
                </button>
                <button className="primary" onClick={() => act(confirm)}>
                  {confirm === 'clear' ? 'Clear preview' : 'Disconnect'}
                </button>
              </div>
            </Modal>
          )}
        </>
      )}
    </div>
  )
}
