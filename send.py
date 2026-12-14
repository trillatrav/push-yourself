#!/usr/bin/env python3
"""Push Yourself: sends "this day in history" pushes through ntfy.

Runs once an hour (GitHub Actions). What it sends depends on "mode" in
docs/config.json:

  simple  (the pilot)  One channel for everyone. Every few days, at one
                       set time, it posts a story, preferring one whose
                       anniversary falls on or right around that day.

  picker  (version 2)  Each friend picks how often, a time and a time
                       zone, which maps to its own channel:
                         <prefix>-daily-<tz>-<hour>
                         <prefix>-weekly-<mon..sun>-<tz>-<hour>
                         <prefix>-monthly-<tz>-<hour>   (1st of the month)
                         <prefix>-annual-<tz>-<hour>    (January 1)

Usage:
    python3 send.py                       # the hourly run
    python3 send.py --dry-run             # show what the hourly run would send now
    python3 send.py --preview-days 30     # list what's coming up
    python3 send.py --preview 2027-01-01  # show the message(s) for a date
    python3 send.py --test                # send today's story to <prefix>-test
    python3 send.py --test --with-action --date 2027-03-02
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
FIRST_YEAR = 2026  # rotations chain year to year from here
NEARBY_DAYS = 14  # keep a story out of the archive rotation this close to its real date


def load_json(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def stable_int(*parts):
    """Deterministic 'random' number, so every run agrees on the same choice."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return int(digest[:12], 16)


def story_date(story):
    return date.fromisoformat(story["date"])


def anniversary(story, year):
    sd = story_date(story)
    try:
        return sd.replace(year=year)
    except ValueError:  # Feb 29 in a non-leap year
        return date(year, 2, 28)


def calendar_gap(day, story):
    """Days between `day` and the story's anniversary, ignoring the year."""
    return min(abs((anniversary(story, y) - day).days) for y in (day.year - 1, day.year, day.year + 1))


# ── Picking a story ─────────────────────────────────────────────────────
# Each pick returns (story, kind): kind is "exact" (anniversary today),
# "week" (anniversary within a day or so) or "archive" (a throwback).

_schedules = {}


def year_schedule(year, stories):
    """Plan the whole year once: {date: (story, kind)}.

    Anniversaries get their own story. Other days walk a year-specific
    shuffle of the archive, skipping stories whose real date is near
    (saved for the day) or that ran recently (no close repeats).
    """
    key = (year, len(stories))
    if key in _schedules:
        return _schedules[key]

    order = sorted(stories, key=lambda s: stable_int(year, s["id"]))
    no_repeat = max(1, len(stories) // 2)
    recent, plan, pointer = [], {}, 0
    if year > FIRST_YEAR:  # don't repeat late-December stories right after New Year
        last_year = year_schedule(year - 1, stories)
        recent = [last_year[d][0]["id"] for d in sorted(last_year)][-no_repeat:]
    day = date(year, 1, 1)
    while day.year == year:
        md = day.strftime("%m-%d")
        exact = [s for s in stories if s["date"][5:] == md]
        if exact:
            story = exact[stable_int(year, md) % len(exact)]
            plan[day] = (story, "exact")
        else:
            story = order[pointer % len(order)]
            for i in range(len(order)):
                candidate = order[(pointer + i) % len(order)]
                if calendar_gap(day, candidate) > NEARBY_DAYS and candidate["id"] not in recent:
                    story, pointer = candidate, pointer + i + 1
                    break
            else:
                pointer += 1
            plan[day] = (story, "archive")
        recent = (recent + [story["id"]])[-no_repeat:]
        day += timedelta(days=1)

    _schedules[key] = plan
    return plan


def pick_story(day, stories):
    """A story for every day of the year (picker mode)."""
    return year_schedule(day.year, stories)[day]


def is_send_day(day, simple):
    start = date.fromisoformat(simple["start_date"])
    return day >= start and (day - start).days % simple["every_days"] == 0


SAVE_FOR_ANNIVERSARY = 45  # don't use a story as a throwback this close to its real date
_simple_plan = {}


def simple_schedule(until, stories, simple):
    """Plan every send day from start_date through `until`: {date: (story, kind)}.

    Each send day covers the days around it, so with a message every 3
    days, every anniversary lands in some message's window. Other send
    days get a throwback, never one that ran recently and never one
    whose anniversary is coming up soon.
    """
    key = (len(stories), simple["start_date"], simple["every_days"])
    plan = _simple_plan.setdefault(key, {})
    if plan and max(plan) >= until:
        return plan

    every = simple["every_days"]
    before = (every - 1) // 2
    no_repeat = max(1, len(stories) // 2)
    day = date.fromisoformat(simple["start_date"])
    recent, pointer, cycle = [], 0, 0
    order = sorted(stories, key=lambda s: stable_int("simple", 0, s["id"]))
    plan.clear()
    while day <= until:
        window = [day + timedelta(days=d) for d in range(-before, every - before)]
        near = [(abs((w - day).days), s) for w in window for s in stories
                if s["date"][5:] == w.strftime("%m-%d")]
        near.sort(key=lambda t: (t[0], stable_int(day, t[1]["id"])))
        if near:
            gap, story = near[0]
            kind = "exact" if gap == 0 else "week"
        else:
            story, kind = None, "archive"
            for _ in range(2 * len(order)):
                if pointer >= len(order):  # reshuffle for the next pass
                    cycle, pointer = cycle + 1, 0
                    order = sorted(stories, key=lambda s: stable_int("simple", cycle, s["id"]))
                candidate = order[pointer]
                pointer += 1
                if candidate["id"] not in recent and calendar_gap(day, candidate) > SAVE_FOR_ANNIVERSARY:
                    story = candidate
                    break
            story = story or order[(pointer - 1) % len(order)]
        plan[day] = (story, kind)
        recent = (recent + [story["id"]])[-no_repeat:]
        day += timedelta(days=every)
    return plan


def pick_simple(day, stories, simple):
    """The story for `day`'s message, or for the latest send day before it."""
    start = date.fromisoformat(simple["start_date"])
    day = max(day, start)
    day -= timedelta(days=(day - start).days % simple["every_days"])
    return simple_schedule(day, stories, simple)[day]


# ── Writing the message ────────────────────────────────────────────────

def wants_action(day, cadence, rate):
    return rate >= 1 or (stable_int(day, cadence, "roll") % 100) < rate * 100


def site_url(config):
    """Where the story page lives: GitHub Pages for this repository, unless set in config."""
    if config.get("site_url"):
        return config["site_url"].rstrip("/") + "/"
    repo = os.environ.get("GITHUB_REPOSITORY")  # "owner/name", set by GitHub Actions
    if repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/"
    return None


def teaser(text, short=90):
    """The first sentence, or the first two if the first is short."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    hook = parts[0]
    if len(hook) < short and len(parts) > 1:
        hook += " " + parts[1]
    return hook


def compose(day, story, kind, cadence, rate, config, force_action=False):
    sd = story_date(story)
    when = f"{sd:%B} {sd.day}, {sd.year}"
    title = {
        "exact": f"On this day in {sd.year}",
        "week": f"This week in history: {when}",
        "archive": f"Throwback: {when}",
    }[kind]
    if cadence == "annual":
        title = f"Happy New Year! {title}"

    new_year = cadence == "simple" and kind != "archive" and story.get("annual_action")
    push = bool(force_action or new_year or wants_action(day, cadence, rate))

    site = site_url(config)
    if site:
        page = f"{site}story.html#{'push-' if push else ''}{story['id']}"
        tap = "👉 Tap for the full story and today's push." if push else "👉 Tap to read the whole story."
        message = f"{teaser(story['story'])}\n\n{tap}"
    else:  # no story page available (e.g. a local run): send the whole story
        page = story["link"]
        message = story["story"]

    return {
        "title": title,
        "message": message,
        "tags": ["raised_fist"] if push else ["scroll"],
        "click": page,
        "actions": [{"action": "view", "label": "Open story", "url": page}],
    }


# ── What's due this hour ──────────────────────────────────────────────

def due_simple(now_utc, config, stories, actions):
    simple = config["simple"]
    local = now_utc.astimezone(ZoneInfo(simple["zone"]))
    if local.hour != simple["hour"] or not is_send_day(local.date(), simple):
        return
    story, kind = pick_simple(local.date(), stories, simple)
    yield simple["channel"], compose(local.date(), story, kind, "simple", simple["action_rate"], config)


def due_cadences(local_day):
    due = ["daily", f"weekly-{WEEKDAYS[local_day.weekday()]}"]
    if local_day.day == 1:
        due.append("monthly")
    if local_day.month == 1 and local_day.day == 1:
        due.append("annual")
    return due


def due_picker(now_utc, config, stories, actions):
    picker = config["picker"]
    for tz_code, tz in picker["timezones"].items():
        local = now_utc.astimezone(ZoneInfo(tz["zone"]))
        if local.hour not in picker["hours"]:
            continue
        day = local.date()
        story, kind = pick_story(day, stories)
        for cadence in due_cadences(day):
            base = cadence.split("-")[0]
            topic = f"{config['prefix']}-{cadence}-{tz_code}-{local.hour:02d}"
            yield topic, compose(day, story, kind, base, picker["action_rate"][base], config)


# ── Sending and showing ───────────────────────────────────────────────

def publish(config, topic, payload):
    body = json.dumps({"topic": topic, **payload}).encode()
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("NTFY_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(config["server"], data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status


def show(topic, payload):
    print(f"── {topic}")
    print(f"   {payload['title']}")
    for line in payload["message"].splitlines():
        print(f"   {line}")
    print("   [" + "] [".join(b["label"] for b in payload["actions"]) + "]\n")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print instead of sending")
    p.add_argument("--now", help="pretend the current UTC time is this (ISO format)")
    p.add_argument("--preview", metavar="DATE", help="show the message(s) for DATE")
    p.add_argument("--preview-days", type=int, metavar="N", help="list what's coming up in the next N days")
    p.add_argument("--test", action="store_true", help="send one message to <prefix>-test")
    p.add_argument("--date", help="date for --test (default: today)")
    p.add_argument("--with-action", action="store_true", help="force a 'Your push' line in --test")
    args = p.parse_args()

    config = load_json("docs/config.json")
    stories = load_json("content/history.json")
    actions = load_json("content/actions.json")
    simple_mode = config["mode"] == "simple"
    simple = config["simple"]

    if args.preview_days:
        today = date.today()
        marks = {"exact": "★ on the day", "week": "☆ this week ", "archive": "  throwback "}
        for i in range(args.preview_days):
            d = today + timedelta(days=i)
            if simple_mode and not is_send_day(d, simple):
                continue
            story, kind = pick_simple(d, stories, simple) if simple_mode else pick_story(d, stories)
            print(f"{d:%a %b %d}  {marks[kind]}  {story['date']}  {story['id']}")
        return

    if args.preview:
        d = date.fromisoformat(args.preview)
        if simple_mode:
            story, kind = pick_simple(d, stories, simple)
            note = "" if is_send_day(d, simple) else "  (not a send day)"
            show(f"{simple['channel']} on {d}{note}", compose(d, story, kind, "simple", simple["action_rate"], config))
        else:
            story, kind = pick_story(d, stories)
            for cadence in ("daily", "weekly", "monthly", "annual"):
                rate = config["picker"]["action_rate"][cadence]
                show(f"{cadence} on {d}", compose(d, story, kind, cadence, rate, config))
        return

    if args.test:
        d = date.fromisoformat(args.date) if args.date else date.today()
        story, kind = pick_simple(d, stories, simple) if simple_mode else pick_story(d, stories)
        topic = f"{config['prefix']}-test"
        payload = compose(d, story, kind, "simple", simple["action_rate"], config, force_action=args.with_action)
        show(topic, payload)
        if not args.dry_run:
            print("sent:", publish(config, topic, payload))
        return

    now = datetime.fromisoformat(args.now).replace(tzinfo=timezone.utc) if args.now else datetime.now(timezone.utc)
    due = due_simple if simple_mode else due_picker
    sent = 0
    for topic, payload in due(now, config, stories, actions):
        if args.dry_run:
            show(topic, payload)
        else:
            publish(config, topic, payload)
            print("sent", topic)
            time.sleep(1)  # be gentle with the free ntfy.sh server
        sent += 1
    print(f"{sent} message(s) due at {now:%Y-%m-%d %H:%M} UTC ({config['mode']} mode)")


if __name__ == "__main__":
    sys.exit(main())
