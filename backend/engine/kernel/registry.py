"""Kernel factory: ``NETGEO_KERNEL`` selects the implementation (only ``python`` exists today)."""
from __future__ import annotations

import os
from collections.abc import Callable

from .contract import Kernel
from .python_kernel import PythonKernel

_FACTORIES: dict[str, Callable[[], Kernel]] = {"python": PythonKernel}


def get_kernel_factory(name: str | None = None) -> Callable[[], Kernel]:
    name = (name or os.environ.get("NETGEO_KERNEL") or "python").strip().lower()
    try:
        return _FACTORIES[name]
    except KeyError:
        raise ValueError(f"unknown kernel {name!r}; available: {sorted(_FACTORIES)}") from None
