"""The installer must say why it stops: its shortcut runs without a terminal."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from monitor import SessionScanner

HERE = Path(__file__).resolve().parent


@pytest.mark.skipif(sys.platform == "win32", reason="bash installer, Linux only")
def test_installer_refuses_old_python(tmp_path):
    fake = tmp_path / "bin" / "python3"
    fake.parent.mkdir()
    # stands for an old Python: the version check is the first thing it is asked
    fake.write_text("#!/bin/sh\n[ \"$1\" = -V ] && echo Python 3.10.0\nexit 1\n")
    fake.chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path), "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(["bash", str(HERE / "install-linux.sh")], env=env,
                          capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode == 1
    assert "Python 3.12 or newer is needed" in done.stderr
    assert not list(tmp_path.rglob("*.desktop"))


def test_missing_claude_folder_is_reported_in_english(tmp_path):
    scanner = SessionScanner(root=tmp_path)
    assert scanner.scan(quiet_seconds=300.0) == []
    assert scanner.last_error.startswith("folder not found:")
