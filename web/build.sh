#!/bin/sh
# Проверить выгрузку и собрать сайт в web/dist: web/build.sh <каталог выгрузки>
set -eu
[ $# -ge 1 ] || { echo "Использование: web/build.sh <каталог выгрузки>" >&2; exit 2; }
case "$1" in /*) export_dir="$1" ;; *) export_dir="$PWD/$1" ;; esac
shift
cd "$(dirname "$0")"
# Зависимости ставим, только если их нет или изменился lock-файл.
if [ ! -f node_modules/.package-lock.json ] || [ package-lock.json -nt node_modules/.package-lock.json ]; then
  npm ci --no-audit --no-fund
fi
exec node tools/build-site.mjs "$export_dir" "$@"
