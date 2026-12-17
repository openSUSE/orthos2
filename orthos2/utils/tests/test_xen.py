import json
import os
import subprocess
import sys

from django.test import SimpleTestCase

from orthos2.utils.tests.xen_samples import XL_INFO_DOM0_SAMPLE
from orthos2.utils.xen import parse_xen_info

XEN_FACT = os.path.join(
    os.path.dirname(__file__),
    "..",
    "..",
    "meta",
    "data",
    "ansible",
    "roles",
    "add_custom_facts",
    "files",
    "facts.d",
    "xen.fact",
)


class ParseXenInfoTest(SimpleTestCase):
    def test_parse_xen_info_dom0_sample(self) -> None:
        # Act
        result = parse_xen_info(XL_INFO_DOM0_SAMPLE)

        # Assert
        assert result == {
            "total_memory": 16292,
            "nr_cpus": 8,
            "threads_per_core": 2,
            "cores_per_socket": 4,
            "nr_nodes": 1,
            "cpu_mhz": 3392,
        }

    def test_parse_xen_info_cpu_mhz_rounds_half_up(self) -> None:
        # Arrange / Act
        half = parse_xen_info("cpu_mhz : 3392.5\n")
        down = parse_xen_info("cpu_mhz : 1800.4\n")

        # Assert
        assert half == {"cpu_mhz": 3393}
        assert down == {"cpu_mhz": 1800}

    def test_parse_xen_info_empty_and_garbage(self) -> None:
        # Act / Assert
        assert parse_xen_info("") == {}
        assert parse_xen_info("no colon here\n::\n : \n\x00\xff garbage") == {}

    def test_parse_xen_info_ignores_non_numeric_values(self) -> None:
        # Arrange
        text = "nr_cpus : many\ntotal_memory : 1024\ncpu_mhz : fast\nnr_nodes :\n"

        # Act
        result = parse_xen_info(text)

        # Assert
        assert result == {"total_memory": 1024}

    def test_xen_fact_on_non_xen_host(self) -> None:
        # Act
        completed = subprocess.run(
            [sys.executable, XEN_FACT],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

        # Assert
        assert completed.returncode == 0
        data = json.loads(completed.stdout)
        assert data["role"] in ("none", "guest")
        assert data["toolstack"] is None
        assert data["info_raw"] == ""
