"""
Ansible scan result models.
"""

import logging
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Dict

from django.db import models
from django.utils import timezone

from orthos2.data.models.system import System
from orthos2.utils.misc import normalize_ascii
from orthos2.utils.xen import parse_xen_info

if TYPE_CHECKING:
    from orthos2.data.models.machine import Machine
    from orthos2.types import OptionalMachineForeignKey

logger = logging.getLogger("tasks")


class AnsibleScanResult(models.Model):
    """
    Historical record of Ansible fact gathering runs.

    Each scan creates a new record linked directly via machine PK.
    """

    # Direct link to Machine via PK (null only if callback error)
    machine: "OptionalMachineForeignKey" = models.ForeignKey(
        "Machine",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="ansible_scan_results",
        help_text="Machine this scan belongs to",
    )

    # Timing
    run_date = models.DateTimeField(
        default=timezone.now, db_index=True, help_text="When this scan was executed"
    )

    # Raw Ansible output
    facts_raw = models.JSONField(help_text="Complete ansible_facts dictionary as JSON")

    # Metadata
    ansible_version = models.CharField(
        max_length=50, blank=True, help_text="Ansible version used for this scan"
    )

    class Meta:
        ordering = ["-run_date"]
        indexes = [
            models.Index(fields=["machine", "-run_date"]),
        ]

    def __str__(self):
        return f"AnsibleScan({self.machine}, {self.run_date})"

    def apply_to_machine(self):
        """
        Parse facts_raw and update the linked Machine's fields.
        """
        if not self.machine:
            raise ValueError("Cannot apply to machine: no machine linked")

        machine = self.machine
        facts = self.facts_raw

        # Update CPU fields
        machine.cpu_physical = facts.get("ansible_processor_count", 1)
        threads_per_core = facts.get("ansible_processor_threads_per_core", 1) or 1

        # ansible_processor is a flat list of [index, vendor, model, index, vendor, model, ...]
        # Counting the numeric string entries gives the actual total logical CPU count.
        # This avoids using ansible_processor_count * ansible_processor_cores which can be
        # inflated on some Xen configurations where both values equal the total vCPU count.
        processors_list = facts.get("ansible_processor", [])
        actual_logical_cpus = sum(
            1 for x in processors_list if isinstance(x, str) and x.isdigit()
        )

        if actual_logical_cpus > 0:
            machine.cpu_threads = actual_logical_cpus
            machine.cpu_cores = max(actual_logical_cpus // threads_per_core, 1)
        else:
            machine.cpu_cores = machine.cpu_physical * facts.get(
                "ansible_processor_cores", 1
            )
            machine.cpu_threads = machine.cpu_cores * threads_per_core

        # The fact reports GHz, the field is MHz; str() avoids float artefacts.
        cpu_speed_ghz = (
            facts.get("ansible_local", {}).get("cpuinfo", {}).get("cpuspeed", 0.0)
        )
        machine.cpu_speed = Decimal(str(cpu_speed_ghz)) * 1000
        machine.cpu_flags = (
            facts.get("ansible_local", {}).get("cpuinfo", {}).get("flags", "")
        )
        machine.cpu_id = (
            facts.get("ansible_local", {}).get("cpuinfo", {}).get("cpuid", "")
        )

        # Update CPU model
        if processors_list and isinstance(processors_list, list):
            # ansible_processor contains: counts, vendor names, and model strings
            # We need to skip numeric entries and vendor names to get the actual model
            vendor_names = {"GenuineIntel", "AuthenticAMD", "ARM", "AARCH64"}

            for proc in processors_list:
                if isinstance(proc, str) and not proc.isdigit():
                    # Skip vendor name entries
                    if proc in vendor_names:
                        continue

                    # This should be the actual CPU model string
                    machine.cpu_model = proc
                    break

        # Update RAM
        if "ansible_memtotal_mb" in facts:
            machine.ram_amount = facts["ansible_memtotal_mb"]

        # Update kernel options
        cmdline = facts.get("ansible_cmdline", {})
        if isinstance(cmdline, dict):
            machine.kernel_options_discovered = " ".join(
                f"{k}={v}" if v else k for k, v in cmdline.items()
            )

        # Update disk information
        devices = facts.get("ansible_devices", {})
        if devices:
            # Find primary disk (usually sda or nvme0n1)
            for disk_name in ["sda", "nvme0n1", "vda"]:
                if disk_name in devices:
                    disk = devices[disk_name]
                    size_gb = disk.get("size", "").replace("GB", "").strip()
                    try:
                        machine.disk_primary_size = int(float(size_gb))
                    except (ValueError, TypeError):
                        pass

                    # Determine disk type (SSD vs HDD)
                    rotational = disk.get("rotational", "1")
                    machine.disk_type = "HDD" if rotational == "1" else "SSD"
                    break

        # Update BIOS information
        machine.bios_version = facts.get("ansible_bios_version", "")
        try:
            bios_date = facts.get("ansible_bios_date", "")
            if bios_date == "NA":
                bios_date = None
            if bios_date:
                # Django date fields must be in "%Y-%m-%d" format
                machine.bios_date = datetime.strptime(
                    bios_date, "%m/%d/%Y"  # type: ignore
                ).strftime("%Y-%m-%d")
        except (ValueError, TypeError):
            logger.exception("Could not parse bios date [%s]", machine.fqdn)

        machine.efi = facts.get("ansible_local", {}).get("efi", {}).get("efi", False)

        # Update virtualization capability
        virt_role = facts.get("ansible_virtualization_role", "")
        virt_type = facts.get("ansible_virtualization_type", "")
        machine.vm_capable = virt_role == "host"
        machine.virtualization_role = self._virtualization_role(
            facts, virt_role, virt_type
        )

        # Correct system type when Ansible identifies this machine as a VM guest
        # but it is currently labeled as a non-virtual system (e.g., BareMetal).
        if virt_role == "guest" and machine.system and not machine.system.virtual:
            virt_type_to_system_name = {
                "xen": "VM XEN",
                "kvm": "VM KVM",
            }
            system_name = virt_type_to_system_name.get(virt_type.lower())
            if system_name:
                try:
                    machine.system = System.objects.get(name=system_name)
                    logger.info(
                        "Updated system type for '%s' to '%s' based on Ansible facts",
                        machine.fqdn,
                        system_name,
                    )
                except System.DoesNotExist:
                    logger.warning(
                        "System type '%s' not found, cannot correct type for VM '%s'",
                        system_name,
                        machine.fqdn,
                    )

        # Update hardware info fields (large text dumps)
        machine.lspci = normalize_ascii(
            facts.get("ansible_local", {})
            .get("lspci", {})
            .get("-vvv -nn", {})
            .get("stdout", "")
        )
        machine.lsmod = normalize_ascii(
            facts.get("ansible_local", {})
            .get("lsmod", {})
            .get("noargs", {})
            .get("stdout", "")
        )
        machine.lsusb = normalize_ascii(
            facts.get("ansible_local", {})
            .get("lsusb", {})
            .get("noargs", {})
            .get("stdout", "")
        )
        machine.lsscsi = normalize_ascii(
            facts.get("ansible_local", {})
            .get("lsscsi", {})
            .get("-s", {})
            .get("stdout", "")
        )
        machine.dmesg = normalize_ascii(
            (
                facts.get("ansible_local", {})
                .get("dmesg", {})
                .get("-xl", {})
                .get("stdout", "")
            )
        )
        machine.dmidecode = normalize_ascii(
            (
                facts.get("ansible_local", {})
                .get("dmidecode", {})
                .get("noargs", {})
                .get("stdout", "")
            )
        )
        machine.hwinfo = normalize_ascii(
            (
                facts.get("ansible_local", {})
                .get("hwinfo", {})
                .get("full", {})
                .get("stdout", "")
            )
        )
        machine.last = (
            facts.get("ansible_local", {})
            .get("last", {})
            .get("latest", {})
            .get("stdout", "")
        )
        machine.ipmi = facts.get("ansible_local", {}).get("ipmi", {}).get("ipmi", False)

        self._apply_xen_dom0_hardware(machine)

        machine.save()

    @staticmethod
    def _virtualization_role(
        facts: Dict[str, Any], virt_role: str, virt_type: str
    ) -> str:
        """
        Derive the virtualization role of a machine from its facts.
        """
        xen_fact = facts.get("ansible_local", {}).get("xen")
        xen_role = xen_fact.get("role") if isinstance(xen_fact, dict) else ""
        virt_role = virt_role or ""
        virt_type = (virt_type or "").lower()
        if xen_role == "dom0":
            return "xen_dom0"
        if xen_role == "guest" or (virt_role == "guest" and virt_type == "xen"):
            return "xen_guest"
        if virt_type == "kvm" and virt_role == "host":
            return "kvm_host"
        if virt_type == "kvm" and virt_role == "guest":
            return "kvm_guest"
        return "none"

    def _apply_xen_dom0_hardware(self, machine: "Machine") -> None:
        """
        Replace the dom0's own share of CPUs and RAM with the real hardware.

        A dom0 only sees its own vCPUs and memory in the generic facts, ``xl info``
        reports what the host really has.
        """
        xen_fact = self.facts_raw.get("ansible_local", {}).get("xen", {})
        if not isinstance(xen_fact, dict) or xen_fact.get("role") != "dom0":
            return
        info = parse_xen_info(xen_fact.get("info_raw") or "")
        nr_cpus = info.get("nr_cpus", 0)
        if nr_cpus <= 0:
            return

        threads_per_core = info.get("threads_per_core", 0)
        cores_per_socket = info.get("cores_per_socket", 0)
        machine.cpu_threads = nr_cpus
        machine.cpu_cores = max(nr_cpus // (threads_per_core or 1), 1)
        if threads_per_core > 0 and cores_per_socket > 0:
            machine.cpu_physical = max(
                nr_cpus // (cores_per_socket * threads_per_core), 1
            )
        if "cpu_mhz" in info:
            machine.cpu_speed = Decimal(info["cpu_mhz"])
        if "total_memory" in info:
            machine.ram_amount = info["total_memory"]
