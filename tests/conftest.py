from __future__ import annotations

import sqlite3
from collections.abc import Iterator

import pytest

from realt.db import connect


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    connection = connect(":memory:")
    yield connection
    connection.close()
