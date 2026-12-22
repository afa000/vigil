import { useEffect, useState } from 'react'
import { ArrowDown, Sunrise } from 'lucide-react'
import type { Saved } from './SavedTasks'
import { plan } from './plan'

const date = (value: number) =>
  new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric', weekday: 'short' })
function time(value: number, now: number) {
  const d = new Date(value)
  return (
    (d.toDateString() === new Date(now).toDateString() ? '' : date(value) + ' at ') +
    d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  )
}
function sample(now: number): Saved[] {
  return ['Complete coding assessment', 'Confirm interview slot', 'Send transcript'].map((title, i) => ({
    id: String(i),
    title,
    action: title,
    state: 'active',
    wake: null,
    revision: 1,
    due: i === 2 ? null : new Date(now + [120, 75][i] * 60000).toISOString(),
    important: i === 1,
    minutes: [90, 10, null][i],
  }))
}
export default function Briefing({ tasks }: { tasks: Saved[] }) {
  const [now, setNow] = useState(Date.now)
  const [example, setExample] = useState(false)
  const [expanded, setExpanded] = useState(false)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15000)
    return () => clearInterval(timer)
  }, [])
  const empty = !tasks.some((t) => t.state === 'active')
  const demo = empty && example
  const { upcoming, review, shortfall, conflictAt, today, snoozed, protect, beginBy } = plan(
    demo ? sample(now) : tasks,
    now,
  )
  const jump = (task: Saved) => {
    const row = document.getElementById('saved-' + task.id)
    row?.focus({ preventScroll: true })
    row?.scrollIntoView({ block: 'center' })
  }
  function title(task: Saved) {
    return demo ? (
      <strong>{task.title}</strong>
    ) : (
      <button className="link" onClick={() => jump(task)}>
        {task.title}
        <ArrowDown size={14} />
      </button>
    )
  }
  return (
    <section aria-label="Daily briefing" className="card inboxBox briefing">
      <div className="spread">
        <h2>
          <Sunrise />
          Daily briefing
        </h2>
        <small>{date(now)}</small>
      </div>
      {empty && (
        <div className="spread">
          <p>
            {demo
              ? 'Fictional example · Nothing saved'
              : 'No active tasks. Save a proposal below to plan your day.'}
          </p>
          <button className="link" onClick={() => setExample(!example)}>
            {demo ? 'Close example' : 'See an example'}
          </button>
        </div>
      )}
      {(!empty || demo) && (
        <>
          <p>
            {today} due today · {review.length} to review · {snoozed} snoozed
          </p>
          {beginBy !== null && !shortfall && (
            <p>
              <strong>Start by {time(beginBy, now)}</strong> to finish the list in order without breaks.
            </p>
          )}
          {protect && (
            <p>
              Vigil put the earliest deadline first because the usual priority order would increase the
              delay.
            </p>
          )}
          {shortfall > 0 && (
            <p className="timeConflict">
              Your estimates exceed the time available by {shortfall} min before {time(conflictAt, now)},
              even without breaks.
            </p>
          )}
          {upcoming.length > 0 && (
            <ol>
              {upcoming.slice(0, expanded ? undefined : 3).map(({ task, due, start, band }, i) => (
                <li key={task.id}>
                  <span className="rank">{i + 1}</span>
                  <div>
                    {title(task)}
                    <small>
                      {task.important && 'Important · '}
                      {task.minutes ? task.minutes + ' min · ' : ''}
                      {task.minutes
                        ? start < now
                          ? 'Estimate exceeds remaining time'
                          : start === now
                            ? 'Start now'
                            : 'Latest start alone · ' + time(start, now)
                        : band === 0
                          ? 'Due within an hour'
                          : 'No time estimate'}
                    </small>
                  </div>
                  <span className="briefDue">Due {time(due, now)}</span>
                </li>
              ))}
            </ol>
          )}
          {upcoming.length > 3 && (
            <button className="link" onClick={() => setExpanded(!expanded)}>
              {expanded ? 'Show top three' : 'Show all ' + upcoming.length + ' deadlines'}
            </button>
          )}
          {review.length > 0 && (
            <div className="briefReview">
              <h3>Check the deadline</h3>
              {review.map((t) => (
                <div key={t.id} className="spread">
                  {title(t)}
                  <small>
                    {t.important && 'Important · '}
                    {t.due ? 'Past due' : 'No deadline'}
                  </small>
                </div>
              ))}
            </div>
          )}
          {upcoming.length > 0 && (
            <details>
              <summary>How Vigil ranks tasks</summary>
              <p>
                Subtract your estimate from the deadline to find the latest start. Without an estimate,
                Vigil uses the deadline. The next hour comes first, in time order. Then come today, the next
                24 hours and later work. Within each of those groups, important tasks come first. Vigil
                switches to deadline order if it reduces the longest estimated delay.
              </p>
              <p>
                Each start time assumes you work on that task alone. The time warning adds estimates in
                deadline order. Unestimated work, breaks and calendar events are excluded. Ranking never
                changes alerts.
              </p>
            </details>
          )}
        </>
      )}
    </section>
  )
}
