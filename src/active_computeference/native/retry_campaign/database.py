"""Owned disposable PostgreSQL cluster for cross-layer request transactions."""

from __future__ import annotations

import json
import shutil
import socket
import tempfile
from pathlib import Path


class Database:
    def __init__(self, path: Path, run):
        self.path, self.run, self.commands, self.started = path, run, [], False
        choices = sorted(Path("/usr/lib/postgresql").glob("*/bin/initdb"))
        if not choices or not shutil.which("psql"):
            raise FileNotFoundError("native PostgreSQL initdb/psql unavailable")
        self.bin = choices[-1].parent
        self.unix = Path(tempfile.mkdtemp(prefix="gnn-retry-pg-"))
        with socket.socket() as socket_:
            socket_.bind(("127.0.0.1", 0))
            self.port = socket_.getsockname()[1]
        self.data, self.log = path / "data", path / "postgresql.log"
        self.connection = {
            "psql": shutil.which("psql"),
            "socket": str(self.unix),
            "port": self.port,
            "user": "gnn",
        }

    def command(self, argv):
        row = self.run(argv, cwd=self.path, timeout=20)
        self.commands.append(row)
        (self.path / ("database-command-" + str(len(self.commands)) + ".json")).write_text(
            json.dumps(row, sort_keys=True)
        )
        if row.get("returncode") != 0 or row.get("output_truncated") is not False:
            raise RuntimeError("owned retry database command failed; raw output retained")
        return row

    def sql(self, text):
        script = self.path / ("query-" + str(len(self.commands)) + ".sql")
        script.write_text("\\set ON_ERROR_STOP on\n" + text + "\n")
        return self.command(
            [
                self.connection["psql"],
                "-X",
                "-A",
                "-t",
                "-h",
                str(self.unix),
                "-p",
                str(self.port),
                "-U",
                "gnn",
                "-d",
                "postgres",
                "-f",
                str(script),
            ]
        )

    def start(self):
        self.path.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.command(
            [str(self.bin / "initdb"), "-D", str(self.data), "-A", "trust", "--no-locale", "-U", "gnn"]
        )
        options = (
            '-h "" -p ' + str(self.port) + " -k " + str(self.unix) + " -c fsync=on -c synchronous_commit=on"
        )
        self.command(
            [
                str(self.bin / "pg_ctl"),
                "-D",
                str(self.data),
                "-o",
                options,
                "-l",
                str(self.log),
                "-w",
                "-t",
                "10",
                "start",
            ]
        )
        self.started = True
        self.sql(
            "CREATE TABLE receipts(key UUID PRIMARY KEY, request_id UUID NOT NULL, checksum BIGINT NOT NULL);\n"
            "CREATE TABLE slots(k INT PRIMARY KEY,v INT NOT NULL); INSERT INTO slots VALUES(1,1),(2,1);"
        )
        return self.connection

    def finish(self):
        if self.started:
            self.command(
                [str(self.bin / "pg_ctl"), "-D", str(self.data), "-m", "fast", "-w", "-t", "10", "stop"]
            )
            self.started = False
        result = {
            "commands": self.commands,
            "log": self.log.read_text(errors="replace")[-262144:] if self.log.is_file() else None,
            "fault_scope": "only owned disposable cluster/process; no external database or outer VM reset",
        }
        shutil.rmtree(self.unix)
        return result
