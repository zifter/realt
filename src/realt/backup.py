"""Резервные копии: согласованный снимок → проверка → сжатие → шифрование → своя папка на сервере.

Шифруем открытым ключом age: закрытый нужен только для восстановления и в ежедневной работе не участвует.
Адрес сервера, каталог и ключи заданы в личном конфиге, раздел [backup].
"""

from __future__ import annotations

import hashlib
import re
import shlex
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from realt.db import connect
from realt.jobs import StepFailed, command
from realt.settings import Settings, config

# Удаляем только то, что сами создали: имя проверяется целиком.
NAME = re.compile(r"realt-\d{8}T\d{6}Z\.sqlite3\.zst\.age")
TABLES = ("listing", "event", "price_point", "run")


@dataclass(frozen=True)
class Target:
    host: str
    directory: str
    known_hosts: Path
    recipient: str
    identity: Path
    keep_remote: int
    keep_local: int

    @classmethod
    def load(cls) -> Target:
        raw = config("backup")
        if not raw.get("host") or not raw.get("recipient"):
            raise StepFailed("резервное копирование не настроено")
        directory = str(raw.get("directory", "/var/backups/realt"))
        if not re.fullmatch(r"/[\w./-]+/realt", directory) or ".." in directory:
            raise StepFailed("каталог копий должен быть отдельным и заканчиваться на /realt")
        return cls(
            host=str(raw["host"]),
            directory=directory,
            known_hosts=Path(str(raw["known_hosts"])).expanduser(),
            recipient=str(raw["recipient"]),
            identity=Path(str(raw.get("identity", "~/.config/realt/backup-key.txt"))).expanduser(),
            keep_remote=int(raw.get("keep_remote", 30)),
            keep_local=int(raw.get("keep_local", 7)),
        )

    def options(self) -> list[str]:
        return [
            "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={self.known_hosts}",
            "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "ConnectTimeout=20",
        ]  # fmt: skip

    def ssh(self, script: str) -> str:
        return command(["ssh", *self.options(), self.host, script], timeout=120)


def snapshot(source: Path, target: Path) -> dict[str, int]:
    """Согласованная копия живой базы и её проверка."""
    db = connect(source, readonly=True)
    copy = sqlite3.connect(target)
    try:
        db.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")
    finally:
        copy.close()
        db.close()
    return check(target)


def check(path: Path) -> dict[str, int]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if (state := db.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise StepFailed(f"копия повреждена: {state}"[:200])
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise StepFailed("в копии нарушены связи таблиц")
        return {name: int(db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]) for name in TABLES}
    except sqlite3.DatabaseError as error:
        raise StepFailed(f"копия не читается: {error}") from error
    finally:
        db.close()


def expired(names: list[str], keep: int) -> list[str]:
    ours = sorted(n for n in names if NAME.fullmatch(n))
    return ours[:-keep] if len(ours) > keep else []


def abandoned(name: str) -> bool:
    """Хвост нашей же прерванной отправки."""
    return name.endswith(".part") and NAME.fullmatch(name.removesuffix(".part")) is not None


def create(settings: Settings) -> str:
    target = Target.load()
    settings.backups.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = f"realt-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.sqlite3.zst.age"
    final = settings.backups / name
    with tempfile.TemporaryDirectory(dir=settings.home) as folder:
        plain, packed, sealed = (Path(folder) / x for x in ("db.sqlite3", "db.zst", "db.age"))
        counts = snapshot(settings.db, plain)
        command(["zstd", "-q", "-10", "-T1", str(plain), "-o", str(packed)])
        command(["age", "-r", target.recipient, "-o", str(sealed), str(packed)])
        sealed.chmod(0o600)
        sealed.replace(final)
    for old in expired([p.name for p in settings.backups.iterdir()], target.keep_local):
        (settings.backups / old).unlink()
    size = final.stat().st_size
    upload(target, final)
    return f"{name}: {size // 1024} КБ, объявлений {counts['listing']}, событий {counts['event']}"


def upload(target: Target, path: Path) -> None:
    folder = shlex.quote(target.directory)
    free = target.ssh(
        f"umask 077; mkdir -p {folder} && chmod 700 {folder} && df -Pk {folder} | tail -1"
    ).split()
    size = path.stat().st_size
    if len(free) < 4 or int(free[3]) * 1024 < max(size * 5, 500_000_000):
        raise StepFailed("на сервере мало свободного места, копия не отправлена")
    part = f"{target.directory}/{path.name}.part"
    command(["scp", "-q", *target.options(), str(path), f"{target.host}:{part}"], timeout=900)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if target.ssh(f"chmod 600 {shlex.quote(part)} && sha256sum {shlex.quote(part)}").split()[:1] != [digest]:
        target.ssh(f"rm -- {shlex.quote(part)}")
        raise StepFailed("контрольная сумма копии на сервере не совпала")
    target.ssh(f"mv {shlex.quote(part)} {shlex.quote(f'{target.directory}/{path.name}')}")
    names = target.ssh(f"ls -1 {folder}").split()
    old = expired(names, target.keep_remote) + [n for n in names if abandoned(n)]
    if old:
        target.ssh("rm -- " + " ".join(shlex.quote(f"{target.directory}/{n}") for n in old))


def restore(
    settings: Settings, destination: Path, name: str | None = None, *, local: bool = False
) -> dict[str, int]:
    """Скачать копию, расшифровать, проверить и положить рядом. Рабочую базу не трогает."""
    target = Target.load()
    if destination.exists():
        raise StepFailed("файл назначения уже существует")
    if local:
        names = [p.name for p in settings.backups.iterdir()]
    else:
        names = target.ssh(f"ls -1 {shlex.quote(target.directory)}").split()
    ours = sorted(n for n in names if NAME.fullmatch(n))
    chosen = name or (ours[-1] if ours else None)
    if chosen is None or chosen not in ours:
        raise StepFailed("подходящей копии нет")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        sealed, packed, plain = (Path(folder) / x for x in ("db.age", "db.zst", "db.sqlite3"))
        if local:
            shutil.copyfile(settings.backups / chosen, sealed)
        else:
            command(
                ["scp", "-q", *target.options(), f"{target.host}:{target.directory}/{chosen}", str(sealed)],
                timeout=900,
            )
        command(["age", "-d", "-i", str(target.identity), "-o", str(packed), str(sealed)])
        command(["zstd", "-q", "-d", str(packed), "-o", str(plain)])
        counts = check(plain)
        plain.chmod(0o600)
        plain.replace(destination)
    return counts
