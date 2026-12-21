import { useEffect, useRef, type ReactNode } from 'react'
import {
  ArrowRight,
  Bell,
  BellOff,
  Check,
  ChevronRight,
  CircleAlert,
  Clock3,
  FilePenLine,
  Inbox,
  Mail,
  MoonStar,
  Pause,
  Pencil,
  Play,
  Timer,
  X,
} from 'lucide-react'

export type Item = {
  task: string
  title: string
  company: string
  key: string
  source: string
  revision: number
  due: string | null
  run_at: string | null
  wake: string | null
  group: string
  reason: string
  previous: string | null
  messages: { id: string; body: string; received_at: string; sender: string }[]
}
type Event = { id: number; kind: string; stamp: string; title: string; detail: string; task: string | null }
type Preview = { title: string; time: string; decision: string; due: string }
export type State = {
  version: number
  now: string
  synced: string
  tasks: Item[]
  history: Event[]
  paused: boolean
  urgent: boolean
  focus: string | null
  token: string
  previews: Record<number, Record<string, Preview[]>>
}

export function addTime(stamp: string, minutes: number) {
  return new Date(Date.parse(stamp) + (minutes - 300) * 60000).toISOString().slice(0, 16) + '-05:00'
}
export function clock(stamp: string) {
  const h = Number(stamp.slice(11, 13))
  return (h % 12 || 12) + stamp.slice(13, 16) + (h < 12 ? ' AM' : ' PM')
}
export function day(stamp: string, full = false) {
  return new Date(stamp.slice(0, 10) + 'T12:00:00Z').toLocaleDateString('en-US', {
    timeZone: 'UTC',
    month: full ? 'long' : 'short',
    day: 'numeric',
    weekday: full ? 'long' : undefined,
    year: full ? 'numeric' : undefined,
  })
}
export const when = (stamp: string) => day(stamp) + ', ' + clock(stamp) + ' EST'
export const minutesTo = (now: string, stamp: string) =>
  Math.ceil((Date.parse(stamp) - Date.parse(now)) / 60000)
export function distance(n: number) {
  if (n < 60) return n + ' min'
  return Math.floor(n / 60) + ' hr' + (n % 60 ? ' ' + (n % 60) + ' min' : '')
}

export function Modal({
  children,
  title,
  close,
}: {
  children: ReactNode
  title: string
  close: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-labelledby="modal-title"
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <div className="modal">
        <div className="spread">
          <h2 id="modal-title">{title}</h2>
          <button className="icon" aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  )
}

function Mark({ name }: { name: string }) {
  return (
    <span className={'mark ' + name}>
      <svg viewBox="0 0 32 32" aria-hidden="true" fill="currentColor">
        {name === 'meridian' ? (
          <path d="M2 26L12 6H18L8 26ZM12 26L22 6L31 26H24L22 20L19 26Z" />
        ) : name === 'juniper' ? (
          <>
            <path d="M15 29V13C15 8 10 5 4 5v9c0 6 4 10 9 10Zm2-9V9c0-5 5-8 11-7v7c0 6-4 10-11 11Z" />
            <path opacity=".62" d="M17 29c0-6 4-9 11-9-1 6-4 9-11 9Z" />
          </>
        ) : name === 'orbit' ? (
          <g transform="rotate(-38 16 16)">
            <circle cx="16" cy="16" r="9" />
            <ellipse rx="16" ry="5" cx="16" cy="16" fill="none" stroke="currentColor" strokeWidth="2.5" />
          </g>
        ) : name === 'atlas' ? (
          <path d="M1 25L13 4h6L7 25ZM11 25L21 8l10 17h-7l-3-6-3 6Z" />
        ) : name === 'north' ? (
          <path d="M16 0l3 11 9-7-7 10 11 2-11 3 7 9-9-7-3 11-3-11-9 7 7-9-11-3 11-2L4 4l9 7Z" />
        ) : name === 'forma' ? (
          <path d="M5 5h23l-6 7H13v3h10l-6 7h-4v6H5Z" />
        ) : (
          <path d="M7 23L23 7l4 4L11 27l-6 2Z" />
        )}
      </svg>
    </span>
  )
}
export function TaskList({
  items,
  now,
  open,
  empty,
}: {
  items: Item[]
  now: string
  open: (t: Item) => void
  empty: string
}) {
  return (
    <div className="rows">
      {items.length === 0 ? (
        <p className="empty">
          <Inbox />
          {empty}
        </p>
      ) : (
        items.map((t) => {
          const n = t.due ? minutesTo(now, t.due) : 0
          const today = now.slice(0, 10) === t.due?.slice(0, 10)
          const hot = n > 0 && n <= 60 && t.group === 'upcoming'
          return (
            <button className="task" key={t.task} onClick={() => open(t)}>
              <Mark name={t.key} />
              <span className="grow">
                <strong>{t.title}</strong>
                <small>{t.company}</small>
              </span>
              {t.group === 'review' ? (
                <span className="flag">{t.reason}</span>
              ) : t.group === 'completed' ? (
                <span className="finished">
                  <Check />
                  Done
                </span>
              ) : (
                t.due && (
                  <span className={'due ' + (hot ? 'hot' : '')}>
                    <b>
                      {hot && <Clock3 />}
                      {clock(t.due)} <span>EST</span>
                    </b>
                    <small>
                      {t.group === 'held'
                        ? 'Held in focus'
                        : t.group === 'snoozed'
                          ? 'Snoozed'
                          : t.group === 'alerted'
                            ? 'Alert logged'
                            : today
                              ? 'In ' + distance(n)
                              : day(t.due)}
                    </small>
                  </span>
                )
              )}
              <ChevronRight className="arrow" />
            </button>
          )
        })
      )}
    </div>
  )
}

const glyphs: Record<string, typeof Mail> = {
  review: CircleAlert,
  mail: Mail,
  update: FilePenLine,
  correct: Pencil,
  hold: BellOff,
  alert: Bell,
  start: MoonStar,
  stop: MoonStar,
  done: Check,
  pause: Pause,
  resume: Play,
  snooze: Timer,
}

export function Activity({
  entries,
  show,
  full = false,
}: {
  entries: Event[]
  show: (id: string) => void
  full?: boolean
}) {
  return (
    <div className="feed">
      {entries.map((e) => {
        const Glyph = glyphs[e.kind] || Bell
        const contents = (
          <>
            <span className={'signal ' + e.kind}>
              <Glyph />
            </span>
            <span className="grow">
              <strong>{e.title}</strong>
              {e.detail && <small>{e.detail}</small>}
            </span>
            <time>
              {full && day(e.stamp) + ' '}
              {clock(e.stamp)}
            </time>
          </>
        )
        return e.task ? (
          <button key={e.id} className="entry" onClick={() => show(e.task!)}>
            {contents}
          </button>
        ) : (
          <div key={e.id} className="entry">
            {contents}
          </div>
        )
      })}
    </div>
  )
}

export function Section({
  title,
  count,
  go,
  children,
}: {
  title: string
  count?: number
  go?: () => void
  children: ReactNode
}) {
  return (
    <section className="card">
      <div className="sectionHead spread">
        <h2>
          {title}
          {count !== undefined && <span className="count">{count}</span>}
        </h2>
        {go && (
          <button className="link" onClick={go}>
            View all <ArrowRight />
          </button>
        )}
      </div>
      {children}
    </section>
  )
}
