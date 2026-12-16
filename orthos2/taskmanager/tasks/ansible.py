"""
Ansible task for scanning machines and storing results in database.

Results are stored via callback plugin in AnsibleScanResult model.
Inventory is generated in-memory by dynamic inventory plugin.
Zero filesystem dependencies for scan results and inventory.
"""

import json
import logging
import shlex
import shutil
from hashlib import sha1
from typing import Any, Dict, List

from django.utils import timezone

from orthos2.data.models import AnsibleScanResult
from orthos2.taskmanager.models import Task
from orthos2.utils.misc import execute

# ansible-playbook: 2 = hosts failed, 4 = hosts unreachable, 6 = both
PARTIAL_RETURNCODES = (2, 4, 6)


class Ansible(Task):

    facts_dir = "/usr/lib/orthos2/ansible"

    def __init__(self, machines: List[str]) -> None:
        """
        Initialize Ansible scan task.

        param machines: List of machine FQDNs to scan via Ansible
        """
        self.logger = logging.getLogger("tasks")
        self.machines = machines

    def execute(self) -> Dict[str, Any]:
        """
        Execute Ansible scan using dynamic inventory plugin.

        The plugin reads machines from database via task hash.
        Results are stored directly to database via callback plugin.
        Zero filesystem I/O for inventory and scan results.

        Return codes 2, 4 and 6 of ansible-playbook (failed and/or unreachable
        hosts) are partial results and only logged as warning.
        """
        if not self.machines:
            self.logger.info("No machines to scan via ansible, skipping")
            return {"scanned": [], "missing": [], "returncode": None}

        ansible_playbook = shutil.which("ansible-playbook")
        if ansible_playbook is None:
            self.logger.error("ansible-playbook is not installed (not found in PATH)")
            raise RuntimeError("ansible-playbook is not installed (not found in PATH)")

        # Generate hash same way as BaseTask.generate_hash()
        hash_input = (
            f"{self.__class__.__name__}"
            f"{self.__class__.__module__}"
            f"{json.dumps(self._Task__arguments)}"  # type: ignore
        ).encode("utf-8")
        task_hash = sha1(hash_input).hexdigest()

        # Record scan start time to identify results from this run
        scan_start = timezone.now()

        command = (
            f"{shlex.quote(ansible_playbook)} "
            f"-i {Ansible.facts_dir}/orthos_dynamic.yml "
            f"{Ansible.facts_dir}/site.yml"
        )
        # The hash is passed per subprocess, os.environ is shared between parallel tasks.
        stdout, stderr, returncode = execute(
            command,
            cwd=Ansible.facts_dir,
            env={"ORTHOS_SCAN_TASK_HASH": task_hash},
        )
        self.logger.debug("Calling: %s - %d", command, returncode)
        self.logger.debug("ansible: %s - %s - %s", stdout, stderr, returncode)

        if returncode == 127:
            self.logger.error("ansible-playbook: command not found: %s", stderr)
            raise RuntimeError(f"Ansible playbook command not found: {stderr}")
        if returncode not in PARTIAL_RETURNCODES and returncode != 0:
            self.logger.error("Ansible playbook failed with return code %d", returncode)
            self.logger.error("stderr: %s", stderr)
            raise RuntimeError(
                f"Ansible playbook failed with return code {returncode}: {stderr}"
            )

        # Check database for scan results from this run
        recent_results = AnsibleScanResult.objects.filter(
            run_date__gte=scan_start, machine__fqdn__in=self.machines
        )

        scanned_machines = set(
            recent_results.values_list("machine__fqdn", flat=True).distinct()
        )
        expected_machines = set(self.machines)
        missing_machines = sorted(expected_machines - scanned_machines)

        if returncode in PARTIAL_RETURNCODES:
            # rc 4 can also be a parser error, so stderr is part of the warning.
            self.logger.warning(
                "Ansible playbook finished with return code %d (failed or "
                "unreachable hosts), no scan result for machines: %s, stderr: %s",
                returncode,
                ", ".join(missing_machines) or "none",
                stderr.strip()[:500],
            )
        elif missing_machines:
            self.logger.warning(
                "No scan results found in database for machines: %s",
                ", ".join(missing_machines),
            )

        self.logger.info(
            "Successfully scanned %d/%d machines via ansible",
            len(scanned_machines),
            len(expected_machines),
        )
        return {
            "scanned": sorted(scanned_machines),
            "missing": missing_machines,
            "returncode": returncode,
        }
