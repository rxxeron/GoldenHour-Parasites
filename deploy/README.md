# Deployment

One Lightsail server in Sydney (`ap-southeast-2`) runs four containers:

| Container | What it does |
|---|---|
| `web` | Caddy. Takes HTTPS requests, shows the portal and passes the rest to the backend |
| `backend` | The event API and the worker, in one process |
| `team` | Our own page at `https://team.<SITE>`: every request, how each run went, AI costs and each case. It can only read our records, and keeps a snapshot of each run |
| `db` | Postgres. Its files are on the server's disk, so records survive a restart |

Docker starts them again after a crash or a reboot. The backend then picks up unfinished work from the database and asks the city for events it missed.

## Set up a new server

It needs Docker, and ports 80 and 443 open. Ubuntu with 4 GB of memory is enough to build and run everything.

1. Get the code onto the server. Use `git clone`, or `git archive` and `scp` while the repository is private.
2. Copy `deploy/.env.example` to `deploy/.env` and fill it in.
3. Start it:

   ```
   cd deploy
   docker compose up -d --build
   ```

4. Open `https://<SITE>` for the portal, and `https://<SITE>/health` to check the backend. The event API is at `https://<SITE>/events`.

## New versions go online by themselves

1. GitHub checks every pull request: the linter, the tests and the portal's build.
2. When `main` changes and passes, the workflow moves the branch `live` to it.
3. The server looks at `live` every 20 seconds, builds the new version and starts it. If it doesn't become healthy, the server goes back to the last good one.
4. The workflow succeeds only when `https://<SITE>/version` shows the new commit.

The server fetches the code itself, so GitHub needs no key to it and SSH stays closed to the internet. Set this up once with `sudo deploy/install-updates.sh`, and read its log with `journalctl -u goldenhour-update`.

**To stop it, such as during judging,** set the repository variable `DEPLOY_PAUSED` to `true`.

## Everyday commands, in `deploy`

| To | Run |
|---|---|
| Switch to the Evaluator | Change `CITY_URL` and `CITY_KEY` in `.env`, then `VERSION=$(cat .last-good) docker compose up -d` |
| Stop the backend | `docker compose stop backend` |
| Start it again | `docker compose start backend` |
| Read the logs | `docker compose logs -f backend` |

## See everything

| To | Run |
|---|---|
| Watch every request live | `docker compose exec web tail -f /var/log/caddy/requests.log` |
| See the last events, with all the city sent | `docker compose exec db psql -U postgres goldenhour -c "select received_at, kind, payload, error from events order by received_at desc limit 20"` |
| Open the database | `docker compose exec db psql -U postgres goldenhour` |
| Copy the database to a file | `docker compose exec -T db pg_dump -U postgres goldenhour > backup.sql` |

The request log hides our keys. The body of a refused request isn't kept.

Never run `docker compose down -v`. It deletes the records.

## Limits

One server is one point of failure. We chose it because the worker must run only once, one server is simple to restart, and the city keeps every event for us to fetch later.
