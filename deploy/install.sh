#!/bin/zsh
# Ставит проверенную версию в постоянный каталог и включает расписание (launchd).
#   deploy/install.sh            — текущий коммит
#   deploy/install.sh <ссылка>   — другой коммит или тег
#   deploy/install.sh --rollback — вернуть предыдущую версию
# Рабочая копия репозитория после установки не нужна.
set -euo pipefail
umask 077

APP="${REALT_APP:-$HOME/.local/share/realt}"
STATE="${REALT_HOME:-$HOME/.local/state/realt}"
AGENTS="$HOME/Library/LaunchAgents"
JOBS=(run digest health)
HERE="${0:A:h}"

switch_to() {  # переключение одной операцией: запуск не увидит половину версии
  ln -sfn "$1" "$APP/current.new" && mv -fh "$APP/current.new" "$APP/current"
  echo "версия: ${1:t}"
}

schedule() {
  mkdir -p "$STATE/logs" "$AGENTS"
  for job in $JOBS; do
    local label="dev.zifter.realt.$job" plist="$AGENTS/dev.zifter.realt.$job.plist"
    sed -e "s|@APP@|$APP|g" -e "s|@STATE@|$STATE|g" -e "s|@HOME@|$HOME|g" "$APP/current/deploy/launchd/$job.plist" > "$plist.new"
    plutil -lint -s "$plist.new"
    if ! cmp -s "$plist.new" "$plist" || ! launchctl print "gui/$UID/$label" >/dev/null 2>&1; then
      mv -f "$plist.new" "$plist"
      launchctl bootout "gui/$UID/$label" 2>/dev/null || true
      launchctl bootstrap "gui/$UID" "$plist"
      echo "включено: $label"
    else
      rm -f "$plist.new"
    fi
  done
}

if [[ "${1:-}" == "--rollback" ]]; then
  previous="$(cat "$APP/previous")"
  [[ -d "$previous" ]] || { echo "прежней версии нет" >&2; exit 1 }
  readlink "$APP/current" > "$APP/previous"
  switch_to "$previous"
  schedule
  exit 0
fi

sha="$(git -C "$HERE" rev-parse --verify "${1:-HEAD}^{commit}")"
release="$APP/releases/${sha:0:12}"
if [[ ! -e "$release/.ready" ]]; then
  rm -rf "$release" && mkdir -p "$release"
  git -C "$HERE/.." archive "$sha" | tar -x -C "$release"
  (cd "$release" && uv sync --locked --no-dev --quiet)
  (cd "$release/deploy" && npm ci --no-audit --no-fund --silent)
  [[ -f "$release/web/package-lock.json" ]] && (cd "$release/web" && npm ci --no-audit --no-fund --silent)
  "$release/.venv/bin/realt" --help >/dev/null
  touch "$release/.ready"
fi
[[ -L "$APP/current" ]] && readlink "$APP/current" > "$APP/previous"
switch_to "$release"
schedule
# Держим три последние версии, кроме действующей и предыдущей.
for old in $(ls -1dt "$APP"/releases/*(/) | tail -n +4); do
  [[ "$old" == "$(readlink "$APP/current")" || "$old" == "$(cat "$APP/previous" 2>/dev/null)" ]] || rm -rf "$old"
done
