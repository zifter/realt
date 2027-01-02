# Realt

Монитор и аналитика жилья на продажу: Пафос и Лимассол. Сайт — [realt.zifter.dev](https://realt.zifter.dev).

Дважды в день программа обходит доступные источники, хранит историю каждого изменения, склеивает дубли, сравнивает
цены с похожими и публикует статический сайт. Утром присылает до трёх лучших новых вариантов в Telegram.

- [Архитектура и план](docs/architecture.md)
- [Исследование источников и рынка](docs/research.md)
- [Правила для разработчиков и агентов](AGENTS.md)

Цены на сайте — цены предложения, а не сделок.

## Разработка

Нужны [uv](https://docs.astral.sh/uv/), Node.js, `age` и `zstd`.

```sh
uv sync --all-groups
export REALT_HOME="$PWD/var"      # отдельное состояние для опытов
uv run realt collect option       # один небольшой источник
uv run realt dedupe && uv run realt export
uv run pytest
```

## Настройка

Личное хранится вне репозитория, в `~/.config/realt/` с правами 0600:

```toml
# config.toml
[telegram]
reader_url = "…"                  # локальный сервис чтения Telegram

[backup]
host = "пользователь@сервер"
directory = "/var/backups/realt"
known_hosts = "~/.config/realt/known_hosts"
recipient = "age1…"               # открытый ключ
identity = "~/.config/realt/backup-key.txt"   # закрытый ключ, нужен только для восстановления

[digest]
criteria = "~/.config/realt/criteria.toml"    # личные критерии отбора
```

`secrets.env` содержит `REALT_BOT_TOKEN`, `REALT_CHAT_ID` и, если карточки идут в топик группы, его номер
`REALT_THREAD_ID` (без этой строки — в общую ленту). Для публикации нужен вход `wrangler login`.

Адрес карточек можно сменить в любой момент: он читается при отправке, а очередь и история показанного от него не
зависят. Если Telegram не принял адрес или у бота нет прав, карточки ждут до 11:00 — исправьте файл и запустите
`realt digest`.

## Эксплуатация (macOS)

```sh
deploy/install.sh                 # поставить текущий коммит и включить расписание
deploy/install.sh --rollback      # вернуть предыдущую версию (база остаётся; копия до обновления — в before-update/)

R=~/.local/share/realt/current/.venv/bin/realt
$R health                         # что не обновилось; код выхода 1 при проблеме
$R run                            # полный цикл вне расписания
$R digest --preview /tmp/cards    # карточки картинками, без отправки
tail -f ~/.local/state/realt/logs/run.log
```

Остановить и включить снова (`run`, `digest`, `health`):

```sh
launchctl bootout   gui/$UID/dev.zifter.realt.run
launchctl bootstrap gui/$UID ~/Library/LaunchAgents/dev.zifter.realt.run.plist
```

### Восстановление из копии

```sh
$R restore /tmp/realt-restored.sqlite3            # последняя копия с сервера
$R restore /tmp/realt-restored.sqlite3 --local    # или с этого компьютера
```

Команда расшифровывает копию, проверяет целостность и печатает число записей. Рабочую базу она не трогает. Чтобы заменить
её, остановите `run` и `digest`, переименуйте `~/.local/state/realt/realt.sqlite3` вместе с файлами `-wal` и `-shm`,
поставьте на её место восстановленный файл и включите расписание.

## Лицензии данных

Геоданные © участники [OpenStreetMap](https://www.openstreetmap.org/copyright), ODbL 1.0. Шрифт карточек — Onest, OFL 1.1.
Факты об объектах принадлежат источникам, на каждый стоит ссылка.

Линии и контуры в `web/plans/plans.json` нарисованы по OpenStreetMap и открыты на тех же условиях, ODbL 1.0. Тексты там
наши, чужие карты и картинки не скопированы, у каждого факта есть ссылка.
