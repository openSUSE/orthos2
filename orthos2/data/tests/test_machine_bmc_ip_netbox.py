"""Tests for BMC IP address parsing in Machine.fetch_netbox()."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from orthos2.data.models import BMC, ServerConfig, System
from orthos2.data.models.machine import Machine

NETBOX_MACHINE_RECORD = {
    "description": "test machine",
    "serial": "SN-001",
    "custom_fields": {"product_code": "PC-001"},
}

MGMT_INTERFACE = {
    "id": 99,
    "primary_mac_address": {"mac_address": "AA:BB:CC:DD:EE:01"},
    "custom_fields": {"fence_agent": "ipmilanplus"},
}


def _make_netbox_api_mock(ipv4_addresses: list, ipv6_addresses: list) -> MagicMock:
    mock = MagicMock()
    mock.check_interface_no_mgmt_by_id.return_value = []
    mock.check_interface_mgmt_by_id.return_value = [MGMT_INTERFACE]

    def _check_ip_by_interface_family(interface_id: int, family: int) -> list:
        return ipv4_addresses if family == 4 else ipv6_addresses

    mock.check_ip_by_interface_family.side_effect = _check_ip_by_interface_family
    return mock


class FetchNetboxBmcIpTest(TestCase):
    """Machine.fetch_netbox() must not choke on non-network-aligned BMC IPs."""

    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        # fetch_netbox() only creates BMCs for systems that allow them.
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        Machine.objects.filter(pk=1).update(netbox_id=42)
        self.machine = Machine.objects.get(pk=1)
        if self.machine.has_bmc():
            self.machine.bmcs.all().delete()
            self.machine = Machine.objects.get(pk=1)

    def _run_fetch(self, ipv4_addresses: list, ipv6_addresses: list) -> None:
        mock_api = _make_netbox_api_mock(ipv4_addresses, ipv6_addresses)
        with (
            patch(
                "orthos2.data.models.machine.Netbox.get_instance",
                return_value=mock_api,
            ),
            patch.object(
                self.machine,
                "fetch_netbox_record",
                return_value=NETBOX_MACHINE_RECORD,
            ),
        ):
            self.machine.fetch_netbox()

    def test_non_network_aligned_ipv4_is_stripped_not_raised(self) -> None:
        """A host address like 10.124.137.67/22 must not raise ValueError."""
        self._run_fetch(
            ipv4_addresses=[
                {"address": "10.124.137.67/22", "dns_name": "bmc.orthos2.test"}
            ],
            ipv6_addresses=[],
        )

        bmc = BMC.objects.get(mac="AA:BB:CC:DD:EE:01")
        assert bmc.ip_address_v4 == "10.124.137.67"

    def test_non_network_aligned_ipv6_is_stripped_not_raised(self) -> None:
        self._run_fetch(
            ipv4_addresses=[],
            ipv6_addresses=[
                {"address": "2001:db8::67/22", "dns_name": "bmc.orthos2.test"}
            ],
        )

        bmc = BMC.objects.get(mac="AA:BB:CC:DD:EE:01")
        assert bmc.ip_address_v6 == "2001:db8::67"


class FetchNetboxMultipleBmcTest(TestCase):
    """
    Machine.fetch_netbox() must handle machines with several BMC (mgmt) interfaces.
    """

    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
    ]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        Machine.objects.filter(pk=1).update(netbox_id=42)
        self.machine = Machine.objects.get(pk=1)
        self.existing_bmc = BMC.objects.get(machine=self.machine)
        self.existing_bmc.mac = "AA:BB:CC:DD:EE:01"
        self.existing_bmc.save()

    def _run_fetch(self, mgmt_interfaces: list) -> None:
        mock_api = MagicMock()
        mock_api.check_interface_no_mgmt_by_id.return_value = []
        mock_api.check_interface_mgmt_by_id.return_value = mgmt_interfaces

        def _check_ip_by_interface_family(interface_id: int, family: int) -> list:
            if family == 6:
                return []
            return [
                {
                    "address": f"192.0.2.{interface_id}/24",
                    "dns_name": f"bmc{interface_id}.orthos2.test",
                }
            ]

        mock_api.check_ip_by_interface_family.side_effect = (
            _check_ip_by_interface_family
        )
        with (
            patch(
                "orthos2.data.models.machine.Netbox.get_instance",
                return_value=mock_api,
            ),
            patch.object(
                self.machine,
                "fetch_netbox_record",
                return_value=NETBOX_MACHINE_RECORD,
            ),
        ):
            self.machine.fetch_netbox()

    @staticmethod
    def _mgmt_interface(interface_id: int, mac: str) -> dict:
        return {
            "id": interface_id,
            "primary_mac_address": {"mac_address": mac},
            "custom_fields": {"fence_agent": "ipmilanplus"},
        }

    def test_updates_existing_and_adds_further_bmcs(self) -> None:
        self._run_fetch(
            [
                self._mgmt_interface(11, "AA:BB:CC:DD:EE:01"),
                self._mgmt_interface(12, "AA:BB:CC:DD:EE:02"),
            ]
        )

        self.existing_bmc.refresh_from_db()
        assert self.existing_bmc.fqdn == "bmc11.orthos2.test"
        assert self.existing_bmc.ip_address_v4 == "192.0.2.11"
        assert self.existing_bmc.primary
        new_bmc = BMC.objects.get(mac="AA:BB:CC:DD:EE:02")
        assert new_bmc.machine_id == self.machine.pk
        assert new_bmc.fqdn == "bmc12.orthos2.test"
        assert not new_bmc.primary
        assert self.machine.bmcs.count() == 2

    def test_skips_bmcs_if_system_disallows_them(self) -> None:
        self.machine.bmcs.all().delete()
        System.objects.filter(name="BareMetal").update(allowBMC=False)
        self.machine = Machine.objects.get(pk=1)

        self._run_fetch([self._mgmt_interface(14, "AA:BB:CC:DD:EE:04")])

        assert not self.machine.has_bmc()

    def test_skips_bmc_of_another_machine(self) -> None:
        other_bmc = BMC.objects.get(machine__fqdn="testsys.orthos2.test")

        self._run_fetch([self._mgmt_interface(13, other_bmc.mac)])

        other_bmc.refresh_from_db()
        assert other_bmc.machine is not None
        assert other_bmc.machine.fqdn == "testsys.orthos2.test"
        assert other_bmc.fqdn == "testsys-sp.orthos2.test"
        assert self.machine.bmcs.count() == 1

    def test_machine_import_creates_machine_bmc(self) -> None:
        self.machine.bmcs.all().delete()

        self._run_fetch([self._mgmt_interface(15, "AA:BB:CC:DD:EE:05")])

        bmc = BMC.objects.get(mac="AA:BB:CC:DD:EE:05")
        assert bmc.machine_id == self.machine.pk
        assert bmc.enclosure_id is None
        assert bmc.primary

    def test_machine_import_skips_enclosure_bmc_with_same_mac(self) -> None:
        enclosure_bmc = BMC.objects.create(
            enclosure=self.machine.enclosure,
            fqdn="fsp.orthos2.test",
            mac="AA:BB:CC:DD:EE:06",
            fence_agent=self.existing_bmc.fence_agent,
        )

        with patch("orthos2.utils.netbox_bmc.logger") as mock_logger:
            self._run_fetch([self._mgmt_interface(16, "AA:BB:CC:DD:EE:06")])

        enclosure_bmc.refresh_from_db()
        assert enclosure_bmc.machine_id is None
        assert enclosure_bmc.enclosure_id == self.machine.enclosure.pk
        assert enclosure_bmc.fqdn == "fsp.orthos2.test"
        mock_logger.warning.assert_called_once()
        assert "is not imported for" in mock_logger.warning.call_args.args[0]
