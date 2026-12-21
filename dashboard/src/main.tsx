import { createRoot } from 'react-dom/client'
import { useEffect, useState } from 'react'
import {
  LayoutDashboard,
  Clock3,
  ListChecks,
  History,
  Settings2,
  Plus,
  Pause,
  Play,
  BellOff,
  CircleAlert,
  CalendarDays,
  ChevronDown,
  Check,
  Pencil,
  MoonStar,
  Menu,
  AlarmClock,
  Mail,
  ArrowRight,
  ShieldCheck,
  Search,
  X,
  RotateCcw,
  FastForward,
  Timer,
  ArrowLeft,
} from 'lucide-react'
import '@fontsource-variable/dm-sans'
import './style.css'
import Dusk from './Dusk'
import LiveInbox from './LiveInbox'
import {
  Activity,
  Modal,
  Section,
  TaskList,
  addTime,
  clock,
  day,
  distance,
  when,
  minutesTo,
  type State,
  type Item,
} from './ui'

const nav = [
  ['Overview', LayoutDashboard],
  ['Reminders', ListChecks],
  ['Needs review', CircleAlert],
  ['Held in focus', BellOff],
  ['Activity', History],
  ['Live inbox', Mail],
] as const
const titles: Record<string, string> = {
  add: 'Add reminder',
  correct: 'Correct deadline',
  snooze: 'Snooze reminder',
  clock: 'Demo clock',
  reset: 'Reset the demo?',
  settings: 'Settings',
  focus: 'Preview focus',
  pause: 'Pause Vigil?',
}
type Fields = Record<string, string | number | boolean>

async function request(action?: string, data?: State, fields?: Fields): Promise<State> {
  const response = await fetch(
    action ? '/api/command' : '/api/state',
    action && data
      ? {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Vigil': data.token },
          body: JSON.stringify({ ...fields, action, version: data.version }),
        }
      : {},
  )
  const body = await response.json()
  if (!response.ok)
    throw Object.assign(
      new Error(typeof body.detail === 'string' ? body.detail : 'Check your input and try again.'),
      { status: response.status },
    )
  return body
}

function Dashboard() {
  const [data, setData] = useState<State>()
  const [page, setPage] = useState(location.hash.startsWith('#inbox') ? 'Live inbox' : 'Overview')
  const live = page === 'Live inbox'
  const [modal, setModal] = useState('')
  const [mobile, setMobile] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [selected, select] = useState('')
  const [duration, setDuration] = useState(60)
  const [urgent, setUrgent] = useState(false)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('Open')
  const [at, setAt] = useState('')
  const [title, setTitle] = useState('')
  useEffect(() => {
    request()
      .then(setData)
      .catch(() => setError('Cannot reach Vigil. Check that the local server is running.'))
  }, [])
  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 3500)
    return () => clearTimeout(timer)
  }, [notice])
  useEffect(() => {
    document.title = 'Vigil · ' + page
  }, [page])
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape') setMobile(false)
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])
  if (!data)
    return (
      <div className="loading">
        {error || 'Loading your briefing…'}
        {error && (
          <button className="primary" onClick={() => location.reload()}>
            Retry
          </button>
        )}
      </div>
    )
  const { now, focus, paused, tasks, history, previews } = data
  const active = tasks.filter((t) => t.group !== 'completed')
  const review = active.filter((t) => t.group === 'review')
  const held = active.filter((t) => t.group === 'held')
  const today = active.filter((t) => t.group !== 'review' && t.due?.slice(0, 10) === now.slice(0, 10))
  const item = tasks.find((t) => t.task === selected)
  const filtered = tasks.filter(
    (t) =>
      (filter === 'Done'
        ? t.group === 'completed'
        : filter === 'Today'
          ? today.includes(t)
          : t.group !== 'completed') &&
      (t.title + ' ' + t.company).toLowerCase().includes(query.trim().toLowerCase()),
  )
  const end = addTime(now, duration)
  const preview = previews[duration][urgent ? 'urgent' : 'strict']
  const atRisk = preview.filter((p) => p.due <= end && p.decision === 'HOLD')
  const overview = page === 'Overview'
  const go = (name: string) => {
    window.history.replaceState(null, '', name === 'Live inbox' ? '/#inbox' : '/')
    setPage(name)
    setMobile(false)
    setFilter('Open')
    setQuery('')
    window.scrollTo(0, 0)
  }
  const show = (name: string) => {
    setMobile(false)
    setError('')
    setNotice('')
    setModal(name)
  }
  const open = (t: Item) => {
    select(t.task)
    show('details')
  }
  const details = (key: string) => {
    select(key)
    show('details')
  }
  function edit(kind: string) {
    setTitle('')
    const next =
      kind === 'correct' && item?.due && item.due > now
        ? item.due
        : kind === 'snooze' && item?.run_at && item.due
          ? addTime(
              now,
              Math.min(minutesTo(now, item.due) - 1, Math.max(0, minutesTo(now, item.run_at)) + 15),
            )
          : addTime(now, 120)
    setAt(next.slice(0, 16))
    show(kind)
  }
  async function send(action: string, fields: Fields = {}, message = 'Saved') {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const next = await request(action, data, fields)
      setData(next)
      setModal('')
      setNotice(message)
      setMobile(false)
      if (action === 'reset') {
        go('Overview')
        setDuration(60)
        setUrgent(false)
      }
      if (action === 'correct' || action === 'snooze') setModal('details')
    } catch (e) {
      if ((e as { status: number }).status === 409) {
        setModal('')
        try {
          setData(await request())
        } catch {
          location.reload()
        }
      }
      setError(e instanceof Error ? e.message : 'Reconnect to Vigil and try again.')
    } finally {
      setBusy(false)
    }
  }
  const pause = () => (paused ? send('resume', {}, 'Vigil resumed') : show('pause'))
  const control = (
    <button className="icon" aria-label={paused ? 'Resume Vigil' : 'Pause Vigil'} onClick={pause}>
      {paused ? <Play /> : <Pause />}
    </button>
  )
  const switchMode = (
    <label className="switchLine">
      Allow urgent alerts
      <input type="checkbox" role="switch" checked={urgent} onChange={(e) => setUrgent(e.target.checked)} />
    </label>
  )
  const status = (
    <div className="status">
      <div>
        <strong>
          <i className={paused ? 'disabled' : ''} />
          {paused ? 'Demo paused' : 'Demo active'}
        </strong>
        <small>Last sync {clock(data.synced)}</small>
      </div>
      {control}
    </div>
  )
  const focusPanel = (
    <section className="card focusPanel">
      <div className="spread">
        <h2>
          <MoonStar />
          Focus mode
        </h2>
        <span className={'pill ' + (focus ? 'on' : '')}>{focus ? 'On' : 'Off'}</span>
      </div>
      {focus ? (
        <>
          <h3>Until {clock(focus)} EST</h3>
          <p>
            {data.urgent ? 'Only urgent alerts can interrupt.' : 'All alerts are held during focus.'}{' '}
            {distance(minutesTo(now, focus))} left on the demo clock.
          </p>
          <button className="link" onClick={() => go('Held in focus')}>
            {held.length} held in focus <ArrowRight />
          </button>
          <button className="secondary wide" onClick={() => send('stop', {}, 'Focus ended')}>
            End focus
          </button>
        </>
      ) : (
        <>
          <p>Keep distractions out while you focus.</p>
          <div className="segments" role="group" aria-label="Focus duration">
            {[30, 60, 120].map((n) => (
              <button key={n} aria-pressed={duration === n} onClick={() => setDuration(n)}>
                {distance(n)}
              </button>
            ))}
          </div>
          {switchMode}
          <button className="primary wide" disabled={paused} onClick={() => show('focus')}>
            <MoonStar />
            Start focus
          </button>
        </>
      )}
    </section>
  )
  const form = ['correct', 'add', 'snooze'].includes(modal)
  const reference: Fields = item ? { task: item.task, revision: item.revision } : {}
  const count = (n: number, label: string) => n + ' ' + label + (n === 1 ? '' : 's')
  return (
    <div className="layout">
      {mobile && (
        <button className="backdrop" aria-label="Close navigation" onClick={() => setMobile(false)} />
      )}
      <aside className={mobile ? 'visible' : ''}>
        <div className="brand">
          <img src="/vigil.svg" alt="" />
          Vigil
          <button className="icon hamburger" onClick={() => setMobile(false)} aria-label="Close menu">
            <X />
          </button>
        </div>
        <nav>
          {nav.map(([name, Icon]) => (
            <button key={name} aria-current={name === page ? 'page' : undefined} onClick={() => go(name)}>
              <Icon />
              {name}
              {name === 'Needs review' && review.length > 0 ? (
                <span>{review.length}</span>
              ) : name === 'Held in focus' && held.length > 0 ? (
                <span>{held.length}</span>
              ) : null}
            </button>
          ))}
        </nav>
        {!live && <div className="sideBottom">
          {status}
          <button className="settings" onClick={() => show('settings')}>
            <Settings2 />
            Settings
          </button>
          <div className="profile">
            <span>AF</span>
            <div>
              <strong>Angel</strong>
              <small>Local workspace</small>
            </div>
          </div>
        </div>}
      </aside>
      <main>
        <header>
          <button className="icon hamburger" onClick={() => setMobile(true)} aria-label="Open navigation">
            <Menu />
          </button>
          <h1>{page}</h1>
          {!live && <>
          <button className="clock" onClick={() => show('clock')}>
            <Clock3 />
            <span>Demo clock</span>
            <b>{clock(now)} EST</b>
            <ChevronDown />
          </button>
          <button className="primary add" aria-label="Add reminder" onClick={() => edit('add')}>
            <Plus />
            <span>Add reminder</span>
          </button>
          </>}
        </header>
        {live ? <LiveInbox token={data.token}/> : <>
        {error && !modal && (
          <div className="warning" role="alert">
            {error}
            <button className="icon" onClick={() => setError('')} aria-label="Dismiss">
              <X />
            </button>
          </div>
        )}
        {paused && (
          <div className="warning">
            <Pause />
            Vigil is paused. Sync and checks are on hold.
            <button className="link" onClick={pause}>
              Resume
            </button>
          </div>
        )}
        {overview && (
          <div className="banner">
            <Dusk />
            <div className="greeting">
              <div>
                <CalendarDays />
                {day(now, true)}
              </div>
              <h2>
                Good{' '}
                {now.slice(11, 13) < '12' ? 'morning' : now.slice(11, 13) < '17' ? 'afternoon' : 'evening'},
                Angel
              </h2>
              <p>
                You have <b>{count(today.length, 'deadline')}</b> today and{' '}
                <b>{count(review.length, 'item')}</b> to review.
              </p>
            </div>
          </div>
        )}
        <div className={'columns ' + (page === 'Activity' ? 'single' : '')}>
          <div className="stack">
            {overview && (
              <>
                <Section title="Today’s deadlines" count={today.length} go={() => go('Reminders')}>
                  <TaskList items={today} now={now} open={open} empty="No more deadlines today." />
                </Section>
                <Section title="Needs review" count={review.length} go={() => go('Needs review')}>
                  <TaskList
                    items={review}
                    now={now}
                    open={open}
                    empty="All caught up. No deadlines need review."
                  />
                </Section>
              </>
            )}
            {page === 'Reminders' && (
              <section className="card">
                <div className="filters">
                  <label>
                    <Search />
                    <input
                      type="search"
                      placeholder="Search reminders"
                      aria-label="Search reminders"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                  </label>
                  <div className="segments">
                    {['Open', 'Today', 'Done'].map((f) => (
                      <button key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>
                        {f}
                      </button>
                    ))}
                  </div>
                </div>
                <TaskList items={filtered} now={now} open={open} empty="No reminders match this view." />
              </section>
            )}
            {page === 'Needs review' && (
              <Section title="Check these deadlines" count={review.length}>
                <TaskList items={review} now={now} open={open} empty="All deadlines are clear." />
              </Section>
            )}
            {page === 'Held in focus' && (
              <Section title="Held reminders" count={held.length}>
                <TaskList
                  items={held}
                  now={now}
                  open={open}
                  empty="No reminders are being held. Start strict focus to hold alerts."
                />
              </Section>
            )}
            {page === 'Activity' && (
              <Section title="Activity history">
                <Activity full entries={history} show={details} />
              </Section>
            )}
          </div>
          {page !== 'Activity' && (
            <div className="stack">
              {focusPanel}
              <Section title="Recent activity" go={() => go('Activity')}>
                <Activity entries={history.slice(0, 3)} show={details} />
              </Section>
            </div>
          )}
        </div>
        </>}
      </main>
      {notice && !modal && (
        <div className="toast" role="status">
          <Check />
          {notice}
        </div>
      )}
      {modal && (
        <Modal key={modal} title={titles[modal] || 'Reminder details'} close={() => show('')}>
          {error && (
            <p className="warning" role="alert">
              {error}
            </p>
          )}
          {notice && (
            <p className="success" role="status">
              <Check />
              {notice}
            </p>
          )}
          {modal === 'details' && item && (
            <>
              <div className="summary">
                <h3>{item.title}</h3>
                <p>
                  {item.company} · Revision {item.revision}
                </p>
              </div>
              <dl>
                <div>
                  <dt>Deadline</dt>
                  <dd>{item.due ? when(item.due) : 'Needs review'}</dd>
                </div>
                {item.previous && (
                  <div>
                    <dt>Previous deadline</dt>
                    <dd>{when(item.previous)}</dd>
                  </div>
                )}
                <div>
                  <dt>Next check</dt>
                  <dd>
                    {paused
                      ? 'Paused'
                      : !item.run_at
                        ? 'None scheduled'
                        : item.run_at <= now
                          ? 'Next clock step'
                          : when(item.run_at)}
                  </dd>
                </div>
              </dl>
              <p className="explain">{item.reason}</p>
              {item.messages.map((m, i) => (
                <details key={m.id} open={i === 0}>
                  <summary>
                    <Mail />
                    {i === 0 ? 'Source email' : 'Earlier email'}
                    <ChevronDown />
                  </summary>
                  <small>
                    {m.sender} · {when(m.received_at)}
                  </small>
                  <blockquote>{m.body}</blockquote>
                  {i === 0 && item.source !== m.id && (
                    <p className="warning">New email received. Your manual deadline still applies.</p>
                  )}
                </details>
              ))}
              {!item.messages.length && <p>Added by you in Vigil.</p>}
              {item.group !== 'completed' && (
                <div className="actions">
                  <button className="secondary" onClick={() => edit('correct')}>
                    <Pencil />
                    Correct
                  </button>
                  {item.group !== 'alerted' &&
                    item.due &&
                    item.run_at &&
                    minutesTo(item.run_at > now ? item.run_at : now, item.due) > 1 && (
                      <button className="secondary" onClick={() => edit('snooze')}>
                        <AlarmClock />
                        Snooze
                      </button>
                    )}
                  <button
                    className="primary"
                    onClick={() => send('done', reference, 'Marked as done')}
                    disabled={busy}
                  >
                    <Check />
                    Done
                  </button>
                </div>
              )}
            </>
          )}
          {form && (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                send(
                  modal,
                  modal === 'add' ? { title, at } : { ...reference, at },
                  modal === 'add'
                    ? 'Reminder added'
                    : modal === 'correct'
                      ? 'Deadline corrected'
                      : 'Reminder snoozed',
                )
              }}
            >
              {modal === 'add' ? (
                <label>
                  Reminder title
                  <input
                    required
                    maxLength={90}
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="What do you need to do?"
                  />
                </label>
              ) : (
                <p>
                  <strong>{item?.title}</strong> · {item?.company}
                </p>
              )}
              <label>
                {modal === 'snooze' ? 'Check again at' : 'Deadline'} (EST)
                <input
                  type="datetime-local"
                  required
                  min={addTime(
                    modal === 'snooze' && item?.run_at && item.run_at > now ? item.run_at : now,
                    1,
                  ).slice(0, 16)}
                  max={modal === 'snooze' && item?.due ? addTime(item.due, -1).slice(0, 16) : undefined}
                  value={at}
                  onChange={(e) => setAt(e.target.value)}
                />
              </label>
              <p>
                {modal === 'snooze'
                  ? 'Only the check moves. Your deadline stays the same.'
                  : 'Vigil checks one hour before this deadline, or on the next clock step if it’s already inside that window.'}
              </p>
              <div className="actions">
                <button
                  type="button"
                  className="secondary"
                  onClick={() => show(modal === 'add' ? '' : 'details')}
                >
                  Cancel
                </button>
                <button className="primary" disabled={busy}>
                  {modal === 'add' ? 'Add reminder' : modal === 'snooze' ? 'Save snooze' : 'Save deadline'}
                </button>
              </div>
            </form>
          )}
          {modal === 'focus' && (
            <>
              <p>Until {clock(end)} EST · Based on known deadlines</p>
              {switchMode}
              <p>
                {urgent
                  ? 'Urgent alerts can break through during the last hour.'
                  : 'Strict focus holds all alerts until the session ends.'}
              </p>
              {preview.map((p, i) => (
                <div key={i} className="preview">
                  <span>
                    {p.title}
                    <small>Due {clock(p.due)} EST</small>
                  </span>
                  <b>{p.decision === 'HOLD' ? 'Hold' : 'Alert at ' + clock(p.time)}</b>
                </div>
              ))}
              {!preview.length && <p>No scheduled alerts in this window.</p>}
              {atRisk.length > 0 && (
                <p className="warning">
                  {count(atRisk.length, 'deadline')} will pass without an alert during focus.
                </p>
              )}
              <button
                className="primary wide"
                disabled={busy}
                onClick={() => send('start', { minutes: duration, urgent }, 'Focus started')}
              >
                Confirm focus
              </button>
            </>
          )}
          {modal === 'clock' && (
            <>
              <h3>{when(now)}</h3>
              <p>
                This fictional inbox runs on a simulated clock. Advance time to receive email and run
                scheduled checks.
              </p>
              <div className="steps">
                {[5, 15, 30, 60, 120].map((m) => (
                  <button
                    key={m}
                    className="secondary"
                    disabled={busy}
                    onClick={() => send('advance', { minutes: m }, 'Advanced to ' + clock(addTime(now, m)))}
                  >
                    <FastForward />
                    {distance(m)}
                  </button>
                ))}
              </div>
              <button className="link" onClick={() => show('reset')}>
                <RotateCcw />
                Reset demo
              </button>
            </>
          )}
          {modal === 'settings' && (
            <>
              {status}
              <p>
                <ShieldCheck /> These demo reminders are fictional. Alerts appear in Activity. Live inbox
                has its own session and controls.
              </p>
              <p>
                <Timer /> One-hour warning window · Fixed EST (UTC−05:00)
              </p>
              <button className="secondary wide" onClick={() => show('clock')}>
                Demo clock <ArrowRight />
              </button>
              <button className="link" onClick={() => show('reset')}>
                <RotateCcw />
                Reset demo
              </button>
            </>
          )}
          {(modal === 'pause' || modal === 'reset') && (
            <>
              <p>
                {modal === 'pause'
                  ? 'Email updates and scheduled checks will wait until you resume. You can still edit reminders.'
                  : 'This clears your demo edits, added reminders and activity. The fictional inbox will return to 7 PM on January 14.'}
              </p>
              <div className="actions">
                <button className="secondary" onClick={() => show('')}>
                  <ArrowLeft />
                  Cancel
                </button>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => send(modal, {}, modal === 'pause' ? 'Vigil paused' : 'Demo reset')}
                >
                  {modal === 'pause' ? 'Pause Vigil' : 'Reset demo'}
                </button>
              </div>
            </>
          )}
        </Modal>
      )}
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<Dashboard />)
