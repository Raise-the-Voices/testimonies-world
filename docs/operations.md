# Operations

How the live site is deployed, backed up and restored.

- [What runs where](#what-runs-where)
- [Deploy](#deploy)
- [Go back to an earlier version](#go-back-to-an-earlier-version)
- [Before and after the first deploy with this script](#before-and-after-the-first-deploy-with-this-script)
- [After the first deploy: repair_data](#after-the-first-deploy-repair_data)
- [Proxies in front of the site](#proxies-in-front-of-the-site)
- [Backups](#backups)
- [Restore](#restore)
- [Secrets](#secrets)
- [GitHub settings](#github-settings)
- [When CI is red](#when-ci-is-red)
- [Everyday commands](#everyday-commands)
- [Staff accounts that are only Volunteers](#staff-accounts-that-are-only-volunteers)
- [Server access](#server-access)

## What runs where

| Part | Where |
|---|---|
| Site | <https://cases.raisethevoices.org/testimonies/> |
| TLS | Ends at the proxy in front of the server. nginx on the server speaks plain HTTP on port 80 |
| nginx | `/etc/nginx/sites-available/rtv-cases`, from `scripts/nginx/rtv-cases` |
| Django | gunicorn on `127.0.0.1:8040`, unit `rtv-cases-backend` |
| SvelteKit | node on `127.0.0.1:3000`, unit `rtv-cases-frontend` |
| Watchdogs | `rtv-cases-backend-watchdog.timer` and `rtv-cases-frontend-watchdog.timer` restart a service that stops answering |
| Code and settings | `/opt/rtv-cases`, settings in `backend/.env` |
| Uploaded files | `backend/media`, `backend/public_media`, `backend/sensitive_media` |
| Built frontend files | `/var/www/cases` |
| Database | PostgreSQL on another machine, address in `backend/.env` |
| Backups | `/var/backups/rtv-cases` |

`SCRIPT_NAME` in `backend/.env` must stay empty. nginx removes `/testimonies`
before it passes a request on, and gunicorn reads the variable too: with a
value it answers 500 to every request.

`PG_HOST` must be set. Without it Django, the backup and a deploy stop, instead
of reaching a database nobody meant.

Pages rendered on the server get their data straight from gunicorn, at
`INTERNAL_API_URL` in the frontend unit. They pass the visitor's address on, so
that each visitor has their own rate limit.

## Deploy

1. A change is merged to `main`.
2. CI runs. If any job fails, nothing is deployed.
3. The workflow **Deploy to production** builds the frontend from the commit
   CI tested, sends it to the server and runs `scripts/deploy.sh` there.

The script first looks for anything unexpected and stops, without touching the
site, if it finds it: files changed by hand, a missing `.env`, a wrong setting,
an invalid nginx configuration, too little disk space, another deploy.

Then it saves the current version in `/opt/rtv-cases/.deploy/previous`,
installs the new one, restarts the two services and checks the home page, a
case page, a script file and the API. Before a migration it saves a copy of the database. Visitors
see errors for some seconds while the services restart.

If any step fails, the script puts back the previous code, Python packages,
frontend, nginx site and systemd units, checks that the site answers, and the
run in GitHub turns red. Migrations are not undone. That is why a migration
must also work with the previous code: remove a column only in a later
deploy than the one that stops using it.

Only one deploy runs at a time. When several wait, GitHub keeps the last one
and shows the others as cancelled. If the newest commit is the cancelled one,
start **Deploy to production** by hand (*Run workflow*, commit left empty).

Changes made by hand on the server do not last. nginx and systemd files are
replaced on every deploy, and changed code stops the deploy. Settings belong in
`backend/.env`; extra systemd settings in a drop-in
(`sudo systemctl edit rtv-cases-backend`).

### Messages

| Message | What to do |
|---|---|
| `DEPLOY STOPPED before this script changed anything` | The line says what is wrong and how to fix it. Then use *Re-run jobs* in GitHub |
| `The previous version is back and answering` | The site works with the old version. Fix the step named after `DEPLOY FAILED while` |
| `THE SITE NEEDS A PERSON` | Use the commands printed with it. The saved version is in `/opt/rtv-cases/.deploy/previous` |
| `DEPLOY STOPPED: DEPLOY_SHA is not set` | Somebody started a Deploy run from before the first deploy with this script again. The message says whether the code was put back or how to do it. Do it soon: a restart would mix two versions |
| `the code in /opt/rtv-cases was replaced without a deploy` | The same, noticed by the next deploy. Put the code back with the command in the message, then use *Re-run jobs* |
| `an earlier deploy was cut off` | The server stopped during a deploy. Run `bash /opt/rtv-cases/.deploy/deploy.sh --rollback` as the account in `DEPLOY_USER`, then deploy again |

## Go back to an earlier version

- **The last deploy caused a problem.** On the server, as the
  account in `DEPLOY_USER`:

  ```bash
  bash /opt/rtv-cases/.deploy/deploy.sh --rollback
  ```

  This takes under a minute and returns to the version before the last deploy.
  Then revert the change on `main`, because the next deploy brings it back.

- **Normal way.** Press *Revert* on the pull request and merge it.

- **A certain commit.** Actions > Deploy to production > Run workflow, with the
  full commit id. Only commits that contain this version of the deploy script
  can be chosen. The next merge deploys the newest commit again.

A second deploy of the same commit replaces the saved version with that same
commit, so `--rollback` then changes nothing.

None of these undoes a migration. For that, see [Restore](#restore).

## Before and after the first deploy with this script

Before merging, in GitHub (Actions > Deploy to production): wait until no run
is active or waiting, and note the commit of the last green one. **Never start
a run from before the merge again**, also not later. Those runs use the old
workflow, which replaces the code on the server without a deploy.

Then on the server. These commands only read:

```bash
cd /opt/rtv-cases
owner=$(stat -c %U .git)

# 1. Files changed by hand. No output is good. Otherwise the deploy stops
#    until each one is undone.
sudo -u "$owner" git -c core.fileMode=false diff --stat -- backend frontend/.env.production scripts

# 2. Must print nothing.
sudo grep -nE '^ *SCRIPT_NAME *= *[^ ]' backend/.env

# 3. Must print 1. If it prints 0, see "Secrets" below. A key set in a systemd
#    drop-in also works: then the deploy only warns.
sudo grep -c '^TESTIMONIALS_FERNET_KEY=.' backend/.env

# 4. Must print 1. If it prints 0, add the line. The second command shows the
#    address the running site uses. It works only before the merge.
sudo grep -cE '^ *PG_HOST *= *[^ ]' backend/.env
(cd backend && sudo -u deploy .venv/bin/python manage.py shell -v 0 -c \
  "from django.conf import settings; print(settings.DATABASES['default']['HOST'])")

# 5. The number of proxies: see "Proxies in front of the site".

# 6. Settings that exist only in these files on the server are lost: compare.
sudo diff /etc/nginx/sites-available/rtv-cases scripts/nginx/rtv-cases
systemctl cat rtv-cases-backend rtv-cases-frontend

# 7. Must all exist. rsync and gpg are also used by the backup.
command -v git curl rsync flock ss nginx node pg_dump gpg

# 8. The site and its previous frontend build.
sudo nginx -t; ls frontend/build/index.js; df -h /opt /var

# 9. Memory: "available" must be 700 or more. The backend may now use 1 GB, it
#    was 512 MB. With less, add memory to the server first.
free -m
```

Make one backup of your own before the merge, and check that it is there:

```bash
sudo systemctl start rtv-cases-db-backup.service; sudo ls -lt /var/backups/rtv-cases | head -3
```

After the deploy:

```bash
systemctl is-active rtv-cases-backend rtv-cases-frontend
systemctl is-enabled rtv-cases-backend rtv-cases-frontend
systemctl show rtv-cases-backend -p MemoryMax -p MemoryHigh -p OOMPolicy
systemctl list-timers 'rtv-cases-*'                  # three timers
sudo systemctl start rtv-cases-db-backup.service     # the first one with uploads, can take a while
sudo journalctl -u rtv-cases-db-backup -n 20 --no-pager
```

In a browser: sign in, open a case with a photo, open the admin site, sign out.
Then continue with the next section on the same day.

## After the first deploy: repair_data

Run this right after the first deploy works. Files saved by older versions follow
the family's answers only once it has run.

The command moves each file to the folder its case, report and visibility allow,
replaces public photos with cleaned copies, writes each country in one way, and
corrects `&amp;` in texts. It also lists things only a person can decide: family links that
contradict each other, and cases an old import may have merged or published by
mistake.

Run it only while the new version is live. The old code does not know it.

1. Back up the database **and** the uploads. This one command does both. Check
   that the journal says `database saved` and `uploads copied`:

   ```bash
   sudo systemctl start rtv-cases-db-backup.service
   sudo journalctl -u rtv-cases-db-backup -n 10 --no-pager
   ```

2. See what it would do. This changes nothing. Always run it as `deploy`, the user of
   the site: files written by another user could not be changed by the site
   later.

   ```bash
   cd /opt/rtv-cases/backend
   sudo -u deploy .venv/bin/python manage.py repair_data | tee /tmp/repair.txt
   ```

   Read the list. `MISSING on disk` means that the file was already lost. `too new to
   judge` means a file from the last hour: it is looked at the next time.

3. Make the changes, then look again. The second command should end with
   `Would change: 0`:

   ```bash
   sudo -u deploy .venv/bin/python manage.py repair_data --apply
   sudo -u deploy .venv/bin/python manage.py repair_data
   ```

4. Check the owner. Both commands must print nothing:

   ```bash
   sudo find media public_media sensitive_media ! -user deploy
   sudo find public_media ! -perm -o=r
   ```

   If they print something: `sudo chown -R deploy: media public_media sensitive_media`
   and `sudo chmod -R o+rX public_media`.

5. Go through the *To review* parts with someone who knows the cases, then
   delete `/tmp/repair.txt`.

It can be stopped and run again at any time: what is right is left alone, and one
bad file does not stop the others. Run it again when it reported a failure, the
day after if files were too new, and after the site ran on an older version for a
while.

Browsers and proxies that already have an old photo may show it for up to seven
days, the time the previous version allowed. From now on it is one hour.

**Files that nothing uses** are not deleted. They are moved to
`backend/sensitive_media/quarantine/`, with the date in the name. Nobody can open
them through the site, and nothing deletes them automatically. When a family asks
for a photo to be removed, look there too, in
`backend/sensitive_media/originals/`, and in the [backup](#backups).

**Files named `hidden-...` in `backend/public_media/`** belong to cases that were
taken off the site while the disk was full. Nobody can open them. The log has an
error for each. Free some space and run the command with `--apply`; it moves them
to the private folder.

**After `--rollback` to the version before**, the repaired files keep working. Only
portraits that are not public show as a broken picture to the team until the new
version is back; nothing becomes public again. Do not undo the repair for that.

## Proxies in front of the site

Each proxy adds the address it was called from to the header `X-Forwarded-For`.
`TRUSTED_PROXY_COUNT` in `backend/.env` says how many of those are ours, so the site
knows which entry is the visitor. Rate limits and the audit log use it.

| In front of the site | `TRUSTED_PROXY_COUNT` |
|---|---|
| Caddy, then nginx | 2 |
| Cloudflare, Caddy, then nginx | 3, see below |

| Number | What happens |
|---|---|
| Too low | Everybody counts as one of our proxies. All visitors share one limit of 120 requests a minute, and the site refuses them when it is busy |
| Too high | The same. In addition, a visitor who sends a forged header can choose the address that is written down, and avoid the limit |

A forged header does not help when the number is right.

**While the setting is missing**, nobody shares a limit, but a forged header can
avoid it, and the audit log assumes 2. Set the number once it is checked.

To find it, look at the real header. This works at any time.

1. Take a phone, switch Wi-Fi off, and find its address with a search for *what
   is my IP*.
2. On the server (`sudo apt-get install tcpdump` if it is missing). It prints this header only,
   for one minute:

   ```bash
   sudo timeout 60 tcpdump -i lo -l -A 'tcp dst port 8040' 2>/dev/null \
       | grep -i --line-buffered -o 'x-forwarded-for: .*'
   ```

3. Meanwhile open <https://cases.raisethevoices.org/testimonies/api/categories/> on
   the phone. For example:

   ```
   X-Forwarded-For: 203.0.113.7, 10.1.1.5                  the phone is 2nd from the right: 2
   X-Forwarded-For: 203.0.113.7, 198.51.100.9, 10.1.1.5    the phone is 3rd from the right: 3
   ```

   The number is the place of the phone's address, counted from the right.

4. Write it in `backend/.env`, for example `TRUSTED_PROXY_COUNT=2`, and restart with
   `sudo systemctl restart rtv-cases-backend` whenever you change it.

**If the phone's address is not in the line at all**, a proxy threw it away, and no
number is right. Caddy does this behind Cloudflare until its option
`trusted_proxies` lists the addresses of Cloudflare. Fix that first.

If someone adds or removes a proxy later, repeat this.

## Backups

`rtv-cases-db-backup.timer` runs `scripts/backup_db.sh` every night at 03:00
UTC.

| In `/var/backups/rtv-cases` | |
|---|---|
| `db-<name>-<time>.dump` | The database, kept 30 days. Ends in `.gpg` when encrypted |
| `media/` | A copy of every uploaded file |
| `media-replaced/` | Earlier versions of uploaded files that changed |

Only root can read the folder. Up to a day of work can be lost.

**Not in the backup:** `backend/.env`. Without `TESTIMONIALS_FERNET_KEY` from
that file, the encrypted sources of testimonials in a restored database cannot
be read. Keep it where the organisation keeps its passwords.

**Files deleted on the site stay in the copy.** This protects against mistakes,
but when a family asks for something to be removed, it must be removed here too:

```bash
sudo find /var/backups/rtv-cases/media /var/backups/rtv-cases/media-replaced -name '<file name>'
# check the list, then repeat the command with -delete at the end
```

Also remove it from the copy on the other machine. Database backups that still
contain it are gone after 30 days.

### To be decided by the owners

Until this is done, the only backup is on the same server as the site, and a
lost disk loses both. Two choices are the owners': where a second copy goes, and
who holds the key that opens it.

1. Make a key pair on a computer that is not the server. Keep the private key
   and its password in two safe places. **Without them the backups cannot be
   opened.**

   ```bash
   gpg --quick-generate-key "Testimonies backup" default default never
   gpg --armor --export "Testimonies backup" > backup-public.asc
   ```

2. Copy `backup-public.asc` to the server and write the settings:

   ```bash
   sudo install -m 0644 backup-public.asc /etc/rtv-cases-backup.asc
   sudo install -m 0600 /dev/null /etc/rtv-cases-backup.conf
   sudoedit /etc/rtv-cases-backup.conf
   ```

   ```bash
   BACKUP_GPG_RECIPIENT=/etc/rtv-cases-backup.asc
   # Any command that copies $BACKUP_DIR to another place. It runs as root.
   BACKUP_SYNC_CMD='restic --repo sftp:backup@example.org:/testimonies --password-file /etc/rtv-cases-restic.pass --no-cache backup "$BACKUP_DIR"'
   ```

   `BACKUP_GPG_RECIPIENT` encrypts the database dumps only. The uploaded files
   are sent as they are, so the command itself must encrypt, as `restic` does.
   It can write only below `/var/backups` on this server.

3. Test it, then open one backup on another computer:

   ```bash
   sudo systemctl start rtv-cases-db-backup.service
   sudo journalctl -u rtv-cases-db-backup -n 20 --no-pager
   ```

4. Dumps from before this step are not encrypted. They disappear after 30 days.

Nobody is told when a backup fails. Look at the journal once a week, or have a
monitoring service watch the other machine for a new file every day. A deploy
prints a warning when there is no backup from the last two days.

## Restore

Try this once every few months. A backup that was never restored is a hope.

### Database

A dump is restored into a new, empty database, next to the current one. The
current one stays as it is.

1. On the database server, with the user from `PG_USER`:

   ```bash
   sudo -u postgres createdb --owner=testimonies testimonies_restore
   ```

2. On the app server, or any computer that reaches the database server:

   ```bash
   sudo -i
   cd /var/backups/rtv-cases && ls -t db-* | head
   # If it ends in .gpg, decrypt it where the private key is:
   #   gpg --output restore.dump --decrypt db-....dump.gpg
   pg_restore --host=<PG_HOST> --username=testimonies --dbname=testimonies_restore \
       --no-owner --no-privileges --exit-on-error <file>.dump
   ```

   It asks for `PG_PASSWORD` from `backend/.env`.

3. Look at the result before using it:

   ```bash
   psql --host=<PG_HOST> --username=testimonies --dbname=testimonies_restore \
       -c 'select count(*), max(updated_at) from cases_person'
   ```

4. To put it live, set `PG_DB=testimonies_restore` in `backend/.env`, then:

   ```bash
   sudo systemctl restart rtv-cases-backend
   ```

   Everything entered after the backup is only in the old database. Keep that
   one until it is clear that nothing is missing.

Delete a test database afterwards (`dropdb testimonies_restore`) and any
decrypted dump: they hold everything the site keeps private.

### Uploaded files

```bash
cd /var/backups/rtv-cases/media
# one file
sudo cp -p public_media/profiles/<name> /opt/rtv-cases/backend/public_media/profiles/
# everything that is missing, for example on a new server
sudo rsync -a --ignore-existing media public_media sensitive_media /opt/rtv-cases/backend/
sudo chown -R deploy: /opt/rtv-cases/backend/{media,public_media,sensitive_media}
```

The second command also brings back files that were deleted on purpose.

### A new server

1. Install nginx, node 22, Python 3.12 with venv, PostgreSQL client tools (16 or
   newer), git, rsync, curl and gpg. Create the user `deploy`, and an account
   for GitHub with an SSH key and sudo without a password.
2. `sudo git clone https://github.com/Raise-the-Voices/testimonies-world /opt/rtv-cases`
   and `sudo python3 -m venv /opt/rtv-cases/backend/.venv`.
3. Put back `backend/.env`, the database and the uploaded files.
4. Remove `/etc/nginx/sites-enabled/default`, set the `DEPLOY_` secrets in GitHub
   to the new server, and run the workflow by hand. The public address must
   already lead to this server, or the script only warns about it.

## Secrets

On the server, in `backend/.env` (all of them are in `backend/.env.example`):

| Name | If it is lost or leaked |
|---|---|
| `TESTIMONIALS_FERNET_KEY` | Lost: encrypted sources and locations cannot be read again. Leaked: whoever also has the database can read them |
| `SECRET_KEY` | Replace it. Everybody has to sign in again |
| `PG_PASSWORD` | Change it on the database server and here |
| `GOOGLE_CLIENT_SECRET` | Make a new one in the Google console |
| `EMAIL_HOST_PASSWORD` | Change it at the mail provider |

`TESTIMONIALS_FERNET_KEY` is read from this file since the version that contains
this document. If the line is missing, saving a testimonial source fails. Look
for an existing key first (`systemctl cat rtv-cases-backend`,
`/etc/testimonies-world/`). Only if there is none, make one:

```bash
/opt/rtv-cases/backend/.venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Add it as `TESTIMONIALS_FERNET_KEY=<key>` and keep a copy outside the server:
the database backups do not contain it.

`ENABLE_E2E_TEST_AUTH` must be `False` on the server.

After a change: `sudo systemctl restart rtv-cases-backend`.

In GitHub (Settings > Environments > `production`, or Secrets and variables >
Actions):

| Name | |
|---|---|
| `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_KEY` | Address, account and private SSH key. The account needs sudo without a password |
| `DEPLOY_PORT` | Only if it is not 22 |
| `DEPLOY_HOST_KEY` | Recommended. Proves that GitHub talks to the right server. Without it a deploy works, with a warning |
| `CI_DJANGO_SECRET_KEY`, `CI_TESTIMONIALS_FERNET_KEY` | For the tests only, never the live values. These two must be under Actions, not in the environment |

The value of `DEPLOY_HOST_KEY` comes from this command on the server, with
`<host>` written exactly as in `DEPLOY_HOST`. With another port than 22 write
`[<host>]:<port>`.

```bash
for key in /etc/ssh/ssh_host_*_key.pub; do echo "<host> $(cut -d' ' -f1,2 "$key")"; done
```

## GitHub settings

**Settings > Branches**, a rule for `main`: require a pull request with one
approval, forbid force pushes and deletion, and require these four checks. The
names must match exactly:

- `Frontend check + build`
- `Frontend Vitest unit tests`
- `Backend check + tests + migration drift + API drift gate`
- `Backend (Postgres + prod-config)`

Do not require `Lighthouse CI`. It is advice and does not run on every pull
request.

**Settings > Environments > `production`**: allow deployments from `main` only.
With required reviewers, every deploy waits for one of them.

## When CI is red

| Job or step | Usual reason |
|---|---|
| `npm ci` | `package.json` changed without `package-lock.json`. Run `npm install` in `frontend/` and commit both |
| Typecheck, unit tests, build | Same commands locally: `npm run check`, `npm test`, `npm run build` |
| Migration drift check | A model changed without a migration: `python manage.py makemigrations` |
| Django deploy-config check | A security setting is weaker than Django recommends. The message names it |
| Compare against committed copy | The API changed. Run `npm run gen:api` in `frontend/`, commit `openapi.yml` and `src/lib/api/generated/`. Always use this command: it generates with SQLite as CI does, and PostgreSQL gives other number limits |
| `SECRET_KEY` missing in the Postgres job | The two `CI_` secrets are not set. Pull requests from forks never get them |

To see the same result as the backend job:

```bash
cd backend && USE_SQLITE=True DJANGO_SECRET_KEY=x .venv/bin/python manage.py test
```

## Everyday commands

```bash
sudo systemctl status rtv-cases-backend rtv-cases-frontend
sudo journalctl -u rtv-cases-backend -f
sudo journalctl -u rtv-cases-frontend -n 100 --no-pager
sudo cat /opt/rtv-cases/.deploy/commit          # what is live
```

`Start request repeated too quickly` means that a service failed ten times in
five minutes. Read its journal: another restart will not help.

To stop a service on purpose, stop its watchdog too, or it is started again
within a minute:

```bash
sudo systemctl stop rtv-cases-backend-watchdog.timer rtv-cases-backend
```

## Staff accounts that are only Volunteers

The admin site treats a staff account that is only in the group `Volunteer` as a
volunteer. The API treats every staff account as an administrator (`cases/roles.py`).
This lists the accounts where the two differ. It only reads:

```bash
cd /opt/rtv-cases/backend && sudo -u deploy .venv/bin/python manage.py shell -v 0 -c "from django.contrib.auth.models import User; print(*User.objects.filter(is_staff=True, is_superuser=False, groups__name='Volunteer').exclude(groups__name__in=['Advocate', 'Admin']).values_list('username', flat=True).distinct(), sep='\n')"
```

No output means there are none. The team decides for each: remove `is_staff`, or
add the group `Advocate` or `Admin`.

## Server access

Checks for whoever administers the server. Only SSH and port 80 should be
reachable from outside, and port 80 only from the proxy if that is possible.

```bash
sudo sshd -T | grep -E '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication)'
sudo ufw status verbose
sudo ss -tlnp | grep -vE '127\.0\.0\.1|\[::1\]'
```

- `passwordauthentication` and `kbdinteractiveauthentication` should be `no`, and
  `permitrootlogin` `no` or `prohibit-password`.
- The last command should show SSH and nginx only: not 3000, 8040, 5432 or 6379.
- Before changing SSH settings: run `sudo sshd -t`, keep the current session open
  and test the sign-in from a second one. In `ufw`, allow SSH before enabling it.
- Remove SSH keys of people who left from every `authorized_keys`.

On the database server, `pg_hba.conf` should have no `trust` or `password` line,
and should let the site's user in only from the address of the app server. That
user should not be a superuser.
