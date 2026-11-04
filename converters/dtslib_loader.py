"""Locate the externally fetched dtslib package (GPL-3.0, not part of this repository).

dtslib is pinned in converters/dependencies.json and fetched by
converters/fetch_dtslib.py into third_party/io_scene_dts (gitignored).
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

DTSLIB_CHECKOUT = Path(__file__).resolve().parents[1] / "third_party" / "io_scene_dts"


def require_dtslib() -> None:
    """Make ``import dtslib`` resolvable or raise ImportError with fetch instructions.

    A dtslib already importable (for example through PYTHONPATH) wins over the
    fetched checkout.
    """
    if importlib.util.find_spec("dtslib") is not None:
        return
    if (DTSLIB_CHECKOUT / "dtslib" / "__init__.py").is_file():
        sys.path.insert(0, str(DTSLIB_CHECKOUT))
        return
    raise ImportError(
        "dtslib is required for DTS conversion but was not found. Run "
        "'python3 converters/fetch_dtslib.py' to fetch the pinned GPL-3.0 copy into "
        f"{DTSLIB_CHECKOUT}, or put an io_scene_dts checkout on PYTHONPATH."
    )
