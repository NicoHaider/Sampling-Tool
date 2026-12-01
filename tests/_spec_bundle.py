"""Liest die Paket-Filter aus `sampling_tool.spec` (Sprint 99).

Der Spec ist kein importierbares Modul (`Analysis`, `SPECPATH` kommen von
PyInstaller). Die beiden Konstanten sind reine Literale und werden deshalb per
`ast` gelesen – so prüfen die Tests genau das, was der Build benutzt.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Final

SPEC_PATH: Final[Path] = Path(__file__).resolve().parent.parent / "sampling_tool.spec"


def _spec_literal(name: str) -> Any:
    tree = ast.parse(SPEC_PATH.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} fehlt in {SPEC_PATH.name}")


def drop_patterns() -> tuple[tuple[str, str], ...]:
    """`BUNDLE_DROP_PATTERNS`: Paare aus Muster und Begründung."""
    patterns: tuple[tuple[str, str], ...] = _spec_literal("BUNDLE_DROP_PATTERNS")
    return patterns


def excluded_modules() -> tuple[str, ...]:
    """`BUNDLE_EXCLUDED_MODULES`: Python-Module, die PyInstaller nicht einsammelt."""
    return tuple(_spec_literal("BUNDLE_EXCLUDED_MODULES"))


def is_dropped(destination: str) -> bool:
    """Entscheidet wie der Filter im Spec: Zielpfad mit `/`, dann jedes Muster."""
    normalized = destination.replace("\\", "/")
    return any(re.search(pattern, normalized) for pattern, _reason in drop_patterns())


MPL_DATA_DESTINATION: Final[str] = "matplotlib/mpl-data/"


def kept_mpl_fonts(data_dir: Path) -> list[str]:
    """Schriftdateien unter `data_dir/fonts`, die im Paket bleiben – relativ zu
    `data_dir` mit `/`, genau wie der Spec sie dem Font-Listen-Generator gibt."""
    kept = []
    for path in sorted((data_dir / "fonts").rglob("*")):
        relative = path.relative_to(data_dir).as_posix()
        if path.is_file() and not is_dropped(MPL_DATA_DESTINATION + relative):
            kept.append(relative)
    return kept
