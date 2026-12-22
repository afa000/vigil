import { useEffect, useState } from 'react'
import { ListChecks } from 'lucide-react'
import { Modal } from './ui'
import { type Rating, labels } from './preferences'

export type Saved = {
  id: string
  revision: number
  action: string
  title: string
  state: 'active' | 'done' | 'dismissed'
  due: string | null
  wake: string | null
  important?: boolean
  minutes?: number | null
  feedback?: Rating | null
  rated_at?: string | null
}
export type Changes = {
  feedback?: Rating | 'clear'
  title?: string
  due?: string | null
  wake?: string
  minutes?: number | null
  important?: boolean
}

function inputTime(date: Date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}

export default function SavedTasks({
  tasks,
  busy,
  change,
  format,
}: {
  tasks: Saved[]
  busy: boolean
  format: (value: string) => string
  change: (task: Saved, action: string, fields?: Changes) => void
}) {
  const [now, setNow] = useState(Date.now)
  const [dialog, setDialog] = useState<{ task: Saved; mode: 'edit' | 'snooze' | 'forget' }>()
  const [issue, setIssue] = useState('')
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15000)
    return () => clearInterval(timer)
  }, [])
  const waiting = (task: Saved) => !!task.wake && Date.parse(task.wake) > now
  const active = tasks.filter((t) => t.state === 'active' && !waiting(t))
  const later = tasks.filter((t) => t.state === 'active' && waiting(t))
  const history = tasks.filter((t) => t.state !== 'active')
  function open(task: Saved, mode: 'edit' | 'snooze' | 'forget') {
    setIssue('')
    setDialog({ task, mode })
  }
  function row(task: Saved) {
    return (
      <div className="reconcileRow" key={task.id} id={'saved-' + task.id} tabIndex={-1}>
        <div>
          <strong>{task.title}</strong>
          <small>
            {task.state !== 'active'
              ? task.state === 'done'
                ? 'Completed'
                : 'Dismissed'
              : waiting(task)
                ? 'Snoozed until ' + format(task.wake!)
                : task.due
                  ? (Date.parse(task.due) <= now ? 'Past due · ' : 'Due · ') + format(task.due)
                  : 'No deadline'}
            {task.important && ' · Important'}
            {task.minutes && ' · ' + task.minutes + ' min'}
            {task.feedback && ' · ' + labels[task.feedback]}
          </small>
          {task.feedback && (
            <button
              className="link"
              disabled={busy}
              onClick={() => change(task, 'rate', { feedback: 'clear' })}
            >
              Clear feedback
            </button>
          )}
        </div>
        <div className="evidenceLinks">
          {task.state === 'active' ? (
            <>
              <button className="link" disabled={busy} onClick={() => change(task, 'complete')}>
                Done
              </button>
              <button className="link" disabled={busy} onClick={() => open(task, 'edit')}>
                Edit
              </button>
              {waiting(task) ? (
                <button className="link" disabled={busy} onClick={() => change(task, 'restore')}>
                  Wake now
                </button>
              ) : (
                <button className="link" disabled={busy} onClick={() => open(task, 'snooze')}>
                  Snooze
                </button>
              )}
              <button className="link" disabled={busy} onClick={() => change(task, 'archive')}>
                Dismiss
              </button>
            </>
          ) : (
            <button className="link" disabled={busy} onClick={() => change(task, 'restore')}>
              Reopen
            </button>
          )}
          <button className="link" disabled={busy} onClick={() => open(task, 'forget')}>
            Forget
          </button>
        </div>
      </div>
    )
  }
  return (
    <section className="card inboxBox savedTasks" aria-label="Saved tasks">
      <div className="spread">
        <h2>
          <ListChecks />
          Saved tasks
        </h2>
        <small>{active.length} active</small>
      </div>
      {!tasks.length ? (
        <p>Save a proposal or dismiss it to remember your choice on this computer.</p>
      ) : (
        <p>
          Available on this computer after sign-out. Snoozing moves a task out of the active list until its
          wake time. Desktop alerts require monitoring and a saved deadline.
        </p>
      )}
      {active.map(row)}
      {!!later.length && (
        <>
          <h3>Snoozed</h3>
          {later.map(row)}
        </>
      )}
      {!!history.length && (
        <details>
          <summary>Completed and dismissed ({history.length})</summary>
          {history.map(row)}
        </details>
      )}
      {dialog && (
        <Modal
          title={
            dialog.mode === 'edit'
              ? 'Edit saved task'
              : dialog.mode === 'forget'
                ? 'Forget this task?'
                : 'Snooze task'
          }
          close={() => setDialog(undefined)}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault()
              const data = new FormData(e.currentTarget)
              const value = String(data.get('when') || '')
              const when = value ? new Date(value) : null
              if (when && (!Number.isFinite(when.getTime()) || inputTime(when) !== value)) {
                setIssue('Choose a valid time in your local time zone.')
                return
              }
              const { task, mode } = dialog
              if (
                mode === 'snooze' &&
                (!when ||
                  when.getTime() <= Date.now() ||
                  (task.due && when.getTime() >= Date.parse(task.due)))
              ) {
                setIssue('Choose a future time before the deadline. Edit an elapsed deadline first.')
                return
              }
              const due =
                value === (task.due ? inputTime(new Date(task.due)) : '')
                  ? task.due
                  : (when?.toISOString() ?? null)
              change(
                task,
                mode,
                mode === 'edit'
                  ? {
                      title: String(data.get('title')).trim(),
                      due,
                      important: data.has('important'),
                      minutes: Number(data.get('minutes')) || null,
                    }
                  : mode === 'snooze'
                    ? { wake: when!.toISOString() }
                    : {},
              )
              setDialog(undefined)
            }}
          >
            {dialog.mode === 'edit' ? (
              <label>
                Task title
                <input name="title" maxLength={100} required defaultValue={dialog.task.title} />
              </label>
            ) : (
              <p>{dialog.task.title}</p>
            )}
            {dialog.mode === 'forget' ? (
              <p>
                This deletes the local task and its saved decision. A future check can propose it again.
                Gmail stays unchanged.
              </p>
            ) : (
              <>
                <label>
                  {dialog.mode === 'edit' ? 'Deadline (optional)' : 'Wake time'}
                  <input
                    type="datetime-local"
                    name="when"
                    required={dialog.mode === 'snooze'}
                    defaultValue={
                      dialog.mode === 'snooze'
                        ? inputTime(new Date(Date.now() + 3600000))
                        : dialog.task.due
                          ? inputTime(new Date(dialog.task.due))
                          : ''
                    }
                  />
                </label>
                <small>Local time · {Intl.DateTimeFormat().resolvedOptions().timeZone}</small>
                {dialog.mode === 'edit' && (
                  <>
                    <label>
                      Estimated minutes (optional)
                      <input
                        name="minutes"
                        type="number"
                        min="1"
                        max="1440"
                        step="1"
                        placeholder="No estimate"
                        defaultValue={dialog.task.minutes ?? ''}
                      />
                    </label>
                    <label className="priorityFlag">
                      <input type="checkbox" name="important" defaultChecked={dialog.task.important} />
                      Mark as important
                    </label>
                    <small>
                      These settings change briefing order only. Editing a deadline clears its snooze.
                    </small>
                  </>
                )}
              </>
            )}
            {issue && <p role="alert">{issue}</p>}
            <div className="actions">
              <button type="button" className="secondary" onClick={() => setDialog(undefined)}>
                Cancel
              </button>
              <button className="primary" disabled={busy}>
                {dialog.mode === 'forget'
                  ? 'Forget task'
                  : dialog.mode === 'edit'
                    ? 'Save changes'
                    : 'Snooze task'}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </section>
  )
}
