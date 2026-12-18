from unittest import mock

from django.test import TestCase

from orthos2.data.models import (
    BMC,
    Architecture,
    Domain,
    Enclosure,
    Machine,
    RemotePowerType,
    System,
)
from orthos2.taskmanager.models import SingleTask
from orthos2.taskmanager.tasks.cobbler import SyncEnclosureBMCs


class SyncEnclosureBMCsTests(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def setUp(self) -> None:
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        self.enclosure = Enclosure.objects.get(name="test")
        self.machine_a = Machine.objects.get(fqdn="cobbler.orthos2.test")
        self.machine_b = Machine.objects.get(fqdn="testsys.orthos2.test")
        self.machine_a.bmcs.all().delete()
        self.machine_b.bmcs.all().delete()
        self.domain = Domain.objects.get(name="orthos2.test")
        self.domain.cobbler_server = self.machine_a
        self.domain.save()
        BMC.objects.create(
            enclosure=self.enclosure,
            fqdn="fsp.orthos2.test",
            mac="AA:BB:CC:EE:00:01",
            fence_agent=RemotePowerType.objects.get(name="ipmilanplus"),
        )

    def _other_domain(self, cobbler_server: Machine) -> Domain:
        return Domain.objects.create(
            name="sub.orthos2.test",
            ip_v4="192.168.7.0",
            ip_v6="2001:db8:7::",
            dynamic_range_v4_start="192.168.7.200",
            dynamic_range_v4_end="192.168.7.250",
            dynamic_range_v6_start="2001:db8:7::200",
            dynamic_range_v6_end="2001:db8:7::250",
            cobbler_server=cobbler_server,
        )

    def test_sync_runs_reconcile_per_cobbler_server(self) -> None:
        # Arrange
        other_domain = self._other_domain(self.machine_b)
        Machine.objects.filter(pk=self.machine_b.pk).update(fqdn_domain=other_domain)

        # Act
        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            SyncEnclosureBMCs(self.enclosure.pk).execute()

        # Assert
        self.assertEqual(
            [call.args[0] for call in mocked_cobbler_server.call_args_list],
            [self.domain, other_domain],
        )
        reconcile = mocked_cobbler_server.return_value.reconcile_shared_bmcs
        self.assertEqual(
            [list(call.args[0]) for call in reconcile.call_args_list],
            [[self.machine_a], [self.machine_b]],
        )

    def test_sync_passes_all_domains_of_one_server_together(self) -> None:
        # Arrange
        other_domain = self._other_domain(self.machine_a)
        Machine.objects.filter(pk=self.machine_b.pk).update(fqdn_domain=other_domain)

        # Act
        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            SyncEnclosureBMCs(self.enclosure.pk).execute()

        # Assert
        mocked_cobbler_server.assert_called_once()
        reconcile = mocked_cobbler_server.return_value.reconcile_shared_bmcs
        reconcile.assert_called_once_with([self.machine_a, self.machine_b])

    def test_sync_skips_inactive_machines_and_domains_without_cobbler(self) -> None:
        # Arrange
        Machine.objects.filter(pk=self.machine_a.pk).update(active=False)
        other_domain = self._other_domain(self.machine_a)
        Domain.objects.filter(pk=other_domain.pk).update(cobbler_server=None)
        Machine.objects.filter(pk=self.machine_b.pk).update(fqdn_domain=other_domain)

        # Act
        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            SyncEnclosureBMCs(self.enclosure.pk).execute()

        # Assert
        reconcile = mocked_cobbler_server.return_value.reconcile_shared_bmcs
        reconcile.assert_not_called()
        mocked_cobbler_server.assert_called_once_with(self.domain)
        cleanup = mocked_cobbler_server.return_value.remove_unwanted_shared_bmc_systems
        cleanup.assert_called_once_with()

    def test_sync_continues_after_failing_server(self) -> None:
        # Arrange
        other_domain = self._other_domain(self.machine_b)
        Machine.objects.filter(pk=self.machine_b.pk).update(fqdn_domain=other_domain)

        # Act
        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            reconcile = mocked_cobbler_server.return_value.reconcile_shared_bmcs
            reconcile.side_effect = [OSError("unreachable"), []]
            SyncEnclosureBMCs(self.enclosure.pk).execute()

        # Assert
        self.assertEqual(reconcile.call_count, 2)

    def _frame_with_shared_bmc(self) -> Enclosure:
        """
        Create an enclosure whose BMC is shared by two machines of the Cobbler server of the domain.
        """
        frame = Enclosure.objects.create(name="frame")
        for name in ("lpar1", "lpar2"):
            Machine.objects.create(
                fqdn=f"{name}.orthos2.test",
                system=System.objects.get(name="BareMetal"),
                architecture=Architecture.objects.get(name="x86_64"),
                enclosure=frame,
            )
        BMC.objects.create(
            enclosure=frame,
            fqdn="frame-fsp.orthos2.test",
            mac="AA:BB:CC:EE:00:09",
            fence_agent=RemotePowerType.objects.get(name="ipmilanplus"),
        )
        return frame

    def _run_sync_against_cobbler(self, enclosure_id: int) -> mock.MagicMock:
        """
        Run the task against a fake Cobbler server that still has the dedicated system of the frame BMC.
        """
        proxy = mock.MagicMock()
        proxy.find_system.return_value = [
            {
                "name": "frame-fsp.orthos2.test",
                "uid": "uid-frame-fsp.orthos2.test",
                "comment": "Shared BMC managed by Orthos 2",
            }
        ]
        proxy.get_system_handle.side_effect = lambda name: f"uid-{name}"
        with mock.patch(
            "orthos2.utils.cobbler.xmlrpc.client.Server", return_value=proxy
        ):
            SyncEnclosureBMCs(enclosure_id).execute()
        return proxy

    def _sync_enqueued(self, enclosure_id: int) -> bool:
        return SingleTask.objects.filter(
            name="SyncEnclosureBMCs", arguments=f"[[{enclosure_id}], {{}}]"
        ).exists()

    def test_sync_after_enclosure_delete_removes_dedicated_system(self) -> None:
        # Arrange
        frame = self._frame_with_shared_bmc()
        frame_pk = frame.pk
        SingleTask.objects.all().delete()
        with mock.patch("orthos2.data.signals.CobblerServer"):
            frame.delete()
        self.assertTrue(self._sync_enqueued(frame_pk))

        # Act
        proxy = self._run_sync_against_cobbler(frame_pk)

        # Assert
        proxy.remove_system.assert_called_once_with(
            "uid-frame-fsp.orthos2.test", mock.ANY, True
        )

    def test_sync_cleans_server_without_remaining_users(self) -> None:
        # Arrange
        frame = self._frame_with_shared_bmc()
        SingleTask.objects.all().delete()
        with mock.patch("orthos2.data.signals.CobblerServer"):
            Machine.objects.filter(enclosure=frame).delete()
        self.assertTrue(self._sync_enqueued(frame.pk))

        # Act
        proxy = self._run_sync_against_cobbler(frame.pk)

        # Assert
        proxy.remove_system.assert_called_once_with(
            "uid-frame-fsp.orthos2.test", mock.ANY, True
        )
