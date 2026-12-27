# Setting this up with Claude Code

These are instructions for Claude Code (or another coding agent) helping someone install Gym Tracker. If you're the
person installing it, copy the prompt from the [README](../README.md#let-claude-code-set-it-up) and Claude will follow
this page.

The aim: the tracker running, signed in to, reachable from their phone, and backed up. The person may never have used
Docker. Explain each step in a sentence, in plain words.

## Ground rules

- **Secrets stay with the person.** Never ask them to type a password, tunnel token or `MCP_TOKEN` into the chat, and
  never print `.env`. They run the commands that make secrets in their own terminal, and paste the results into
  `.env` themselves.
- **Ask before you change their machine:** installing software, editing an existing proxy, scheduling a task,
  or anything that needs `sudo`.
- **Don't open router or firewall ports,** and don't change the `127.0.0.1` in `compose.yaml` to get around a problem.
- **Never overwrite an existing `.env`,** and never run `docker compose down -v`: it deletes their workouts.
- Change settings, not the app's code. If something doesn't work, find out why before trying something else.

## 1. Find out what they want

Look at the machine first (system, Docker, whether port 8020 is free), then ask only what you can't tell:

1. **Where will it run?** This computer, another server over SSH, or a Synology NAS. It has to stay on for the
   tracker to work at the gym. For a Synology, follow [nas.md](nas.md) instead of steps 2 to 4.
2. **How will they reach it?**
   - **Cloudflare Tunnel:** recommended. It needs a domain on Cloudflare, and opens no ports.
   - **Their own https proxy,** such as Caddy, nginx, Traefik or Tailscale Serve.
   - **Only on this computer,** to try it out. They can add an address later.
3. **Their time zone,** if the machine's isn't right.

## 2. Get it ready

If Docker with Compose is missing, say so, link to <https://docs.docker.com/get-started/get-docker/>, and offer to help.

```bash
git clone https://github.com/dcohen410/gym-tracker.git
cd gym-tracker
[ -e .env ] || cp .env.example .env
chmod 600 .env
```

Set `TZ` and `PUBLIC_URL` in `.env`. `PUBLIC_URL` is the address they'll open, with nothing after the name. It has to
start with `https://`, unless it's `http://localhost:8020`.

## 3. The sign-in

Ask them to run this in their own terminal, in the `gym-tracker` folder. It needs a real terminal, so don't run it
for them:

```bash
docker compose run --rm app python tracker/passwords.py --settings
```

It asks for a username and a password, then prints three lines for them to paste over the blank ones in `.env`. When
they're done, check that all three are filled in without showing them. This prints only the names:

```bash
grep -E '^(SECRET_KEY|LOGIN_USER|LOGIN_PASSWORD_HASH)=.' .env | cut -d= -f1
```

## 4. Start it

**Cloudflare Tunnel.** Walk them through it in the Cloudflare dashboard: create a tunnel, then give it a public
hostname that matches `PUBLIC_URL`, with the service `http://app:8000`. They paste the tunnel's token into `.env`
as `TUNNEL_TOKEN`. If the hostname is behind Cloudflare Access, Claude's connector can't get past it. Then:

```bash
docker compose --profile tunnel up -d
```

**Their own proxy.** Point it at `127.0.0.1:8020`, and make sure it sends `X-Forwarded-Proto`. Show them the change
before making it. Then, for this or for only this computer:

```bash
docker compose up -d
```

## 5. Check it

```bash
docker compose ps
curl -fsS http://127.0.0.1:8020/healthz
```

The app should be `healthy`, and the second command should answer `{"ok":true}`. If they have an address, check
`/healthz` there too. Then ask them to sign in. Don't say it works until they have.

| What you see | Usual cause |
| --- | --- |
| The app keeps restarting | A setting is missing. `docker compose logs app` names it. |
| The page redirects forever | The proxy isn't sending `X-Forwarded-Proto: https`. |
| Cloudflare error 502 | The hostname's service isn't `http://app:8000`, or the app isn't healthy yet. |
| Signing in never works | `.env` was changed after starting. Run the `up -d` command again. |

## 6. Finish off

- **Phone:** open the address, then Share › Add to Home Screen on an iPhone, or the menu › Add to Home screen on
  Android.
- **Backups:** run the two commands under "Back up" in the README once, then offer to schedule them. Say plainly
  that a backup on the same machine won't survive that machine failing.
- **Claude (optional):** if they'd like to log workouts by talking to Claude, follow "Connect Claude" in the README. It
  needs the https address.

End with a short summary: the address, where the folder is, how to update, how to back up, and anything not done or not
checked.
