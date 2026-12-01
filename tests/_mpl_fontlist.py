"""Font-Listen-Generator aus den Tests aufrufen (Sprint 100)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Final

GENERATOR: Final[Path] = (
    Path(__file__).resolve().parent.parent / "scripts" / "build_mpl_fontlist.py"
)


def run_generator(
    keep: list[str], out_dir: Path, caller_config_dir: Path
) -> subprocess.CompletedProcess[str]:
    """Startet `scripts/build_mpl_fontlist.py` wie der Spec; `caller_config_dir`
    ist das `MPLCONFIGDIR` des Aufrufers, das der Generator nicht anfassen darf."""
    keep_file = out_dir.parent / f"{out_dir.name}-keep.txt"
    keep_file.write_text("\n".join(keep) + "\n", encoding="utf-8")
    env = {**os.environ, "MPLCONFIGDIR": str(caller_config_dir)}
    return subprocess.run(
        [sys.executable, str(GENERATOR), "--keep-file", str(keep_file), "--out", str(out_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=300,
        check=False,
    )
