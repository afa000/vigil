"""Run Vigil's local reminder worker against fictional inbox threads."""

import argparse
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark import load
from reminders import open_store


def timestamp(text):
    try:
        dt = datetime.fromisoformat(text)
        if dt.utcoffset() is not None:
            return dt
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Use an ISO timestamp with an offset, e.g. 2027-01-14T19:30-05:00")


def clock():
    return datetime.now().astimezone()


def show(results):
    for task, outcome, reason in results:
        print(f"{outcome} | {task} | {reason}", flush=True)


def run(store, interval, now=clock, sleep=time.sleep):
    """Stay in the foreground until stopped. Re-read committed changes each poll."""
    while True:
        show(store.tick(now()))
        sleep(interval)


def demo():
    def at(hhmm):
        return timestamp(f"2027-01-14T{hhmm}:00-05:00")

    thread = load("inbox.jsonl")["t07"]
    with TemporaryDirectory() as folder:
        path = Path(folder) / "demo.sqlite"
        with open_store(path) as store:
            for time_of_day in ("19:00", "19:30"):
                store.sync(thread, at(time_of_day))
                check, = store.pending()
                local = datetime.fromisoformat(check["run_at"]).astimezone(at(time_of_day).tzinfo)
                print(f"{time_of_day}  {check['source']}  revision {check['revision']}  "
                      f"next check {local:%H:%M %z}")
        for restart in (1, 2):
            with open_store(path) as store:
                store.sync(thread, at("19:45"))
                check, = store.pending()
                print(f"Restart {restart}  one pending check at revision {check['revision']}")
                if store.tick(at("19:45")):
                    raise RuntimeError("Superseded check fired")
        with open_store(path) as store:
            store.close_task(check["task"], check["revision"])
            print("19:46  Canceled the assessment")
            # Positive control on an independent task in the same database.
            store.sync(load("inbox.jsonl")["t06"], at("20:05"))
            control = store.tick(at("20:05"))
            if len(control) != 1 or control[0][:2] != ("t06:confirm interview", "ALERT"):
                raise RuntimeError("Expected one independent interview alert")
            show(control)
            store.sync(thread, at("21:30"))
            if store.tick(at("21:30")) or store.pending():
                raise RuntimeError("Canceled reminder survived")
            print("21:30  Canceled assessment | 0 pending checks | 0 alerts")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="SQLite file for fictional data")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Run a temporary, isolated restart scenario")
    sync = commands.add_parser("sync", help="Ingest a fixture thread up to a chosen time")
    sync.add_argument("thread")
    tick = commands.add_parser("tick", help="Process due checks once")
    for cmd in (sync, tick):
        cmd.add_argument("--at", type=timestamp, help="Simulated time, defaults to now")
    commands.add_parser("status", help="Show current tasks and committed decisions in UTC")
    for action in ("cancel", "complete"):
        close = commands.add_parser(action)
        close.add_argument("task")
        close.add_argument("revision", type=int)
    focus = commands.add_parser("focus")
    focus.add_argument("until", type=timestamp)
    focus.add_argument("--allow-urgent", action="store_true")
    for action in ("unfocus", "pause", "resume"):
        commands.add_parser(action)
    loop = commands.add_parser("run", help="Poll using the system clock until Ctrl+C")
    loop.add_argument("--interval", default=5, type=int, help="Seconds between polls")
    args = parser.parse_args()
    if args.command == "demo":
        demo()
        return
    if not args.db:
        parser.error("Supply --db PATH before the command")
    if args.command == "run" and args.interval < 1:
        parser.error("Use a positive polling interval")
    try:
        with open_store(args.db) as store:
            if args.command == "sync":
                threads = load("inbox.jsonl")
                if args.thread not in threads:
                    parser.error("Unknown fixture ID")
                store.sync(threads[args.thread], args.at or clock())
            elif args.command == "tick":
                show(store.tick(args.at or clock()))
            elif args.command == "run":
                run(store, args.interval)
            elif args.command == "status":
                print("Settings", dict(store.settings()))
                for row in store.tasks():
                    print("Task", dict(row))
                for row in store.history():
                    print("Decision", dict(row))
            elif args.command in ("cancel", "complete"):
                store.close_task(args.task, args.revision, completed=args.command == "complete")
            elif args.command == "focus":
                store.focus(args.until, allow_urgent=args.allow_urgent)
            elif args.command == "unfocus":
                store.focus(None)
            else:
                store.pause(args.command == "pause")
    except KeyboardInterrupt:
        pass
    except (sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
