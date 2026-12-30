#!/usr/bin/env bash
#
# Puts one commit of main on this server. Run by .github/workflows/deploy.yml.
#
#   DEPLOY_SHA=<commit> INCOMING_FRONTEND=<dir> bash scripts/deploy.sh
#   bash .deploy/deploy.sh --rollback     return to the version before the last deploy
#
# FORCE=1 also deploys a commit that is older than the live one, or live already.
#
# Everything unexpected is looked for first, while nothing has changed yet.
# After that, any failure restores the previous code, packages, frontend
# build, nginx site and systemd units, and checks that the site answers.
# Database migrations are not undone: they must work with the previous code.
#
# See docs/operations.md.

set -euo pipefail
export LC_ALL=C PATH="$PATH:/usr/sbin:/sbin"

ROOT="${ROOT:-/opt/rtv-cases}"
WWW="${WWW:-/var/www/cases}"
NGINX_DIR="${NGINX_DIR:-/etc/nginx}"
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
LOCAL_URL="${LOCAL_URL:-http://127.0.0.1}"
SITE_HOST="${SITE_HOST:-cases.raisethevoices.org}"
PUBLIC_URL="${PUBLIC_URL:-https://$SITE_HOST}"
SERVICE_USER="${SERVICE_USER:-deploy}"
INCOMING_FRONTEND="${INCOMING_FRONTEND:-/tmp/frontend-build-incoming}"
ATTEMPTS="${ATTEMPTS:-10}"
WAIT="${WAIT:-3}"
FORCE="${FORCE:-0}"

STATE="$ROOT/.deploy"
PREVIOUS="$STATE/previous"
UPLOADS=(backend/media backend/public_media backend/sensitive_media)
# Everything the server takes from git. A path that is missing here never
# reaches the server.
PATHS=(
    backend/requirements.txt
    backend/gunicorn.conf.py
    backend/manage.py
    backend/cases
    backend/casework
    backend/contacts
    backend/testimonies
    frontend/.env.production
    scripts/backup_db.sh
    scripts/deploy.sh
    scripts/nginx
    scripts/systemd
)
PATHS_PREVIOUS=()
SERVICES=(rtv-cases-backend.service rtv-cases-frontend.service)
TIMERS=(rtv-cases-backend-watchdog.timer rtv-cases-frontend-watchdog.timer rtv-cases-db-backup.timer)
UNITS=(
    "${SERVICES[@]}" "${TIMERS[@]}"
    rtv-cases-backend-watchdog.service
    rtv-cases-frontend-watchdog.service
    rtv-cases-db-backup.service
)

STEP="starting"
CHANGED=0      # something on the server differs from before the deploy
RESTARTED=0    # the services were stopped
DONE=0

step() { STEP="$1"; echo "== $1"; }
stop_deploy() {
    echo "DEPLOY STOPPED before this script changed anything: $1" >&2
    shift
    for line in "$@"; do echo "  $line" >&2; done
    exit 1
}
git() { command git -c core.fileMode=false "$@"; }

# ---- Code that was replaced without a deploy ----------------------------------
# The Deploy workflow used before this script checked out main over the code and
# only then called deploy.sh, without DEPLOY_SHA. Its runs can be started again
# in GitHub. The services keep running the version before it.

code_was_replaced() {
    if [[ -n "$live" ]]; then
        if git diff --cached --quiet "$live" -- "${PATHS[@]}"; then return 1; fi
    else
        # No deploy by this script is recorded, but the code already contains it.
        [[ -f frontend/build/index.js ]] && git show :scripts/deploy.sh 2>/dev/null | grep DEPLOY_SHA >/dev/null
    fi
}

# Puts the code of the live commit back. What was there stays in refs/deploy/replaced.
restore_live_code() {
    local path paths=()
    git update-ref refs/deploy/replaced "$(git write-tree)"
    for path in "${PATHS[@]}"; do
        if git cat-file -e "$live:$path" 2>/dev/null; then paths+=("$path"); fi
    done
    git checkout --quiet --no-overlay "$live" -- "${paths[@]}"
}

# Without a recorded commit: how a person puts the old code back.
how_to_restore() {
    local commit old=""
    while read -r commit; do
        if ! git show "$commit:scripts/deploy.sh" 2>/dev/null | grep DEPLOY_SHA >/dev/null; then old=$commit; break; fi
    done < <(tac .git/logs/refs/remotes/origin/main 2>/dev/null | while read -r before after _; do echo "$after"; echo "$before"; done)
    echo "The running version is the commit of the last green Deploy run before the merge."
    [[ -z "$old" ]] || echo "It is probably $old, compare it with GitHub."
    echo "Put its code back, then start Deploy to production by hand in GitHub:"
    echo "  cd $ROOT && git checkout --no-overlay ${old:-<commit>} -- \\"
    echo "    backend/{requirements.txt,manage.py,cases,casework,contacts,testimonies} \\"
    echo "    frontend/.env.production scripts/{backup_db.sh,deploy.sh,nginx,systemd}"
}

# ---- Checks of the running site ---------------------------------------------

listeners() { sudo ss -tlnpH "sport = :$1" | grep -oP 'pid=\K[0-9]+' | sort -u || true; }

local_get() { curl -sS --noproxy '*' --max-time 15 -H "Host: $SITE_HOST" "$@"; }
public_get() { curl -sS --max-time 15 "$@"; }

# Prints what is wrong, or nothing. $1 is one of the two functions above, $2
# the address before the path.
site_problem() {
    local get="$1" url="$2" page entry code
    page=$("$get" -f "$url/testimonies/" 2>/dev/null) || { echo "the home page does not load"; return; }
    entry=$(grep -oE 'start\.[A-Za-z0-9_-]+\.js' <<<"$page" | sed -n 1p || true)
    [[ -n "$entry" ]] || { echo "the home page names no entry script"; return; }
    code=$("$get" -o /dev/null -w '%{http_code}' "$url/testimonies/_app/immutable/entry/$entry" 2>/dev/null || true)
    [[ "$code" == 200 ]] || { echo "the entry script $entry answers $code"; return; }
    code=$("$get" -o /dev/null -w '%{http_code}' "$url/testimonies/api/persons/" 2>/dev/null || true)
    [[ "$code" == 200 ]] || { echo "the API answers $code"; return; }
    code=$("$get" -o /dev/null -w '%{http_code}' "$url/" 2>/dev/null || true)
    [[ "$code" == 302 ]] || { echo "/ answers $code instead of a redirect"; return; }
    code=$("$get" -o /dev/null -D - "$url/testimonies/" 2>/dev/null | grep -i '^cache-control:' || true)
    [[ "$code" == *no-cache* || "$code" == *no-store* ]] || echo "browsers may cache the pages"
}

# The same for the page of one public case. Separate, because an older version
# may have had a broken case page and is still the one to return to.
case_problem() {
    local get="$1" url="$2" id code
    id=$("$get" "$url/testimonies/api/persons/" 2>/dev/null | grep -oP '"results":\s*\[\{"id":\s*\K[0-9]+' || true)
    [[ -n "$id" ]] || return 0
    code=$("$get" -o /dev/null -w '%{http_code}' "$url/testimonies/persons/$id" 2>/dev/null || true)
    [[ "$code" == 200 ]] || echo "the page of case $id answers $code"
}

wait_for_site() {
    local problem="" try
    for ((try = 1; try <= ATTEMPTS; try++)); do
        problem=$(site_problem "$1" "$2")
        [[ -z "$problem" ]] && return 0
        echo "  attempt $try: $problem"
        sleep "$WAIT"
    done
    return 1
}

# The services write uploads as their own user, and nginx reads the public
# photos straight from disk.
own_uploads() {
    local dir
    for dir in "${UPLOADS[@]}"; do
        if [[ -d "$ROOT/$dir" ]]; then sudo chown -R "$SERVICE_USER:" "$ROOT/$dir"; fi
    done
    if [[ -d "$ROOT/backend/public_media" ]]; then
        sudo chmod -R u+rwX,g+rX,o+rX "$ROOT/backend/public_media"
    fi
}

# ---- Services ---------------------------------------------------------------

stop_services() {
    local port pid
    sudo systemctl stop rtv-cases-backend-watchdog.timer rtv-cases-frontend-watchdog.timer 2>/dev/null || true
    sudo systemctl stop "${SERVICES[@]}" 2>/dev/null || true
    # A process started outside systemd would keep the port.
    for port in 8040 3000; do
        for pid in $(listeners "$port"); do
            echo "  stopping process $pid, which holds port $port outside systemd"
            sudo kill "$pid" 2>/dev/null || true
        done
        for _ in 1 2 3 4 5 6 7 8 9 10; do
            [[ -z "$(listeners "$port")" ]] && break
            sleep 1
        done
    done
}
start_services() {
    sudo systemctl reset-failed "${SERVICES[@]}" 2>/dev/null || true
    # Also after a reboot of the server.
    sudo systemctl enable "${SERVICES[@]}" >/dev/null 2>&1 || echo "  WARNING: the services do not start by themselves after a reboot"
    sudo systemctl start "${SERVICES[@]}"
}
start_timers() {
    local timer
    for timer in "${TIMERS[@]}"; do
        if [[ -f "$UNIT_DIR/$timer" ]]; then
            sudo systemctl enable "$timer" >/dev/null 2>&1 || true
            sudo systemctl restart "$timer" || echo "  WARNING: $timer did not start"
        fi
    done
}

# ---- Going back --------------------------------------------------------------

# Puts a copy of a saved folder in place, so the saved one can be used again.
restore_folder() {
    local saved="${PREVIOUS:?}/${1:?}" target="${2:?}"
    [[ -d "$saved" ]] || return 0
    sudo rm -rf "${target:?}.restoring" "${target:?}.replaced"
    sudo cp -a "$saved" "$target.restoring" || return 1
    if [[ -e "$target" ]]; then sudo mv "$target" "$target.replaced" || return 1; fi
    sudo mv "$target.restoring" "$target" || return 1
    sudo rm -rf "${target:?}.replaced"
}

rollback() {
    local bad=0 unit
    set +e
    trap '' HUP INT TERM PIPE
    echo "== returning to the previous version"
    cd "$ROOT" || return 1
    git checkout --quiet --no-overlay refs/deploy/previous -- "${PATHS_PREVIOUS[@]}" || bad=1
    restore_folder venv "$ROOT/backend/.venv" || bad=1
    restore_folder staticfiles "$ROOT/backend/staticfiles" || bad=1
    if [[ "$RESTARTED" == 1 ]]; then stop_services; fi
    restore_folder build "$ROOT/frontend/build" || bad=1
    if [[ -d "$PREVIOUS/build/client/testimonies" ]]; then
        sudo rsync -a --chown=www-data:www-data "$PREVIOUS/build/client/testimonies/" "$WWW/" || bad=1
    fi
    if [[ -f "$PREVIOUS/nginx/available" ]]; then
        sudo cp -a "$PREVIOUS/nginx/available" "$NGINX_DIR/sites-available/rtv-cases" || bad=1
    fi
    if [[ -e "$PREVIOUS/nginx/enabled" || -L "$PREVIOUS/nginx/enabled" ]]; then
        sudo cp -a --remove-destination "$PREVIOUS/nginx/enabled" "$NGINX_DIR/sites-enabled/rtv-cases" || bad=1
    fi
    if sudo nginx -t 2>/dev/null; then sudo nginx -s reload || bad=1; else bad=1; fi
    for unit in "${UNITS[@]}"; do
        if [[ -f "$PREVIOUS/units/$unit" ]]; then
            sudo cp -a "$PREVIOUS/units/$unit" "$UNIT_DIR/$unit" || bad=1
        fi
    done
    sudo systemctl daemon-reload
    own_uploads
    if [[ "$RESTARTED" == 1 ]]; then
        start_services || bad=1
        start_timers
    fi
    if [[ -f "$PREVIOUS/commit" ]]; then cp "$PREVIOUS/commit" "$STATE/commit"; else : > "$STATE/commit"; fi
    if [[ "$bad" == 0 ]] && wait_for_site local_get "$LOCAL_URL"; then
        rm -f "${STATE:?}/in-progress"
        echo "The previous version is back and answering."
        return 0
    fi
    echo "THE SITE NEEDS A PERSON: going back to the previous version did not fully work." >&2
    echo "  sudo systemctl status rtv-cases-backend rtv-cases-frontend" >&2
    echo "  sudo journalctl -u rtv-cases-backend -n 50 --no-pager" >&2
    echo "  Saved copy of the previous version: $PREVIOUS" >&2
    return 1
}

on_exit() {
    local code=$?
    set +e
    trap - EXIT
    trap '' HUP INT TERM PIPE
    [[ "$DONE" == 1 ]] && exit 0
    if [[ "$CHANGED" == 0 ]]; then
        [[ "$code" == 0 ]] || echo "Stopped while $STEP. The running site was not touched." >&2
        exit "$code"
    fi
    echo "DEPLOY FAILED while: $STEP" >&2
    if [[ "$RESTARTED" == 1 ]]; then
        sudo journalctl -u rtv-cases-backend -u rtv-cases-frontend -n 40 --no-pager >&2 2>/dev/null
    fi
    rollback
    exit 1
}
trap on_exit EXIT
trap 'exit 1' HUP INT TERM PIPE

# ---- Preflight: the site is not changed in this part ---------------------------

step "checking the server"
for tool in git curl rsync flock ss nginx node; do
    command -v "$tool" >/dev/null || stop_deploy "$tool is not installed."
done
sudo -n true 2>/dev/null || stop_deploy "$(id -un) needs sudo without a password."
id "$SERVICE_USER" >/dev/null 2>&1 || stop_deploy "the user $SERVICE_USER does not exist."
cd "$ROOT"
[[ "$(git checkout -h 2>&1 || true)" == *overlay* ]] || stop_deploy "git 2.22 or newer is needed."

sudo install -d -m 0750 -o "$(id -un)" "$STATE"
exec 8>"$STATE/lock"
flock -n 8 || stop_deploy "another deploy is running."

if [[ "${1:-}" == --rollback ]]; then
    [[ -d "$PREVIOUS" ]] || stop_deploy "no previous version is saved."
    mapfile -t PATHS_PREVIOUS < "$PREVIOUS/paths"
    RESTARTED=1
    trap - EXIT
    rollback
    exit $?
fi

if [[ -e "$STATE/in-progress" ]]; then
    stop_deploy "an earlier deploy was cut off or could not be undone." \
        "Return to the version before it, then deploy again:" \
        "  bash $STATE/deploy.sh --rollback"
fi

live=""
if [[ -s "$STATE/commit" ]]; then live=$(cat "$STATE/commit"); fi
if [[ -z "${DEPLOY_SHA:-}" ]] && code_was_replaced; then
    echo "DEPLOY STOPPED: DEPLOY_SHA is not set." >&2
    echo "A run of the old Deploy workflow has already replaced the code in $ROOT." >&2
    echo "The site still runs the version before it, but a restart would mix the two." >&2
    if [[ -n "$live" ]] && git diff --quiet -- "${PATHS[@]}"; then
        restore_live_code
        echo "The code of the live commit $live has been put back. Nothing else is needed." >&2
    elif [[ -n "$live" ]]; then
        echo "There are hand edits too: cd $ROOT && git diff" >&2
        echo "Undo them, then start Deploy to production by hand in GitHub." >&2
    else
        how_to_restore >&2
    fi
    echo "Never start a Deploy run from before the merge again." >&2
    exit 1
fi
[[ "${DEPLOY_SHA:-}" =~ ^[0-9a-f]{40}$ ]] || stop_deploy "DEPLOY_SHA must be a full commit id."
git fetch --quiet origin '+main:refs/remotes/origin/main'
git merge-base --is-ancestor "$DEPLOY_SHA" refs/remotes/origin/main 2>/dev/null \
    || stop_deploy "$DEPLOY_SHA is not part of main."
if [[ "$FORCE" != 1 && -n "$live" && "$live" != "$DEPLOY_SHA" ]] \
    && git merge-base --is-ancestor "$DEPLOY_SHA" "$live" 2>/dev/null; then
    echo "A newer commit ($live) is already live, nothing to do."
    exit 0
fi

[[ -f "$INCOMING_FRONTEND/index.js" && -d "$INCOMING_FRONTEND/client/testimonies/_app/immutable" ]] \
    || stop_deploy "$INCOMING_FRONTEND does not hold a frontend build made with PUBLIC_BASE_PATH=/testimonies."
[[ -x backend/.venv/bin/python ]] || stop_deploy "backend/.venv is missing." \
    "Create it: python3 -m venv $ROOT/backend/.venv"
sudo test -f backend/.env || stop_deploy "backend/.env is missing (see backend/.env.example)."
if sudo grep -qE "^[[:space:]]*SCRIPT_NAME[[:space:]]*=[[:space:]]*[\"']?[^\"'[:space:]]" backend/.env; then
    stop_deploy "backend/.env sets SCRIPT_NAME. gunicorn reads it too and would answer 500 to every request." \
        "Remove the line."
fi
REPLACED=0
if code_was_replaced; then
    REPLACED=1
    if [[ -z "$live" && "$FORCE" != 1 ]]; then
        mapfile -t advice < <(how_to_restore)
        stop_deploy "the code in $ROOT was replaced without a deploy, so it is not the version that is running." \
            "Saved like this, it would not be a version to return to." "${advice[@]}" \
            "To deploy without a way back, enter the commit when you start the workflow."
    fi
fi
if ! sudo grep -qE "^[[:space:]]*PG_HOST[[:space:]]*=[[:space:]]*[\"']?[^\"'[:space:]]" backend/.env; then
    stop_deploy "backend/.env does not set PG_HOST, the address of the database server. Django has no default for it any more." \
        "This shows the address the running site uses:" \
        "  cd $ROOT/backend && sudo -u $SERVICE_USER .venv/bin/python manage.py shell -v 0 -c \"from django.conf import settings; print(settings.DATABASES['default']['HOST'])\"" \
        "Add it as a line:  PG_HOST=<address>"
fi
# Only a warning: the app also reads real environment variables, so a key set
# in a systemd drop-in works. The value is never printed.
env_sets() { sudo grep -qE "^[[:space:]]*$1[[:space:]]*=[[:space:]]*[\"']?[^\"'[:space:]]" backend/.env; }
if ! env_sets TESTIMONIALS_FERNET_KEY; then
    echo "  WARNING: backend/.env does not set TESTIMONIALS_FERNET_KEY. Saving the source of a testimonial fails without it."
    echo "  If the key is set in a systemd drop-in (systemctl cat rtv-cases-backend), this is fine."
fi
sudo nginx -t >/dev/null 2>&1 || stop_deploy "the nginx configuration on this server is already invalid: sudo nginx -t"

git write-tree >/dev/null 2>&1 || stop_deploy "git has unresolved conflicts in $ROOT: git status"
# git's index holds what the last deploy wrote, so a difference is a hand edit.
edited=$(git diff --name-only --diff-filter=MT -- "${PATHS[@]}")
while IFS= read -r file; do
    if [[ -e "$file" && "$(git hash-object "$file")" != "$(git rev-parse "$DEPLOY_SHA:$file")" ]]; then
        edited+=$'\n'"$file"
    fi
done < <(comm -13 <(git ls-files -- "${PATHS[@]}" | sort) \
                  <(git ls-tree -r --name-only "$DEPLOY_SHA" -- "${PATHS[@]}" | sort))
if [[ -n "${edited//$'\n'/}" ]]; then
    stop_deploy "these files were changed by hand on the server and would be overwritten:" \
        "$edited" \
        "See the changes:  cd $ROOT && git diff" \
        "Keep a copy of what matters (settings belong in backend/.env), then undo each one:" \
        "  git checkout -- <file>     (or move it away if git does not know it)"
fi
extra=$(git ls-files --others --exclude-standard -- "${PATHS[@]}")
if [[ -n "$extra" ]]; then
    echo "  NOTE: files that are not in git, left as they are:"
    echo "    ${extra//$'\n'/$'\n'    }"
fi

for port in 8040 3000; do
    for pid in $(listeners "$port"); do
        command_line=$(sudo cat "/proc/$pid/cmdline" 2>/dev/null | tr '\0' ' ')
        [[ "$command_line" == *gunicorn* || "$command_line" == *node* ]] \
            || stop_deploy "port $port is used by something else: $command_line"
    done
done
HAVE_BUILD=0
if [[ -f frontend/build/index.js ]]; then
    HAVE_BUILD=1
elif [[ -n "$(listeners 3000)" ]]; then
    stop_deploy "frontend/build is missing although the frontend is running, so there would be no way back."
else
    echo "  NOTE: no previous frontend build. This looks like a first install, there is nothing to return to."
fi

needed=$( (sudo du -skc backend/.venv backend/staticfiles frontend/build "$INCOMING_FRONTEND" 2>/dev/null || true) | tail -n 1 | cut -f1)
free=$(df -Pk "$ROOT" | tail -n 1 | tr -s ' ' | cut -d' ' -f4)
(( free > needed * 2 + 204800 )) || stop_deploy "not enough disk space: $((free / 1024)) MB free."

LOCAL_BEFORE=$(site_problem local_get "$LOCAL_URL")
if [[ "$FORCE" != 1 && "$live" == "$DEPLOY_SHA" && -z "$LOCAL_BEFORE" ]]; then
    echo "$DEPLOY_SHA is already live and answering, nothing to do."
    exit 0
fi
PUBLIC_BEFORE=$(site_problem public_get "$PUBLIC_URL")
if [[ -z "$PUBLIC_BEFORE" ]]; then PUBLIC_BEFORE=$(case_problem public_get "$PUBLIC_URL"); fi
if [[ -n "$LOCAL_BEFORE$PUBLIC_BEFORE" ]]; then
    echo "  NOTE: the site had a problem before this deploy. On this server: ${LOCAL_BEFORE:-none}. Public address: ${PUBLIC_BEFORE:-none}."
fi

# ---- Save the version that is live ---------------------------------------------

step "saving the current version"
NEW="$STATE/previous.new"
if [[ "$REPLACED" == 1 && -n "$live" ]]; then
    echo "  NOTE: the code was replaced without a deploy. Putting back the live commit $live first."
    restore_live_code
elif [[ "$REPLACED" == 1 ]]; then
    echo "  WARNING: the code was replaced without a deploy. The saved version is not the one that was running:"
    echo "  if this deploy fails, going back to it may not work."
fi
sudo rm -rf "${NEW:?}"
mkdir -p "$NEW/units" "$NEW/nginx"
sudo cp -a backend/.venv "$NEW/venv"
if [[ -d backend/staticfiles ]]; then sudo cp -a backend/staticfiles "$NEW/staticfiles"; fi
if [[ "$HAVE_BUILD" == 1 ]]; then sudo cp -a frontend/build "$NEW/build"; fi
site_available="$NGINX_DIR/sites-available/rtv-cases"
site_enabled="$NGINX_DIR/sites-enabled/rtv-cases"
if [[ -f "$site_available" ]]; then sudo cp -a "$site_available" "$NEW/nginx/available"; fi
if [[ -e "$site_enabled" || -L "$site_enabled" ]]; then sudo cp -a "$site_enabled" "$NEW/nginx/enabled"; fi
for unit in "${UNITS[@]}"; do
    if [[ -f "$UNIT_DIR/$unit" ]]; then sudo cp -a "$UNIT_DIR/$unit" "$NEW/units/$unit"; fi
done
if [[ -s "$STATE/commit" ]]; then cp "$STATE/commit" "$NEW/commit"; fi

# Only paths git already knows can be restored from the saved tree.
for path in "${PATHS[@]}"; do
    if [[ -n "$(git ls-files -- "$path")" ]]; then PATHS_PREVIOUS+=("$path"); fi
done
[[ ${#PATHS_PREVIOUS[@]} -gt 0 ]] || stop_deploy "git knows none of the deployed files in $ROOT."
printf '%s\n' "${PATHS_PREVIOUS[@]}" > "$NEW/paths"

# Hand edits outside git are replaced too. They stay in the saved version.
note_if_edited() {
    if [[ -f "$1" ]] && ! git show ":$2" 2>/dev/null | sudo cmp -s - "$1"; then
        echo "  NOTE: $1 differs from what was last deployed. A copy is in $PREVIOUS."
    fi
}
note_if_edited "$site_available" scripts/nginx/rtv-cases
for unit in "${UNITS[@]}"; do note_if_edited "$UNIT_DIR/$unit" "scripts/systemd/$unit"; done

# Kept outside the code, which may go back to a version without --rollback.
install -m 0755 "${BASH_SOURCE[0]}" "$STATE/deploy.sh"

git update-ref refs/deploy/previous "$(git write-tree)"
sudo rm -rf "${PREVIOUS:?}"
mv "$NEW" "$PREVIOUS"

# ---- From here on a failure goes back to it --------------------------------------

echo "$DEPLOY_SHA" > "$STATE/in-progress"
CHANGED=1

step "updating the code to $DEPLOY_SHA"
# All but the uploads, which the running site must be able to write.
sudo find backend frontend scripts \
    \( -path backend/media -o -path backend/public_media -o -path backend/sensitive_media \) -prune \
    -o -exec chown -h "$(id -un)" {} +
# --no-overlay also removes files that were deleted from main.
git checkout --quiet --no-overlay "$DEPLOY_SHA" -- "${PATHS[@]}"
grep -q '^PUBLIC_BASE_PATH=/testimonies' frontend/.env.production
chmod 0644 frontend/.env.production

step "checking the nginx site"
sudo install -d -m 0755 "$NGINX_DIR/sites-available" "$NGINX_DIR/sites-enabled"
sudo install -m 0644 scripts/nginx/rtv-cases "$site_available"
if [[ ! "$site_enabled" -ef "$site_available" ]]; then sudo ln -sfn "$site_available" "$site_enabled"; fi
sudo nginx -t

step "installing Python packages"
cd "$ROOT/backend"
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt
sudo mkdir -p media public_media sensitive_media
.venv/bin/python manage.py check

if ! .venv/bin/python manage.py migrate --check >/dev/null 2>&1; then
    step "backing up the database before migrating"
    sudo env BACKUP_DB_ONLY=1 APP_DIR="$ROOT" bash "$ROOT/scripts/backup_db.sh"
    step "migrating the database"
    .venv/bin/python manage.py migrate --noinput
fi

step "collecting static files"
.venv/bin/python manage.py collectstatic --noinput --verbosity 0
own_uploads
cd "$ROOT"

step "publishing the frontend files"
# Files of the previous build stay: people with a page open still need them.
sudo install -d "$WWW"
sudo rsync -a --chown=www-data:www-data --chmod=D755,F644 "$INCOMING_FRONTEND/client/testimonies/" "$WWW/"
sudo rm -rf "${ROOT:?}/frontend/build.incoming"
cp -r "$INCOMING_FRONTEND" frontend/build.incoming
chmod -R u+rwX,go+rX frontend/build.incoming

step "installing the systemd units"
for unit in "${UNITS[@]}"; do sudo install -m 0644 "scripts/systemd/$unit" "$UNIT_DIR/$unit"; done
sudo systemctl daemon-reload

step "restarting the site"
RESTARTED=1
stop_services
sudo rm -rf "${ROOT:?}/frontend/build"
mv frontend/build.incoming frontend/build
start_services
sudo nginx -s reload

step "checking the site"
wait_for_site local_get "$LOCAL_URL"
wanted=$(cd "$INCOMING_FRONTEND/client/testimonies/_app/immutable/entry" && ls start.*.js)
served=$(local_get "$LOCAL_URL/testimonies/" | grep -oE 'start\.[A-Za-z0-9_-]+\.js' | sed -n 1p)
if [[ "$wanted" != "$served" ]]; then echo "  the site uses $served, the new build has $wanted"; exit 1; fi
problem=$(case_problem local_get "$LOCAL_URL")
if [[ -n "$problem" ]]; then echo "  $problem"; exit 1; fi
public_works() {
    local problem
    wait_for_site public_get "$PUBLIC_URL" || return 1
    problem=$(case_problem public_get "$PUBLIC_URL")
    [[ -z "$problem" ]] || { echo "  public address: $problem"; return 1; }
}
if ! public_works; then
    # If it was broken before too, this version is not the cause.
    [[ -n "$PUBLIC_BEFORE" ]] || exit 1
    echo "  WARNING: $PUBLIC_URL does not work, as before this deploy. Look at the proxy in front of this server."
fi

# ---- The new version stays ---------------------------------------------------------

echo "$DEPLOY_SHA" > "$STATE/commit"
rm -f "${STATE:?}/in-progress"
DONE=1
set +e
step "finishing"
start_timers
sudo rsync -a --delete --exclude=/_app/immutable/ --chown=www-data:www-data --chmod=D755,F644 \
    "$INCOMING_FRONTEND/client/testimonies/" "$WWW/"
# Older hashed files go after 30 days, unless this or the previous build uses them.
while IFS= read -r file; do
    if [[ ! -e "frontend/build/client/testimonies/$file" && ! -e "$PREVIOUS/build/client/testimonies/$file" ]]; then
        sudo rm -f "${WWW:?}/${file:?}"
    fi
done < <(cd "$WWW" && find _app/immutable -type f -mtime +30)

recent=$(sudo find /var/backups/rtv-cases -maxdepth 1 -name 'db-*' -mtime -2 2>/dev/null | wc -l)
if [[ "$recent" == 0 ]]; then
    echo "  WARNING: no database backup from the last two days: sudo journalctl -u rtv-cases-db-backup -n 30"
fi
echo "Deployed $DEPLOY_SHA."
