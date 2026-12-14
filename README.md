# Push Yourself

"This day in history" push notifications about history's best troublemakers, with an occasional nudge to volunteer, donate or buy local. Free to run, nothing to host.

**How the pilot works:** everyone subscribes to one channel, `pushyourself-bf1s6`, in the free [ntfy](https://ntfy.sh) app. Every 3 days at 9am Central, a GitHub Action posts a story there. If a story's anniversary falls on or right next to a send day, that story goes out ("On this day…" or "This week in history…"). Otherwise it's a throwback.

The notification is just the hook: a sentence or two and "Tap to read the whole story." Tapping opens the story page (`docs/story.html`) with the full story, ways to get involved, and links to learn more. About 1 message in 3 says "Tap for the full story and today's push" instead, and its page leads with the "Your push" ideas in a bold card.

```
content/history.json   the stories (more welcome)
content/actions.json   "Your push" ideas, grouped by cause tag
docs/config.json       channel, schedule, and the version-2 picker settings
docs/index.html        the join page for friends
docs/story.html        the page a notification opens (story.html#id), plus the archive of all stories
docs/picker.html       version 2's join page, with frequency/time/time zone choices
send.py                picks the story and sends it
.github/workflows/     the hourly check that runs send.py
```

## 1. Fact-check the stories

Every story in `content/history.json` has `"checked": false`. Read each one against its `link`, fix anything off, and flip it to `true`.

See what's going out next:

```bash
python3 send.py --preview-days 60
```

## 2. Send yourself a test

Subscribe to `pushyourself-bf1s6-test` in ntfy, then:

```bash
python3 send.py --test --with-action
```

## 3. Put it on GitHub (free) so it sends on its own

1. Sign up at [github.com/signup](https://github.com/signup).
2. Create a new repository named `push-yourself`. Make it **Public**, which gets unlimited free Actions minutes.
3. Upload this folder. On the new repo's page, click **uploading an existing file** and drag everything in. The `.github` folder is hidden on a Mac, so press `Cmd+Shift+.` in Finder to show it, and check that `.github/workflows/push.yml` made it.
4. **Test it:** Actions tab → *Push Yourself* → *Run workflow* → mode `test` → Run. Your phone should buzz.

5. **Turn on the website** (the join page and story pages): Settings → Pages → Source: *Deploy from a branch* → Branch: `main`, folder `/docs` → Save. In a minute or two it's live at `https://<your-username>.github.io/push-yourself/`.

From then on it checks every hour and sends on send days at 9am Central. Story pages read the stories straight from `content/history.json` in the repository, so a fix you make there shows up on the site within a few minutes.

## 4. Invite friends

Send them the join page, `https://<your-username>.github.io/push-yourself/`, or just text them this:

> Install the free ntfy app, tap +, and subscribe to **pushyourself-bf1s6**. A little history every 3 days. Tap a notification to open the full story.

## Changing the schedule

In `docs/config.json`, under `simple`:

| Setting | What it does |
|---|---|
| `every_days` | Days between messages (3) |
| `start_date` | The first send day; every send day counts from it |
| `hour`, `zone` | When it sends (9, `America/Chicago`) |
| `action_rate` | Share of messages with a "Your push" line (0.35) |

## Things to know

- **GitHub pauses schedules after 60 days without a commit.** It emails you first. Any commit (adding a story, fixing a typo) resets the clock.
- **Deliveries can be a few minutes late.** GitHub's scheduler isn't exact.
- **The channel is public.** Anyone who guesses the name can subscribe. The random `bf1s6` makes that unlikely, and there's nothing private in it.
- **With 32 stories,** every anniversary gets used each year, and throwbacks never repeat within about 7 weeks. More stories means more variety.

## Adding a story

```json
{
  "id": "short-unique-name",
  "date": "1977-04-05",
  "story": "Two to four sentences. Friendly, funny, a little cunning. End on a twist or a wink.",
  "tags": ["disability"],
  "link": "https://en.wikipedia.org/wiki/...",
  "topic": "Section 504 sit-in",
  "sources": [{ "label": "National Archives", "url": "https://..." }],
  "checked": true
}
```

`topic` is what the story page searches for on the Smithsonian and Library of Congress sites. `sources` is optional: extra "Learn more" links you've found and checked. Tags connect a story to the "Your push" ideas in `content/actions.json`. Use an existing tag or add a new list there.

## Version 2: let friends choose how often

Already built, switched off. Set `"mode": "picker"` in `docs/config.json` and use `docs/picker.html` as the join page. Friends then pick daily, weekly (on a day they choose), monthly or yearly, plus a time and time zone, and each choice gets its own channel. Settings live under `picker` in the config.
