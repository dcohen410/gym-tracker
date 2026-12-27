# On a Synology NAS

This is for a NAS with Container Manager. It adds nightly backups and an **Update now** button in the app. If you'd
rather use Docker Compose yourself, the [README](../README.md) is all you need.

Everything lives in `/volume1/docker/exercise-tracker`: `app/` (the code), `secrets.env` (your settings), `data/` (the
database and `backups/`), `status/` (how updates went), `import/` and `logs/`. The scripts run as root from Task
Scheduler, and take new code from GitHub's main branch, so read them first or point `TRACKER_REPO` in `setup.sh` at
your own fork.

## First-time set-up

1. In File Station, make `docker/exercise-tracker` and upload `deploy/nas/setup.sh` to it.
2. On your computer, from the project folder, choose your address, time zone and sign-in:
   ```bash
   NAS=admin@nas.local deploy/nas/send-to-nas.sh
   ```
   If SSH to the NAS is off, use `deploy/nas/send-to-nas.sh --save` on a Mac, then upload the file it makes to
   `docker/exercise-tracker/import`.
3. **Task Scheduler** › Create › Triggered Task › User-defined script. Name it **Exercise Tracker update**, user
   root, no schedule, with the script `bash /volume1/docker/exercise-tracker/setup.sh`. Run it. It takes the code,
   builds it, and waits until the app is healthy. `logs/` says how it went.
4. Give it an https address. With a **Cloudflare Tunnel**, add a public hostname such as `gym.example.com` that
   points to `http://<the NAS's address>:8020`. No router ports are opened. DSM's own reverse proxy works too. If you
   use Cloudflare Access, leave this address off it when you want to connect Claude, which can't get past that page.
5. **Task Scheduler**: add **Exercise Tracker backup**, user root, daily, with the script
   `docker exec exercise-tracker-app-1 flask --app wsgi backup`. It keeps the last 10 and one a day for 30 days. Add the
   `data` folder to Hyper Backup so a copy leaves the NAS.
6. **Task Scheduler**: add **Exercise Tracker update requests**, user root, every 5 minutes, with the script
   `bash /volume1/docker/exercise-tracker/app/deploy/nas/watch.sh`. It runs the update when the Updates page or
   Claude asks for one.

## Everyday

- **Update:** press **Update now** in the app under Extra › Updates, ask Claude, or run **Exercise Tracker update**.
  It backs up first.
- **New password, address or AI token:** run `send-to-nas.sh` again, then the update. The old one stops working.
- **Restore a backup:** `docker stop exercise-tracker-app-1`, copy the backup over `data/tracker.db`, delete
  `tracker.db-wal` and `tracker.db-shm`, then run the update.
