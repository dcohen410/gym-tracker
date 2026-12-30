<div align="center">

<img src="tracker/static/icon.svg" width="88" alt="">

# Gym Tracker

**A self-hosted gym tracking app that's quick to use between sets.**<br>
Your phone, your server, your data. One container, one SQLite file.

[![Tests](https://github.com/dcohen410/gym-tracker/actions/workflows/tests.yml/badge.svg)](https://github.com/dcohen410/gym-tracker/actions/workflows/tests.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-1757b8)](LICENSE)
![Self-hosted](https://img.shields.io/badge/self--hosted-Docker-c8202f)

<img src="docs/images/screens.webp" alt="Four screens: logging a bench press with its target, editing a workout's sets and reps, progress by area, and logging in the light look">

</div>

## Why I made it

I've used a lot of different gym apps. They usually have too many features and end up being a distraction. I just
wanted something simple to replace the good old days of a notebook, but with the stats and trends a notebook can't
give you.

**It's all vibe coded,** built with [Claude Code](https://claude.com/claude-code). It has automatic tests and I use
it myself.

Feel free to fork it and make it your own, or
[suggest any changes](https://github.com/dcohen410/gym-tracker/issues/new) you think everyone might like to have.

## See it in action

<div align="center">

<img src="docs/images/demo.webp" width="300" alt="A 20-second demo: starting a saved workout, typing a new best for bench press, swiping to overhead press and tapping Same as last with a rest timer running, then the summary, the finished workout and progress by area">

A workout from start to finish, with made-up numbers.

</div>

## What it does

- **Log with big buttons.** Pick high (13+), medium (6–12) or low (1–5) reps, type your top weight (0 for body weight)
  or tap **Same as last**, and swipe to the next exercise. Pull down to jump to any of them.
- **Know what to beat.** Your best and last time's weight sit right on the button for each rep range.
- **Rest timer.** Two preset rests that you choose. The bar flashes when time's up, and your phone can show an alert
  if it's locked or you're in another app.
- **Plan it once.** Give each exercise a target, like 3 × 8–10. It shows while you train and picks the rep range for you.
  **Edit workouts** has a workout's exercises, order, sets and reps all on one page.
- **Saved workouts.** Load one, or repeat any of your last 20. Drag to reorder, and skip or add exercises, even mid-workout.
- **See it before you finish.** A summary shows what you've logged and what you've missed, then what's a new best.
- **Notes that stick.** "Seat 4, narrow grip" shows up every time you do that exercise.
- **Progress.** Personal bests, a weight graph for every exercise, how each area (like Legs) is
  improving overall, and how consistent you've been.
- **Works in a dead spot.** Lose signal mid-workout and it keeps logging, then catches up.
- **Dark, light or auto,** and it installs to your home screen like an app.
- **Talks to Claude.** Give it your gym's equipment and your goals, and it can build your exercises and workouts.
  [See what else it can do](#connect-claude-optional).
- **Yours to take.** Download everything as a spreadsheet whenever you like.

It's made for one person per install, weighs in kilograms, and logs each exercise once per workout (rep range
and top weight) rather than set by set. That's what keeps it quick.

## Quick start

Three steps by hand, or [let Claude Code do it](#let-claude-code-set-it-up).

You need [Docker](https://docs.docker.com/get-started/get-docker/) with Compose, and Git.

**1. Get the code**

```bash
git clone https://github.com/dcohen410/gym-tracker.git
cd gym-tracker
cp .env.example .env
```

**2. Choose your sign-in**

```bash
docker compose run --rm app python tracker/passwords.py --settings
```

It asks for a username and password, then prints three lines. Paste them over the blank ones in `.env`, and set `TZ`
to your time zone. Only a hash of the password is kept.

**3. Start it**

```bash
docker compose up -d
```

Open <http://localhost:8020> and sign in. A few common exercises and workouts are there to start you off.

## Let Claude Code set it up

Prefer to be walked through it? Open [Claude Code](https://claude.com/claude-code) on the machine it'll run on and
paste this:

```text
Set up Gym Tracker for me from https://github.com/dcohen410/gym-tracker

Read docs/claude-setup.md in that repo first and follow it. Look at what's already on this machine, then ask me
only what you can't work out: where it will run, how I'll reach it from my phone, and my time zone. I'd like the
Cloudflare Tunnel if I have a domain for it.

Explain each step in plain words and ask before installing anything or changing my system. Never ask me to type a
password or token into this chat: give me the command to run myself instead. Don't open any router ports.

When it's running, check it's healthy, have me sign in, help me add it to my phone's home screen, and set up
backups. Finish with a short summary of the address, how to update it and how to back it up.
```

The [guide it follows](docs/claude-setup.md) is short, so you can read exactly what it's told to do.

## Use it on your phone

By default only the machine it runs on can reach the tracker. To use it at the gym, it needs an `https://` address.

### Cloudflare Tunnel (recommended)

This is the best way to run it: you get https and an address that works anywhere, with **no ports opened on your
router** and your home IP address kept out of sight. It's free, and you need a domain on Cloudflare.

1. In the Cloudflare dashboard, create a tunnel (Zero Trust › Networks › Tunnels) and copy its token.
2. Give the tunnel a public hostname, like `gym.example.com`, with the service `http://app:8000`.
3. Put both in `.env`:
   ```ini
   PUBLIC_URL=https://gym.example.com
   TUNNEL_TOKEN=your-tunnel-token
   ```
4. Start the tracker and the tunnel together:
   ```bash
   docker compose --profile tunnel up -d
   ```

### Something else

Cloudflare isn't required. Anything that provides https and passes requests to `127.0.0.1:8020` works, such as Caddy,
nginx, Traefik or Tailscale Serve. Set `PUBLIC_URL` to the address you'll open, make sure the proxy sends
`X-Forwarded-Proto`, and run `docker compose up -d`. With Caddy, that's all there is to it:

```
gym.example.com {
    reverse_proxy 127.0.0.1:8020
}
```

### Add it to your home screen

On an iPhone, open the address in Safari and choose Share › **Add to Home Screen**. On Android, use Chrome's menu ›
**Add to Home screen**.

## Connect Claude (optional)

The app stays simple because Claude can do the fiddly parts. Once it's connected, Claude can see your exercises,
workouts, records and trends, and do almost anything you can do in the app. Ask in plain words, from your phone or
computer, and what it makes is there in the app, ready to use.

**Set up your whole gym in one go.** Give Claude a list of the equipment at your gym and tell it your goals:

> Here's all the equipment at my gym: *(paste your list)*. Add every exercise I can do with it, with the right muscle
> groups. Then make me saved workouts for three days a week, with sets and reps to aim for. My goal is to
> build strength, and I have 45 minutes each time.

**Make a workout quickly.** No scrolling and ticking:

> Make a push day with bench, overhead press, cable fly and tricep pushdowns, give each one sets and reps, and save it.

> I've only got 30 minutes and the squat rack's taken. Start me a leg workout without it.

**Research new workouts and approaches.** Claude can look into it, then turn the answer into something you can do:

> My bench has been stuck for a month. Look at my history, research ways to get past a plateau, and suggest what to change.

> Compare push/pull/legs with an upper/lower split for someone training four days a week. Save the one that suits me best.

**Ask about your progress,** or catch up on logging:

> How has my squat changed over the last three months, and which muscle groups am I neglecting?

> Log yesterday's workout: bench, low reps, 80 kg. Then 10 minutes on the rower.

It works through the tracker's built-in [MCP](https://modelcontextprotocol.io) server. You can check or change anything
Claude makes in the app.

### How to connect it

1. In Claude's settings, add a custom connector with the address `https://gym.example.com/mcp` and press Connect.
2. Sign in to the tracker and press Allow.

That covers Claude on the web, your phone and your computer, and Claude Code when it's signed in to the same Claude
account. You can disconnect it in the app under Extra › Claude.

<details>
<summary>Other AI tools, or Claude Code without that account</summary>

These use a token instead. Put a long random one in `.env` as `MCP_TOKEN` and run your `docker compose … up -d` command
again. Then give the tool the address above and the header `Authorization: Bearer YOUR_TOKEN`. In Claude Code, that's:

```bash
claude mcp add --transport http gym-tracker https://gym.example.com/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

</details>

## Look after it

**Update**

```bash
git pull
docker compose up -d --build
```

Using the tunnel? Add `--profile tunnel` after `docker compose`. The database updates itself when the app starts.

**Back up**

```bash
docker compose exec app flask --app wsgi backup
docker compose cp app:/app/data/backups ./backups
```

The first command saves a copy, keeping the last 10 and one a day for 30 days. The second brings them out of the
container, so you can keep one somewhere else.

**Synology NAS:** [docs/nas.md](docs/nas.md) sets it up with DSM's Task Scheduler, including nightly backups and an
**Update now** button in the app.

## Settings

| In `.env` | What it's for |
| --- | --- |
| `PUBLIC_URL` | The address you open. It has to be `https://`, except on localhost. |
| `TZ` | Your time zone, like `Australia/Sydney`. |
| `SECRET_KEY` | Signs your session. Made for you in step 2. |
| `LOGIN_USER`, `LOGIN_PASSWORD_HASH` | Your sign-in. Made for you in step 2. |
| `MCP_TOKEN` | Optional. A token for AI tools that can't use the Claude connector, at least 32 characters. |
| `TUNNEL_TOKEN` | Optional. For the Cloudflare tunnel. |

## Security

- The password is stored as a scrypt hash, and five wrong tries lock sign-in for 15 minutes.
- Away from localhost, it won't start without https, a secret key and a sign-in.
- The container runs as an ordinary user with a read-only file system and no extra privileges.
- There's no tracking, and pages load nothing from other sites.
- Rest alerts are off until you turn them on under Extra › Rest timer. They go through your phone's own push service
  (Apple's, for an iPhone), encrypted, and only say that your rest is done.

Found a problem? Please [report it privately](https://github.com/dcohen410/gym-tracker/security/advisories/new)
rather than opening an issue.

## Development

Python 3.11, Flask, SQLAlchemy and SQLite, with plain JavaScript and CSS. There's no build step.

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
DEV_LOGIN=1 .venv/bin/python run.py
```

Open <http://localhost:8020>. `DEV_LOGIN` skips the sign-in and only works on localhost. Restart after changing code.

```bash
.venv/bin/pytest -q
```

To change the database, edit `tracker/models.py`, make a migration, and read it before committing:

```bash
.venv/bin/flask --app wsgi new-migration "what changed"
```

There's a hook that checks commits for secrets. Install [gitleaks](https://github.com/gitleaks/gitleaks), then run
`git config core.hooksPath .githooks`.

## Licence

[MIT](LICENSE). Use it, change it, share it.
