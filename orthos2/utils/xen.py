"""
Helpers for Xen hypervisor information.
"""

import math
from typing import Dict

_INT_KEYS = (
    "total_memory",
    "nr_cpus",
    "threads_per_core",
    "cores_per_socket",
    "nr_nodes",
)


def parse_xen_info(text: str) -> Dict[str, int]:
    """
    Extract the numeric hardware values from the output of ``xl info``.

    ``cpu_mhz`` is rounded half up (3392.5 -> 3393).
    Unknown, missing and non-numeric entries are skipped, so the result may be empty.
    """
    result: Dict[str, int] = {}
    if not isinstance(text, str):
        return result
    for line in text.splitlines():
        # Values like hw_caps or xen_changeset contain colons themselves.
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key = key.strip()
        value = value.strip()
        try:
            if key in _INT_KEYS:
                result[key] = int(value)
            elif key == "cpu_mhz":
                result[key] = math.floor(float(value) + 0.5)
        except (ValueError, OverflowError):
            continue
    return result
