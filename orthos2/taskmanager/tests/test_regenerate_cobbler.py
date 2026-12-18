from unittest import mock

from django.test import TestCase, override_settings

from orthos2.data.models import Domain, Machine, ServerConfig
from orthos2.taskmanager.tasks.cobbler import RegenerateCobbler
from orthos2.utils.cobbler import CobblerServer


@override_settings(DEBUG=False)
class RegenerateCobblerTests(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "orthos2.test"}
        )
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        domain.save(update_fields=["cobbler_server"])

    def test_prune_disabled(self) -> None:
        ServerConfig.objects.update_or_create(
            key="cobbler.prune.enabled", defaults={"value": "bool:false"}
        )

        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            server_obj = mocked_cobbler_server.return_value

            RegenerateCobbler().execute()

            server_obj.reconcile_shared_bmcs.assert_called_once()
            server_obj.deploy_machines.assert_not_called()
            server_obj.prune_stale.assert_not_called()

    def test_prune_enabled_dry_run(self) -> None:
        ServerConfig.objects.update_or_create(
            key="cobbler.prune.enabled", defaults={"value": "bool:true"}
        )
        ServerConfig.objects.update_or_create(
            key="cobbler.prune.dryrun", defaults={"value": "bool:true"}
        )

        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            server_obj = mocked_cobbler_server.return_value

            RegenerateCobbler().execute()

            server_obj.reconcile_shared_bmcs.assert_called_once()
            server_obj.deploy_machines.assert_not_called()
            server_obj.prune_stale.assert_called_once_with(
                {"cobbler.orthos2.test", "testsys.orthos2.test", "bmc.orthos2.test"},
                dry_run=True,
            )

    def test_prune_enabled_live(self) -> None:
        ServerConfig.objects.update_or_create(
            key="cobbler.prune.enabled", defaults={"value": "bool:true"}
        )
        ServerConfig.objects.update_or_create(
            key="cobbler.prune.dryrun", defaults={"value": "bool:false"}
        )

        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            server_obj = mocked_cobbler_server.return_value

            RegenerateCobbler().execute()

            server_obj.reconcile_shared_bmcs.assert_called_once()
            server_obj.deploy_machines.assert_not_called()
            server_obj.prune_stale.assert_called_once_with(
                {"cobbler.orthos2.test", "testsys.orthos2.test", "bmc.orthos2.test"},
                dry_run=False,
            )

    def test_prune_keeps_shared_bmc_systems(self) -> None:
        """
        Dedicated systems of shared BMCs and remote power devices of the domain are not stale.
        """
        ServerConfig.objects.update_or_create(
            key="cobbler.prune.enabled", defaults={"value": "bool:true"}
        )
        ServerConfig.objects.update_or_create(
            key="cobbler.prune.dryrun", defaults={"value": "bool:false"}
        )

        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            server_obj = mocked_cobbler_server.return_value
            server_obj.reconcile_shared_bmcs.return_value = ["fsp.orthos2.test"]

            RegenerateCobbler().execute()

            server_obj.prune_stale.assert_called_once_with(
                {
                    "cobbler.orthos2.test",
                    "testsys.orthos2.test",
                    "fsp.orthos2.test",
                    "bmc.orthos2.test",
                },
                dry_run=False,
            )

    def test_unwanted_dedicated_system_removed_before_machines_are_written(
        self,
    ) -> None:
        """
        A BMC that is not shared anymore becomes an interface of its machine again.

        Cobbler rejects that interface as long as the dedicated system with the same MAC address exists.
        """
        proxy = mock.MagicMock()
        proxy.find_system.return_value = [
            {
                "name": "fsp.orthos2.test",
                "uid": "uid-fsp",
                "comment": "Shared BMC managed by Orthos 2",
            }
        ]
        proxy.get_system_handle.side_effect = lambda name: f"uid-{name}"
        order = mock.MagicMock()
        order.attach_mock(proxy, "xmlrpc")

        with (
            mock.patch(
                "orthos2.utils.cobbler.xmlrpc.client.Server", return_value=proxy
            ),
            mock.patch.object(CobblerServer, "update_or_add") as mock_update_or_add,
        ):
            order.attach_mock(mock_update_or_add, "update_or_add")

            RegenerateCobbler().execute()

        calls = [call[0] for call in order.mock_calls]
        proxy.remove_system.assert_called_once_with(
            "uid-fsp.orthos2.test", mock.ANY, True
        )
        self.assertEqual(mock_update_or_add.call_count, 2)
        self.assertLess(
            calls.index("xmlrpc.remove_system"), calls.index("update_or_add")
        )

    def test_regenerate_deploys_remote_power_devices_of_domain(self) -> None:
        with mock.patch(
            "orthos2.taskmanager.tasks.cobbler.CobblerServer"
        ) as mocked_cobbler_server:
            server_obj = mocked_cobbler_server.return_value

            RegenerateCobbler().execute()

            server_obj.deploy_remotepowerdevices.assert_called_once()
            devices = server_obj.deploy_remotepowerdevices.call_args.args[0]
            self.assertEqual([device.fqdn for device in devices], ["bmc.orthos2.test"])
