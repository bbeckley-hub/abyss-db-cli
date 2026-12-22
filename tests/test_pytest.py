"""pytest wrapper around test_cli.py."""
import subprocess
import sys
from pathlib import Path


def test_full_suite():
    repo = Path(__file__).resolve().parent.parent
    script = repo / "tests" / "test_cli.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, (
        f"CLI test suite failed:\n\n{result.stdout}\n\n{result.stderr}"
    )
