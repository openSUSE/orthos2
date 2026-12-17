"""
Tests for the NetBox import and comparison of enclosure BMCs.
"""

from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

from django.test import TestCase

from orthos2.data.models import BMC, Enclosure, ServerConfig
from orthos2.data.models.machine import Machine
from orthos2.data.models.netboxorthoscomparision import NetboxOrthosComparisionRun

GET_INSTANCE = "orthos2.utils.netbox.Netbox.get_instance"
NETBOX_DEVICE_ID = 77
NETBOX_ENCLOSURE_RECORD: Dict[str, Any] = {
    "description": "frame",
    "site": {"display": "site"},
}


def _mgmt_interface(interface_id: int, mac: str) -> Dict[str, Any]:
    return {
        "id": interface_id,
        "primary_mac_address": {"mac_address": mac, "display": mac},
        "custom_fields": {"fence_agent": "ipmilanplus"},
    }


def _api_mock(mgmt_interfaces: List[Dict[str, Any]]) -> MagicMock:
    api = MagicMock()
    api.fetch_device.return_value = NETBOX_ENCLOSURE_RECORD
    api.check_interface_mgmt_by_id.return_value = mgmt_interfaces

    def _ips(interface_id: int, family: int) -> List[Dict[str, Any]]:
        if family == 6:
            return []
        return [
            {
                "address": f"192.0.2.{interface_id}/24",
                "display": f"192.0.2.{interface_id}/32",
                "dns_name": f"fsp{interface_id}.orthos2.test",
            }
        ]

    api.check_ip_by_interface_family.side_effect = _ips
    api.check_ip_by_interface.side_effect = lambda interface_id: _ips(interface_id, 4)
    return api


class EnclosureBmcNetboxTestBase(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        self.enclosure = Enclosure.objects.get(pk=1)
        self.enclosure.netbox_id = NETBOX_DEVICE_ID
        self.enclosure.save()

    def _fetch(self, mgmt_interfaces: List[Dict[str, Any]]) -> MagicMock:
        api = _api_mock(mgmt_interfaces)
        with patch(GET_INSTANCE, return_value=api):
            self.enclosure.fetch_netbox()
        return api


class EnclosureImportTest(EnclosureBmcNetboxTestBase):
    def test_enclosure_import_creates_enclosure_bmcs(self) -> None:
        self._fetch(
            [
                _mgmt_interface(11, "AA:BB:CC:DD:EE:11"),
                _mgmt_interface(12, "AA:BB:CC:DD:EE:12"),
            ]
        )

        bmcs = list(self.enclosure.bmcs.order_by("pk"))
        assert [b.mac for b in bmcs] == ["AA:BB:CC:DD:EE:11", "AA:BB:CC:DD:EE:12"]
        assert [b.primary for b in bmcs] == [True, False]
        assert bmcs[0].fqdn == "fsp11.orthos2.test"
        assert bmcs[0].ip_address_v4 == "192.0.2.11"

    def test_enclosure_import_skips_machine_bmc_with_same_mac(self) -> None:
        machine_bmc = BMC.objects.get(mac="AA:BB:CC:DD:EE:FF")

        with patch("orthos2.utils.netbox_bmc.logger") as mock_logger:
            self._fetch([_mgmt_interface(13, "AA:BB:CC:DD:EE:FF")])

        machine_bmc.refresh_from_db()
        assert machine_bmc.machine_id == 2
        assert machine_bmc.enclosure_id is None
        assert machine_bmc.fqdn == "testsys-sp.orthos2.test"
        assert not self.enclosure.bmcs.exists()
        mock_logger.warning.assert_called_once()
        assert "is not imported for" in mock_logger.warning.call_args.args[0]

    def test_enclosure_import_skips_device_of_own_machine(self) -> None:
        Machine.objects.filter(pk=1).update(netbox_id=NETBOX_DEVICE_ID)

        api = self._fetch([_mgmt_interface(14, "AA:BB:CC:DD:EE:14")])

        assert not self.enclosure.bmcs.exists()
        api.check_interface_mgmt_by_id.assert_not_called()

    def test_enclosure_import_skips_virtual_enclosure(self) -> None:
        self.enclosure.is_virtual = True
        self.enclosure.save()

        with patch.object(
            Enclosure, "fetch_netbox_record", return_value=NETBOX_ENCLOSURE_RECORD
        ):
            api = self._fetch([_mgmt_interface(15, "AA:BB:CC:DD:EE:15")])

        assert not self.enclosure.bmcs.exists()
        api.check_interface_mgmt_by_id.assert_not_called()

    def test_enclosure_import_updates_own_bmc(self) -> None:
        bmc = BMC.objects.create(
            enclosure=self.enclosure,
            fqdn="old.orthos2.test",
            mac="AA:BB:CC:DD:EE:16",
            fence_agent_id=BMC.objects.get(mac="AA:BB:CC:DD:EE:FF").fence_agent_id,
        )

        self._fetch([_mgmt_interface(16, "aa:bb:cc:dd:ee:16")])

        bmc.refresh_from_db()
        assert bmc.fqdn == "fsp16.orthos2.test"
        assert self.enclosure.bmcs.count() == 1


class EnclosureBmcCompareTest(EnclosureBmcNetboxTestBase):
    def test_enclosure_bmc_compare_uses_enclosure_device(self) -> None:
        self._fetch([_mgmt_interface(17, "AA:BB:CC:DD:EE:17")])
        bmc = self.enclosure.bmcs.get()
        api = _api_mock([_mgmt_interface(17, "AA:BB:CC:DD:EE:17")])

        with patch(GET_INSTANCE, return_value=api):
            bmc.compare_netbox()

        api.fetch_device.assert_called_with(NETBOX_DEVICE_ID)
        api.check_interface_mgmt_by_id.assert_called_with(NETBOX_DEVICE_ID)
        run = NetboxOrthosComparisionRun.objects.get(object_bmc=bmc)
        properties = {r.property_name for r in run.results.all()}
        assert "mac_address" in properties
        assert "ip_address_v4" in properties

    def test_enclosure_bmc_compare_skips_without_netbox_id(self) -> None:
        self._fetch([_mgmt_interface(18, "AA:BB:CC:DD:EE:18")])
        bmc = self.enclosure.bmcs.get()
        Enclosure.objects.filter(pk=self.enclosure.pk).update(netbox_id=0)
        bmc.refresh_from_db()
        api = _api_mock([])

        with patch(GET_INSTANCE, return_value=api):
            bmc.compare_netbox()
            bmc.fetch_netbox()

        api.check_interface_mgmt_by_id.assert_not_called()
        assert not NetboxOrthosComparisionRun.objects.filter(object_bmc=bmc).exists()
