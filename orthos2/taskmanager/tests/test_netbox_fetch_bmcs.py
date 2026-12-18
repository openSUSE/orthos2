"""
Tests for the NetBox tasks that handle machine and enclosure BMCs.
"""

from unittest.mock import patch

from django.test import TestCase

from orthos2.data.models import BMC, Enclosure, Machine, ServerConfig
from orthos2.data.models.netboxorthoscomparision import NetboxOrthosComparisionRun
from orthos2.data.tests.test_enclosure_bmc_netbox import _api_mock, _mgmt_interface
from orthos2.taskmanager.tasks.netbox import (
    NetboxCompareEnclosure,
    NetboxFetchBMC,
    NetboxFetchFullEnclosure,
    NetboxFetchFullMachine,
)

GET_INSTANCE = "orthos2.utils.netbox.Netbox.get_instance"


class NetboxBmcTasksTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        self.enclosure = Enclosure.objects.get(pk=1)
        self.enclosure.netbox_id = 77
        self.enclosure.save()
        self.machine = Machine.objects.get(pk=2)
        self.machine_bmc = BMC.objects.get(machine=self.machine)
        self.enclosure_bmc = BMC.objects.create(
            enclosure=self.enclosure,
            fqdn="fsp.orthos2.test",
            mac="AA:BB:CC:DD:EE:21",
            fence_agent=self.machine_bmc.fence_agent,
        )

    def test_fetch_all_bmcs_handles_enclosure_bmcs(self) -> None:
        api = _api_mock([_mgmt_interface(21, "AA:BB:CC:DD:EE:21")])

        with patch(GET_INSTANCE, return_value=api):
            NetboxFetchBMC().execute()

        self.enclosure_bmc.refresh_from_db()
        assert self.enclosure_bmc.netbox_last_fetch_attempt is not None
        api.check_interface_mgmt_by_id.assert_any_call(77)

    def test_fetch_all_bmcs_continues_after_failure(self) -> None:
        calls = []

        def _fetch(bmc: BMC) -> None:
            calls.append(bmc.pk)
            raise RuntimeError("NetBox down")

        with patch.object(BMC, "fetch_netbox", autospec=True, side_effect=_fetch):
            NetboxFetchBMC().execute()

        assert sorted(calls) == sorted(BMC.objects.values_list("pk", flat=True))

    def test_fetch_full_machine_skips_enclosure_bmcs(self) -> None:
        with (
            patch.object(Enclosure, "fetch_netbox"),
            patch.object(Machine, "fetch_netbox"),
            patch.object(BMC, "fetch_netbox", autospec=True) as fetch_bmc,
        ):
            NetboxFetchFullMachine(self.machine.pk).execute()

        fetched = [call.args[0].pk for call in fetch_bmc.call_args_list]
        assert fetched == [self.machine_bmc.pk]

    def test_fetch_full_enclosure_fetches_its_bmcs(self) -> None:
        with (
            patch.object(Enclosure, "fetch_netbox") as fetch_enclosure,
            patch.object(BMC, "fetch_netbox", autospec=True) as fetch_bmc,
        ):
            NetboxFetchFullEnclosure(self.enclosure.pk).execute()

        fetch_enclosure.assert_called_once()
        fetched = [call.args[0].pk for call in fetch_bmc.call_args_list]
        assert fetched == [self.enclosure_bmc.pk]

    def test_compare_enclosure_compares_its_bmcs(self) -> None:
        api = _api_mock([_mgmt_interface(21, "AA:BB:CC:DD:EE:21")])

        with patch(GET_INSTANCE, return_value=api):
            NetboxCompareEnclosure(self.enclosure.pk).execute()

        assert NetboxOrthosComparisionRun.objects.filter(
            object_bmc=self.enclosure_bmc
        ).exists()
        assert not NetboxOrthosComparisionRun.objects.filter(
            object_bmc=self.machine_bmc
        ).exists()
        assert NetboxOrthosComparisionRun.objects.filter(
            object_enclosure=self.enclosure
        ).exists()

    def test_compare_enclosure_continues_after_bmc_failure(self) -> None:
        with (
            patch.object(Enclosure, "compare_netbox"),
            patch.object(BMC, "compare_netbox", side_effect=RuntimeError("boom")),
        ):
            NetboxCompareEnclosure(self.enclosure.pk).execute()

    def test_fetch_full_enclosure_continues_after_bmc_failure(self) -> None:
        second_bmc = BMC.objects.create(
            enclosure=self.enclosure,
            fqdn="fsp2.orthos2.test",
            mac="AA:BB:CC:DD:EE:22",
            fence_agent=self.machine_bmc.fence_agent,
        )
        calls = []

        def _fetch(bmc: BMC) -> None:
            calls.append(bmc.pk)
            raise RuntimeError("NetBox down")

        with (
            patch.object(Enclosure, "fetch_netbox"),
            patch.object(BMC, "fetch_netbox", autospec=True, side_effect=_fetch),
        ):
            NetboxFetchFullEnclosure(self.enclosure.pk).execute()

        assert sorted(calls) == sorted([self.enclosure_bmc.pk, second_bmc.pk])
