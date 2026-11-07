"""Kernel package (K1): contract + PythonKernel + registry. No caller uses it yet (migration starts in K2)."""
from .contract import (
           EventSpec,
           Kernel,
           KernelSnapshot,
           ReplayUnsupported,
           ScenarioSpec,
           StepResult,
)
from .python_kernel import PythonKernel
from .registry import get_kernel_factory

__all__ = ["EventSpec", "Kernel", "KernelSnapshot", "PythonKernel", "ReplayUnsupported",
           "ScenarioSpec", "StepResult", "get_kernel_factory"]
