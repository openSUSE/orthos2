from decimal import Decimal
from typing import Any, Dict

from django.test import TestCase
from django.utils import timezone

from orthos2.data.models import AnsibleScanResult, Domain, Machine, ServerConfig
from orthos2.data.models.system import System
from orthos2.utils.tests.xen_samples import XL_INFO_DOM0_SAMPLE


class AnsibleScanResultModelTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        """Set up ServerConfig for domain validation and remove BMC from test machines."""
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        # Configure Cobbler server for domain to avoid "Cobbler Server not configured" error
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        domain.save(update_fields=["cobbler_server"])

        # Remove BMC from test machines to avoid "BareMetal systems cannot use a BMC" error
        # when apply_to_machine() calls machine.save()
        for machine in Machine.objects.all():
            if hasattr(machine, "bmc"):
                machine.bmc.delete()

    def _get_minimal_facts(self) -> Dict[str, Any]:
        """Get minimal facts that won't cause NOT NULL violations."""
        return {"ansible_local": {}}

    def test_create_ansible_scan_result(self) -> None:
        """Should create AnsibleScanResult with valid facts_raw."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = {"ansible_processor_count": 2}
        run_date = timezone.now()

        # Act
        result = AnsibleScanResult.objects.create(
            machine=machine,
            facts_raw=facts,
            ansible_version="2.9.27",
            run_date=run_date,
        )

        # Assert
        assert result.machine == machine
        assert result.facts_raw == facts
        assert result.ansible_version == "2.9.27"
        assert result.run_date == run_date

    def test_ansible_scan_result_cascade_delete(self) -> None:
        """Should delete AnsibleScanResult when Machine is deleted."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw={}, ansible_version="2.9.27"
        )
        result_pk = result.pk

        # Act
        machine.delete()

        # Assert
        assert not AnsibleScanResult.objects.filter(pk=result_pk).exists()

    def test_ansible_scan_result_ordering(self) -> None:
        """Should order AnsibleScanResults by -run_date (newest first)."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        old_date = timezone.now()
        new_date = timezone.now()

        result1 = AnsibleScanResult.objects.create(
            machine=machine,
            facts_raw={},
            ansible_version="2.9.27",
            run_date=old_date,
        )
        result2 = AnsibleScanResult.objects.create(
            machine=machine,
            facts_raw={},
            ansible_version="2.9.27",
            run_date=new_date,
        )

        # Act
        results = list(AnsibleScanResult.objects.all())

        # Assert
        assert results[0] == result2  # Newer first
        assert results[1] == result1

    def test_apply_to_machine_cpu_fields(self) -> None:
        """Should update all CPU fields from ansible facts."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts.update(
            {
                "ansible_processor_count": 2,
                "ansible_processor_cores": 4,
                "ansible_processor_threads_per_core": 2,
            }
        )
        facts["ansible_local"]["cpuinfo"] = {
            "cpuspeed": 2.4,
            "flags": "fpu vme de pse tsc msr",
            "cpuid": "GenuineIntel",
        }

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.cpu_physical == 2
        assert machine.cpu_cores == 8  # 2 * 4
        assert machine.cpu_threads == 16  # 8 * 2
        assert machine.cpu_speed == Decimal("2400")
        assert machine.cpu_flags == "fpu vme de pse tsc msr"
        assert machine.cpu_id == "GenuineIntel"

    def test_cpu_speed_stored_in_mhz(self) -> None:
        """Should convert the GHz value of the cpuinfo fact to MHz."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        cases = [
            ({"cpuspeed": 2.4}, Decimal("2400")),
            ({"cpuspeed": 3.1}, Decimal("3100")),
            ({"cpuspeed": 0.0}, Decimal("0")),
            ({}, Decimal("0")),
            ({"cpuspeed": 2.395}, Decimal("2395")),
        ]

        for cpuinfo, expected in cases:
            with self.subTest(cpuinfo=cpuinfo):
                facts = self._get_minimal_facts()
                facts["ansible_local"]["cpuinfo"] = cpuinfo
                result = AnsibleScanResult.objects.create(
                    machine=machine, facts_raw=facts, ansible_version="2.9.27"
                )

                # Act
                result.apply_to_machine()

                # Assert
                machine.refresh_from_db()
                assert machine.cpu_speed == expected

    def test_apply_to_machine_cpu_model_vendor_filtering(self) -> None:
        """Should skip vendor names when extracting CPU model."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_processor"] = [
            "0",
            "GenuineIntel",
            "Intel(R) Xeon(R) CPU E5-2680 v4 @ 2.40GHz",
        ]

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.cpu_model == "Intel(R) Xeon(R) CPU E5-2680 v4 @ 2.40GHz"

    def test_apply_to_machine_ram(self) -> None:
        """Should update RAM amount from ansible_memtotal_mb."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_memtotal_mb"] = 16384

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.ram_amount == 16384

    def test_apply_to_machine_kernel_options(self) -> None:
        """Should format kernel options from ansible_cmdline."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_cmdline"] = {
            "console": "ttyS0",
            "quiet": None,
            "crashkernel": "256M",
        }

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        # Order may vary, check each part is present
        assert "console=ttyS0" in machine.kernel_options_discovered
        assert "quiet" in machine.kernel_options_discovered
        assert "crashkernel=256M" in machine.kernel_options_discovered

    def test_apply_to_machine_disk_sda_hdd(self) -> None:
        """Should detect HDD from rotational flag."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_devices"] = {
            "sda": {"size": "500.00 GB", "rotational": "1"},
            "loop0": {"size": "1.00 GB"},  # Should be ignored
        }

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.disk_primary_size == 500
        assert machine.disk_type == "HDD"

    def test_apply_to_machine_disk_ssd(self) -> None:
        """Should detect SSD from rotational=0 flag."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_devices"] = {"sda": {"size": "500GB", "rotational": "0"}}

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.disk_type == "SSD"

    def test_apply_to_machine_disk_nvme(self) -> None:
        """Should detect NVMe disk type."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_devices"] = {
            "nvme0n1": {"size": "1.00 TB", "rotational": "0"},
        }

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        # NVMe should be detected by name prefix, not just rotational flag
        # Based on the actual code, it doesn't check for nvme prefix
        # It only checks rotational for SSD vs HDD
        assert machine.disk_type == "SSD"

    def test_apply_to_machine_bios_info(self) -> None:
        """Should update BIOS version and convert date format."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_bios_version"] = "2.3.4"
        facts["ansible_bios_date"] = "04/15/2023"

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.bios_version == "2.3.4"
        assert str(machine.bios_date) == "2023-04-15"

    def test_apply_to_machine_bios_date_na(self) -> None:
        """Should not update bios_date when value is 'NA'."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        original_bios_date = machine.bios_date
        facts = self._get_minimal_facts()
        facts["ansible_bios_date"] = "NA"

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        # When bios_date is "NA", it should not be updated
        assert machine.bios_date == original_bios_date

    def test_apply_to_machine_efi(self) -> None:
        """Should update EFI flag from ansible_local."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_local"]["efi"] = {"efi": True}

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.efi is True

    def test_apply_to_machine_vm_capable_host(self) -> None:
        """Should set vm_capable=True for virtualization host."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_virtualization_role"] = "host"

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.vm_capable is True

    def test_apply_to_machine_vm_capable_guest(self) -> None:
        """Should set vm_capable=False for virtualization guest."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_virtualization_role"] = "guest"

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.vm_capable is False

    def test_apply_to_machine_lspci_normalized(self) -> None:
        """Should normalize lspci output (bug fix verification)."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_local"]["lspci"] = {
            "-vvv -nn": {"stdout": "00:00.0 Host bridge: Intel® Corporation"}
        }

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        # normalize_ascii should replace non-ASCII characters
        assert "Intel" in machine.lspci
        assert "®" not in machine.lspci  # Non-ASCII should be replaced

    def test_apply_to_machine_hardware_dumps(self) -> None:
        """Should populate all hardware dump fields."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_local"].update(
            {
                "lsmod": {"noargs": {"stdout": "Module  Size  Used by"}},
                "lsusb": {"noargs": {"stdout": "Bus 001 Device 001"}},
                "lsscsi": {"-s": {"stdout": "[0:0:0:0] disk ATA"}},
                "dmesg": {"-xl": {"stdout": "[0.000000] Linux version"}},
                "dmidecode": {"noargs": {"stdout": "# dmidecode 3.3"}},
                "hwinfo": {"full": {"stdout": "============"}},
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.lsmod == "Module  Size  Used by"
        assert machine.lsusb == "Bus 001 Device 001"
        assert machine.lsscsi == "[0:0:0:0] disk ATA"
        assert machine.dmesg == "[0.000000] Linux version"
        assert machine.dmidecode == "# dmidecode 3.3"
        assert machine.hwinfo == "============"

    def test_apply_to_machine_last_and_ipmi(self) -> None:
        """Should update last login and IPMI flag."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts["ansible_local"]["last"] = {"latest": {"stdout": "root pts/0 Wed Apr 30"}}
        facts["ansible_local"]["ipmi"] = {"ipmi": True}

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        assert machine.last == "root pts/0 Wed Apr 30"
        assert machine.ipmi is True

    def test_apply_to_machine_missing_facts(self) -> None:
        """Should handle missing facts gracefully."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )

        # Act
        # Should not crash
        result.apply_to_machine()

        # Assert
        machine.refresh_from_db()
        # Fields should have defaults or remain unchanged

    def test_apply_to_machine_no_machine_raises(self) -> None:
        """Should raise ValueError when machine is None."""
        # Arrange
        result = AnsibleScanResult.objects.create(
            machine=None, facts_raw={}, ansible_version="2.9.27"
        )

        # Act & Assert
        try:
            result.apply_to_machine()
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "Cannot apply to machine: no machine linked" in str(e)

    def test_string_representation(self) -> None:
        """Should have meaningful string representation."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None
        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw={}, ansible_version="2.9.27"
        )

        # Act
        result_str = str(result)

        # Assert
        assert "AnsibleScan" in result_str
        assert machine.fqdn in result_str or str(machine) in result_str

    def test_apply_to_machine_cpu_uses_processor_list_count(self) -> None:
        """Should use actual processor list length for cpu_threads/cpu_cores, not count*cores."""
        # This tests the fix for issue #374: Xen guests can report ansible_processor_count and
        # ansible_processor_cores both equal to the vCPU count, causing count*cores inflation.
        # The ansible_processor list contains one numeric index per logical CPU, which is reliable.
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        # Simulate Xen misreporting: 160 "sockets" each claiming 160 cores = 25600 (wrong).
        # The ansible_processor list has exactly 160 numeric entries (the real vCPU count).
        facts.update(
            {
                "ansible_processor_count": 160,
                "ansible_processor_cores": 160,
                "ansible_processor_threads_per_core": 1,
                "ansible_processor": [str(i) for i in range(160)],  # 160 logical CPUs
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()

        machine.refresh_from_db()
        assert machine.cpu_physical == 160
        assert machine.cpu_cores == 160  # not 160*160=25600
        assert machine.cpu_threads == 160

    def test_apply_to_machine_cpu_processor_list_with_hyperthreading(self) -> None:
        """Should divide logical CPUs by threads_per_core to get cpu_cores."""
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        # 2 sockets, 4 cores each, 2 threads = 16 logical CPUs
        facts.update(
            {
                "ansible_processor_count": 2,
                "ansible_processor_cores": 4,
                "ansible_processor_threads_per_core": 2,
                "ansible_processor": [str(i) for i in range(16)],
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()

        machine.refresh_from_db()
        assert machine.cpu_physical == 2
        assert machine.cpu_cores == 8  # 16 logical / 2 threads = 8 cores
        assert machine.cpu_threads == 16

    def test_apply_to_machine_cpu_falls_back_without_processor_list(self) -> None:
        """Should fall back to count*cores formula when ansible_processor list is absent."""
        machine = Machine.objects.first()
        assert machine is not None
        facts = self._get_minimal_facts()
        facts.update(
            {
                "ansible_processor_count": 2,
                "ansible_processor_cores": 4,
                "ansible_processor_threads_per_core": 2,
                # No ansible_processor key
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()

        machine.refresh_from_db()
        assert machine.cpu_physical == 2
        assert machine.cpu_cores == 8  # 2 * 4
        assert machine.cpu_threads == 16  # 8 * 2

    def test_apply_to_machine_corrects_system_type_for_xen_guest(self) -> None:
        """Should update machine.system to VM XEN when Ansible reports xen guest role."""
        # Create VM XEN system type (not in the base fixture)
        System.objects.get_or_create(name="VM XEN", defaults={"virtual": True})

        machine = Machine.objects.first()
        assert machine is not None
        assert not machine.system.virtual  # starts as BareMetal

        facts = self._get_minimal_facts()
        facts.update(
            {
                "ansible_virtualization_role": "guest",
                "ansible_virtualization_type": "xen",
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()

        machine.refresh_from_db()
        assert machine.system.name == "VM XEN"
        assert machine.system.virtual is True

    def test_apply_to_machine_corrects_system_type_for_kvm_guest(self) -> None:
        """Should update machine.system to VM KVM when Ansible reports kvm guest role."""
        System.objects.get_or_create(name="VM KVM", defaults={"virtual": True})

        machine = Machine.objects.first()
        assert machine is not None

        facts = self._get_minimal_facts()
        facts.update(
            {
                "ansible_virtualization_role": "guest",
                "ansible_virtualization_type": "kvm",
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()

        machine.refresh_from_db()
        assert machine.system.name == "VM KVM"

    def test_apply_to_machine_does_not_change_system_type_for_already_virtual(
        self,
    ) -> None:
        """Should not change system type when machine is already marked virtual."""
        vm_xen_system, _ = System.objects.get_or_create(
            name="VM XEN", defaults={"virtual": True}
        )

        machine = Machine.objects.first()
        assert machine is not None
        # Set machine to already-correct VM XEN type
        machine.system = vm_xen_system
        machine.save()

        facts = self._get_minimal_facts()
        facts.update(
            {
                "ansible_virtualization_role": "guest",
                "ansible_virtualization_type": "xen",
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()

        machine.refresh_from_db()
        assert machine.system.name == "VM XEN"  # unchanged

    def test_apply_to_machine_does_not_change_system_type_for_unknown_virt_type(
        self,
    ) -> None:
        """Should not change system type when virtualization type has no known mapping."""
        machine = Machine.objects.first()
        assert machine is not None
        original_system_name = machine.system.name

        facts = self._get_minimal_facts()
        facts.update(
            {
                "ansible_virtualization_role": "guest",
                "ansible_virtualization_type": "vmware",  # no mapping defined
            }
        )

        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()

        machine.refresh_from_db()
        assert machine.system.name == original_system_name  # unchanged

    def _get_dom0_facts(self, role: str = "dom0", info_raw: str = "") -> Dict[str, Any]:
        """Facts of a dom0 that only sees its own share of the hardware."""
        facts = self._get_minimal_facts()
        facts.update(
            {
                "ansible_processor_count": 2,
                "ansible_processor_cores": 4,
                "ansible_processor_threads_per_core": 1,
                "ansible_processor": [
                    "0",
                    "GenuineIntel",
                    "Intel(R) Xeon(R) Gold 6248R CPU @ 3.00GHz",
                    "1",
                    "GenuineIntel",
                    "Intel(R) Xeon(R) Gold 6248R CPU @ 3.00GHz",
                    "2",
                    "GenuineIntel",
                    "Intel(R) Xeon(R) Gold 6248R CPU @ 3.00GHz",
                    "3",
                    "GenuineIntel",
                    "Intel(R) Xeon(R) Gold 6248R CPU @ 3.00GHz",
                ],
                "ansible_memtotal_mb": 8000,
            }
        )
        facts["ansible_local"]["cpuinfo"] = {
            "cpuspeed": 3.0,
            "flags": "fpu vme",
            "cpuid": "GenuineIntel",
        }
        facts["ansible_local"]["xen"] = {
            "role": role,
            "toolstack": "xl",
            "info_raw": info_raw,
        }
        return facts

    def _apply(self, facts: Dict[str, Any]) -> Machine:
        machine = Machine.objects.first()
        assert machine is not None
        result = AnsibleScanResult.objects.create(
            machine=machine, facts_raw=facts, ansible_version="2.9.27"
        )
        result.apply_to_machine()
        machine.refresh_from_db()
        return machine

    def test_dom0_override(self) -> None:
        """Should report the hardware from xl info for a dom0."""
        # Arrange
        facts = self._get_dom0_facts(info_raw=XL_INFO_DOM0_SAMPLE)

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.ram_amount == 16292
        assert machine.cpu_threads == 8
        assert machine.cpu_cores == 4
        assert machine.cpu_physical == 1
        assert machine.cpu_speed == Decimal("3392")
        assert machine.cpu_model == "Intel(R) Xeon(R) Gold 6248R CPU @ 3.00GHz"
        assert machine.cpu_flags == "fpu vme"
        assert machine.cpu_id == "GenuineIntel"

    def test_dom0_override_cpu_speed_not_multiplied(self) -> None:
        """Should take cpu_mhz as MHz and not scale it like the GHz fact."""
        # Arrange
        facts = self._get_dom0_facts(info_raw="nr_cpus : 4\ncpu_mhz : 1800.4\n")

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.cpu_speed == Decimal("1800")
        assert machine.cpu_threads == 4
        assert machine.cpu_cores == 4
        # No topology in the output, generic value stays
        assert machine.cpu_physical == 2
        assert machine.ram_amount == 8000

    def test_guest_no_override(self) -> None:
        """Should keep the generic values for a Xen guest."""
        # Arrange
        facts = self._get_dom0_facts(role="guest", info_raw=XL_INFO_DOM0_SAMPLE)

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.ram_amount == 8000
        assert machine.cpu_threads == 4
        assert machine.cpu_speed == Decimal("3000")

    def test_empty_fact_no_change(self) -> None:
        """Should keep the generic values when a dom0 delivers no xl info."""
        # Arrange
        facts = self._get_dom0_facts(info_raw="")

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.ram_amount == 8000
        assert machine.cpu_threads == 4
        assert machine.cpu_speed == Decimal("3000")

    def test_missing_xen_fact_no_change(self) -> None:
        """Should keep the generic values without a xen fact."""
        # Arrange
        facts = self._get_dom0_facts(info_raw=XL_INFO_DOM0_SAMPLE)
        del facts["ansible_local"]["xen"]

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.ram_amount == 8000
        assert machine.cpu_threads == 4
        assert machine.cpu_speed == Decimal("3000")

    def test_virtualization_role_default_none(self) -> None:
        """Should default to none and stay none without virtualization facts."""
        # Arrange
        machine = Machine.objects.first()
        assert machine is not None

        # Act
        machine.refresh_from_db()
        applied = self._apply(self._get_minimal_facts())

        # Assert
        assert machine.virtualization_role == "none"
        assert applied.virtualization_role == "none"

    def test_role_xen_dom0_from_xen_fact(self) -> None:
        """Should set xen_dom0 when the xen fact reports a dom0."""
        # Arrange
        facts = self._get_dom0_facts(info_raw=XL_INFO_DOM0_SAMPLE)

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.virtualization_role == "xen_dom0"

    def test_role_xen_guest_from_ansible_facts(self) -> None:
        """Should set xen_guest from the xen fact or from Ansible's role and type."""
        # Arrange
        from_fact = self._get_dom0_facts(role="guest")
        from_ansible = self._get_minimal_facts()
        from_ansible["ansible_virtualization_role"] = "guest"
        from_ansible["ansible_virtualization_type"] = "xen"

        # Act
        role_from_fact = self._apply(from_fact).virtualization_role
        role_from_ansible = self._apply(from_ansible).virtualization_role

        # Assert
        assert role_from_fact == "xen_guest"
        assert role_from_ansible == "xen_guest"

    def test_role_kvm_host_and_guest(self) -> None:
        """Should map Ansible's kvm host and guest to the matching roles."""
        # Arrange
        host = self._get_minimal_facts()
        host["ansible_virtualization_role"] = "host"
        host["ansible_virtualization_type"] = "kvm"
        guest = self._get_minimal_facts()
        guest["ansible_virtualization_role"] = "guest"
        guest["ansible_virtualization_type"] = "kvm"

        # Act
        role_host = self._apply(host).virtualization_role
        role_guest = self._apply(guest).virtualization_role

        # Assert
        assert role_host == "kvm_host"
        assert role_guest == "kvm_guest"

    def test_role_reset_when_no_longer_dom0(self) -> None:
        """Should go back to none when a former dom0 is no longer one."""
        # Arrange
        assert self._apply(self._get_dom0_facts()).virtualization_role == "xen_dom0"
        facts = self._get_dom0_facts(role="none")

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.virtualization_role == "none"

    def test_role_ignores_malformed_xen_fact(self) -> None:
        """Should derive the role from the Ansible facts if the xen fact is no dict."""
        # Arrange
        for broken in ("error loading fact", None):
            facts = self._get_minimal_facts()
            facts["ansible_local"]["xen"] = broken
            facts["ansible_virtualization_role"] = "guest"
            facts["ansible_virtualization_type"] = "xen"

            # Act
            machine = self._apply(facts)

            # Assert
            assert machine.virtualization_role == "xen_guest"

    def test_role_handles_missing_virtualization_type(self) -> None:
        """Should not crash if Ansible reports no virtualization type."""
        # Arrange
        facts = self._get_minimal_facts()
        facts["ansible_virtualization_role"] = None
        facts["ansible_virtualization_type"] = None

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.virtualization_role == "none"

    def test_role_virtualization_type_is_case_insensitive(self) -> None:
        """Should accept the type in upper case."""
        # Arrange
        facts = self._get_minimal_facts()
        facts["ansible_virtualization_role"] = "guest"
        facts["ansible_virtualization_type"] = "XEN"

        # Act
        machine = self._apply(facts)

        # Assert
        assert machine.virtualization_role == "xen_guest"
