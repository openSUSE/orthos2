import logging
import xmlrpc.client
from typing import Any, Dict, List
from unittest import mock

from django.test import TestCase

import orthos2.utils.cobbler as cobbler
from orthos2.data.models import (
    BMC,
    Architecture,
    Domain,
    Enclosure,
    Machine,
    RemotePowerDevice,
    RemotePowerType,
    ServerConfig,
    System,
)

logging.disable(logging.CRITICAL)


class CobblerMethodTests(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def test_get_default_profile(self) -> None:
        """
        get_default_profile should return a default profile attached to an architecture, or raise
        value error if there is none.
        """
        machine = mock.NonCallableMagicMock(spec_set=Machine)
        architecture = mock.NonCallableMagicMock(spec_set=Architecture)
        architecture.default_profile = "test_profile"
        machine.architecture = architecture
        self.assertEqual(cobbler.get_default_profile(machine), "test_profile")
        architecture.default_profile = None
        self.assertRaises(ValueError, cobbler.get_default_profile, machine)

    def test_get_filename(self) -> None:
        """
        get_filename should return the right filename attribute.

        Machine > Architecture > None
        """
        machine = mock.NonCallableMagicMock(spec_set=Machine)
        machine.dhcp_filename = "machine"
        architecture = mock.NonCallableMagicMock(spec_set=Architecture)
        architecture.dhcp_filename = "architecture"
        machine.architecture = architecture
        self.assertEqual(cobbler.get_filename(machine), "machine")
        machine.dhcp_filename = None
        self.assertEqual(cobbler.get_filename(machine), "architecture")
        architecture.dhcp_filename = None
        self.assertIsNone(cobbler.get_filename(machine))

    def test_get_tftp_server(self) -> None:
        # Arrange
        test_machine = Machine.objects.get(pk=1)

        # Act
        result = cobbler.get_tftp_server(test_machine)

        # Assert
        self.longMessage = True
        self.assertIsNotNone(result)
        self.assertEqual(result.fqdn, test_machine.fqdn)  # type: ignore[union-attr]

    def test_get_next_server_addresses_precedence(self) -> None:
        """Reservation override > machine/domain TFTP server, resolved per address family."""
        machine = mock.NonCallableMagicMock(spec_set=Machine)
        tftp = mock.NonCallableMagicMock(spec_set=Machine)
        tftp.ip_address_v4 = "192.0.2.1"
        tftp.ip_address_v6 = "2001:db8::1"
        machine.tftp_server = tftp
        machine.reserved_next_server_v4 = None
        machine.reserved_next_server_v6 = None
        self.assertEqual(
            cobbler.get_next_server_addresses(machine), ("192.0.2.1", "2001:db8::1")
        )

        machine.reserved_next_server_v4 = "192.0.2.99"
        self.assertEqual(
            cobbler.get_next_server_addresses(machine), ("192.0.2.99", "2001:db8::1")
        )

        machine.reserved_next_server_v6 = "2001:db8::99"
        self.assertEqual(
            cobbler.get_next_server_addresses(machine),
            ("192.0.2.99", "2001:db8::99"),
        )

    def test_get_next_server_addresses_unset(self) -> None:
        """Without any server the addresses are empty strings (reset in Cobbler)."""
        machine = mock.NonCallableMagicMock(spec_set=Machine)
        machine.tftp_server = None
        machine.fqdn_domain.tftp_server = None
        machine.reserved_next_server_v4 = None
        machine.reserved_next_server_v6 = None
        self.assertEqual(cobbler.get_next_server_addresses(machine), ("", ""))

    def test_cobbler_deploy(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        machines = Machine.objects.all()
        with mock.patch.object(
            cobbler.CobblerServer, "update_or_add", return_value=None
        ) as mocked_update_or_add:
            server = cobbler.CobblerServer(domain)

            # Act
            server.deploy_machines(machines)

            # Assert
            expected: List[Any] = []
            for exp in expected:
                self.assertIn(exp, mocked_update_or_add.mock_calls)

    def test_cobbler_deploy_remotepowerdevices(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        devices = RemotePowerDevice.objects.all()
        with (
            mock.patch.object(
                cobbler.CobblerServer, "add_remote_power_device", return_value=None
            ) as mocked_add_remote_power_device,
            mock.patch.object(
                cobbler.CobblerServer, "remotepowerdevice_deployed", return_value=False
            ),
        ):
            server = cobbler.CobblerServer(domain)

            # Act
            server.deploy_remotepowerdevices(devices)

            # Assert
            for device in devices:
                mocked_add_remote_power_device.assert_any_call(
                    device, cobbler.CobblerSaveModes.NEW
                )

    def test_cobbler_deploy_skips_machines_of_other_cobbler_servers(self) -> None:
        # Arrange
        Domain.objects.filter(name="orthos2.test").update(
            cobbler_server=Machine.objects.get(fqdn="cobbler.orthos2.test")
        )
        domain = Domain.objects.get(name="orthos2.test")
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        foreign = mock.NonCallableMagicMock(spec_set=Machine)
        foreign.fqdn = "foreign.example.org"
        foreign.fqdn_domain.cobbler_server_id = 9999
        server = cobbler.CobblerServer(domain)

        # Act
        with mock.patch.object(server, "update_or_add") as mocked_update_or_add:
            server.deploy_machines([foreign, testsys])

        # Assert
        mocked_update_or_add.assert_called_once_with(testsys)

    def test_cobbler_deploy_remotepowerdevices_continues_after_errors(self) -> None:
        """
        A failing remote power device is logged and doesn't abort the deployment of the others.
        """
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        device = RemotePowerDevice.objects.get(fqdn="bmc.orthos2.test")

        # Act
        with (
            mock.patch.object(server, "remotepowerdevice_deployed", return_value=False),
            mock.patch.object(
                server,
                "add_remote_power_device",
                side_effect=[
                    cobbler.CobblerException("profile missing"),
                    xmlrpc.client.Fault(1, "duplicate MAC"),
                    None,
                ],
            ) as mocked_add,
            mock.patch("orthos2.utils.cobbler.logger") as mock_logger,
        ):
            server.deploy_remotepowerdevices([device, device, device])

        # Assert
        self.assertEqual(mocked_add.call_count, 3)
        self.assertEqual(mock_logger.error.call_count, 2)

    def test_cobbler_add_remote_power_device(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = RemotePowerDevice.objects.get(fqdn="bmc.orthos2.test")
        # Fixture's Architecture has no default_profile set; the method requires a truthy one.
        testsys.architecture.default_profile = "default_profile"

        with (
            mock.patch.object(
                server._xmlrpc_server, "has_item", return_value=True  # type: ignore
            ) as mock_has_item,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "find_network_interface",
                return_value=[],
            ) as mock_intf_find,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_profile_handle",
                return_value="profile-uid",
            ) as mock_get_profile_handle,
            mock.patch.object(
                server._xmlrpc_server, "modify_system"  # type: ignore
            ) as mock_system_modify,
            mock.patch.object(
                server._xmlrpc_server, "save_system"  # type: ignore
            ) as mock_system_save,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "new_system",
                return_value="system::bmc.orthos2.test",
            ) as mock_system_new,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "new_network_interface",
                return_value="intf::bmc.orthos2.test:default",
            ) as mock_intf_new,
            mock.patch.object(
                server._xmlrpc_server, "modify_network_interface"  # type: ignore
            ) as mock_intf_modify,
            mock.patch.object(
                server._xmlrpc_server, "save_network_interface"  # type: ignore
            ) as mock_intf_save,
        ):
            server.add_remote_power_device(testsys, save=cobbler.CobblerSaveModes.NEW)

            # Only the profile check, interfaces are looked up through the system
            self.assertEqual(mock_has_item.call_count, 1)
            self.assertEqual(mock_intf_find.call_count, 1)
            self.assertEqual(mock_get_profile_handle.call_count, 1)
            mock_get_profile_handle.assert_any_call("default_profile")
            self.assertEqual(mock_system_new.call_count, 1)
            # name, profile, filename
            self.assertEqual(mock_system_modify.call_count, 3)
            # System.profile is set by uid, not by name
            mock_system_modify.assert_any_call(
                mock.ANY, ["profile"], "profile-uid", server._token
            )
            self.assertEqual(mock_system_save.call_count, 1)
            self.assertEqual(mock_intf_new.call_count, 1)
            # name, mac, ipv4.address, ipv6.address, management, dns.name
            self.assertEqual(mock_intf_modify.call_count, 6)
            self.assertEqual(mock_intf_save.call_count, 1)

            mock_intf_modify.assert_any_call(
                mock.ANY, ["name"], "bmc.orthos2.test-default", server._token
            )

    def test_cobbler_remotepowerdevice_deployed(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = RemotePowerDevice.objects.get(fqdn="bmc.orthos2.test")

        # Act
        with mock.patch.object(
            server._xmlrpc_server, "has_item", return_value=True  # type: ignore
        ) as mock_has_item:
            result = server.remotepowerdevice_deployed(testsys)

        # Assert
        self.assertTrue(result)
        mock_has_item.assert_called_once_with("system", testsys.fqdn, server._token)

    def test_cobbler_add_machine(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with (
            mock.patch(
                "orthos2.utils.cobbler.get_default_profile",
                return_value="default_profile",
            ) as mock_default_profile,
            mock.patch.object(
                server._xmlrpc_server, "has_item", return_value=True  # type: ignore
            ) as mock_has_item,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_profile_handle",
                return_value="profile-uid",
            ) as mock_get_profile_handle,
            mock.patch.object(
                server._xmlrpc_server, "modify_system"  # type: ignore
            ) as mock_system_modify,
            mock.patch.object(
                server._xmlrpc_server, "save_system"  # type: ignore
            ) as mock_system_save,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "new_system",
                return_value="system::testsys.orthos2.test",
            ) as mock_system_new,
            mock.patch.object(server, "add_bmc") as mock_add_bmc,
            mock.patch.object(server, "add_power_options") as mock_add_power,
            mock.patch.object(server, "add_serial_console") as mock_add_serial,
            mock.patch.object(server, "add_network_interfaces") as mock_add_interface,
        ):
            server.add_machine(testsys, save=cobbler.CobblerSaveModes.NEW)

            # Assert
            self.assertEqual(mock_default_profile.call_count, 1)
            self.assertEqual(mock_has_item.call_count, 1)
            self.assertEqual(mock_get_profile_handle.call_count, 1)
            mock_get_profile_handle.assert_any_call("default_profile")
            self.assertEqual(mock_system_new.call_count, 1)
            # name, profile, filename, kernel_options and both next server families
            self.assertEqual(mock_system_modify.call_count, 6)
            self.assertEqual(mock_system_save.call_count, 1)
            self.assertEqual(mock_add_interface.call_count, 1)
            self.assertEqual(mock_add_bmc.call_count, 1)
            self.assertEqual(mock_add_power.call_count, 1)
            self.assertEqual(mock_add_serial.call_count, 1)
            mock_system_modify.assert_any_call(
                mock.ANY, ["profile"], "profile-uid", server._token
            )
            next_server_v4, next_server_v6 = cobbler.get_next_server_addresses(testsys)
            mock_system_modify.assert_any_call(
                mock.ANY, ["tftp", "next_server_v4"], next_server_v4, server._token
            )
            mock_system_modify.assert_any_call(
                mock.ANY, ["tftp", "next_server_v6"], next_server_v6, server._token
            )

    def test_cobbler_add_network_interfaces(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        object_id = "system::testsys.orthos2.test"

        with (
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "find_network_interface",
                return_value=[],
            ) as mock_intf_find,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "new_network_interface",
                return_value="intf::testsys.orthos2.test:default",
            ) as mock_intf_new,
            mock.patch.object(
                server._xmlrpc_server, "modify_network_interface"  # type: ignore
            ) as mock_intf_modify,
            mock.patch.object(
                server._xmlrpc_server, "save_network_interface"  # type: ignore
            ) as mock_intf_save,
        ):
            server.add_network_interfaces(testsys, object_id)

            # testsys.orthos2.test has 2 processable interfaces:
            #   NI pk=2 (primary, mac present, ipv6 only):
            #     new x1,
            #     modify x6 (name,mac,ipv4,ipv6,management,dns.name),
            #     save x1
            #   NI pk=3 (non-primary, mac present, ipv4 only):
            #     new x1,
            #     modify x5 (name,mac,ipv4,ipv6,management),
            #     save x1
            #   NI pk=4 (non-primary, no mac): skipped
            self.assertEqual(mock_intf_find.call_count, 2)
            self.assertEqual(mock_intf_new.call_count, 2)
            self.assertEqual(mock_intf_modify.call_count, 11)
            self.assertEqual(mock_intf_save.call_count, 2)

            # "-" rather than ":" as separator: dhcpd ends unquoted host identifiers at ":"
            mock_intf_modify.assert_any_call(
                mock.ANY, ["name"], "testsys.orthos2.test-default", server._token
            )
            mock_intf_modify.assert_any_call(
                mock.ANY, ["name"], "testsys.orthos2.test-1", server._token
            )

    def _legacy_interface_server(
        self, existing: List[Dict[str, Any]]
    ) -> cobbler.CobblerServer:
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        server._xmlrpc_server = mock.MagicMock()  # type: ignore
        server._xmlrpc_server.find_network_interface.return_value = existing  # type: ignore
        server._xmlrpc_server.new_network_interface.return_value = "new-uid"  # type: ignore
        return server

    def test_cobbler_add_network_interfaces_reuses_legacy_interface(self) -> None:
        """
        Interfaces from Cobbler 3.3.x are named "default"/"<idx>". They must be renamed instead of duplicated,
        otherwise setting the MAC address conflicts with the old interface.
        """
        # Arrange
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        primary = testsys.networkinterfaces.get(primary=True)
        server = self._legacy_interface_server(
            [
                {
                    "uid": "legacy-uid",
                    "name": "default",
                    "mac_address": primary.mac_address.lower(),
                }
            ]
        )

        # Act
        server.add_network_interfaces(testsys, "system-uid")

        # Assert
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        xmlrpc_server.find_network_interface.assert_any_call(
            {"system_uid": "system-uid"}, True, False, server._token
        )
        # Only the non-primary interface is new
        xmlrpc_server.new_network_interface.assert_called_once_with(
            "system-uid", server._token
        )
        xmlrpc_server.remove_network_interface.assert_not_called()
        xmlrpc_server.modify_network_interface.assert_any_call(
            "legacy-uid", ["name"], "testsys.orthos2.test-default", server._token
        )
        xmlrpc_server.save_network_interface.assert_any_call(
            "legacy-uid", True, True, "bypass", server._token
        )

    def test_cobbler_add_network_interfaces_reuses_current_name(self) -> None:
        # Arrange
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        server = self._legacy_interface_server(
            [
                {
                    "uid": "current-uid",
                    "name": "testsys.orthos2.test-default",
                    "mac_address": "",
                }
            ]
        )

        # Act
        server.add_network_interfaces(testsys, "system-uid")

        # Assert
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        xmlrpc_server.save_network_interface.assert_any_call(
            "current-uid", True, True, "bypass", server._token
        )

    def test_cobbler_add_network_interfaces_removes_stale_duplicates(self) -> None:
        # Arrange
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        primary = testsys.networkinterfaces.get(primary=True)
        server = self._legacy_interface_server(
            [
                {
                    "uid": "current-uid",
                    "name": "testsys.orthos2.test-default",
                    "mac_address": "00:00:00:00:00:01",
                },
                {
                    "uid": "stale-legacy-uid",
                    "name": "default",
                    "mac_address": primary.mac_address,
                },
                {
                    "uid": "stale-mac-uid",
                    "name": "other",
                    "mac_address": primary.mac_address.lower(),
                },
                {
                    "uid": "unrelated-uid",
                    "name": "testsys-sp.orthos2.test-bmc",
                    "mac_address": "00:00:00:00:00:02",
                },
            ]
        )

        # Act
        server.add_network_interfaces(testsys, "system-uid")

        # Assert
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        removed = [
            call.args[0]
            for call in xmlrpc_server.remove_network_interface.call_args_list
        ]
        self.assertEqual(sorted(removed), ["stale-legacy-uid", "stale-mac-uid"])
        xmlrpc_server.save_network_interface.assert_any_call(
            "current-uid", True, True, "bypass", server._token
        )

    def test_cobbler_add_bmc_reuses_legacy_interface(self) -> None:
        # Arrange
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        bmc = testsys.bmcs.get(primary=True)
        server = self._legacy_interface_server(
            [
                {
                    "uid": "legacy-bmc-uid",
                    "name": f"{bmc.fqdn}-bmc",
                    "mac_address": bmc.mac.lower(),
                }
            ]
        )

        # Act
        server.add_bmc(testsys, "system-uid")

        # Assert
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        xmlrpc_server.new_network_interface.assert_not_called()
        xmlrpc_server.modify_network_interface.assert_any_call(
            "legacy-bmc-uid", ["name"], "testsys.orthos2.test-bmc", server._token
        )
        xmlrpc_server.save_network_interface.assert_called_once_with(
            "legacy-bmc-uid", True, True, "bypass", server._token
        )

    def test_cobbler_add_bmc(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        with (
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "find_network_interface",
                return_value=[],
            ) as mock_intf_find,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "new_network_interface",
                return_value="intf::testsys.orthos2.test:bmc",
            ) as mock_intf_new,
            mock.patch.object(
                server._xmlrpc_server, "modify_network_interface"  # type: ignore
            ) as mock_intf_modify,
            mock.patch.object(
                server._xmlrpc_server, "save_network_interface"  # type: ignore
            ) as mock_intf_save,
        ):
            server.add_bmc(testsys, "system::testsys.orthos2.test")

            # Once to pick the interface to write, once to prune stale BMC interfaces.
            self.assertEqual(mock_intf_find.call_count, 2)
            self.assertEqual(mock_intf_new.call_count, 1)
            # name, interface_type, mac_address, dns.name (the fixture BMC has no IPs)
            self.assertEqual(mock_intf_modify.call_count, 4)
            self.assertEqual(mock_intf_save.call_count, 1)

            mock_intf_modify.assert_any_call(
                mock.ANY, ["name"], "testsys.orthos2.test-bmc", server._token
            )

    def _add_second_bmc(self, machine: Machine) -> BMC:
        second = BMC(
            machine=machine,
            fqdn="testsys-sp2.orthos2.test",
            mac="AA:BB:CC:DD:EE:02",
            fence_agent=RemotePowerType.objects.get(name="ipmilanplus"),
            ip_address_v4="192.0.2.42",
        )
        second.save()
        return second

    def test_cobbler_add_bmc_multiple(self) -> None:
        """
        Every BMC gets its own Cobbler interface.

        The primary BMC keeps the "<fqdn>-bmc" name, additional ones are named "<fqdn>-bmc-<pk>".
        """
        # Arrange
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        second = self._add_second_bmc(testsys)
        server = self._legacy_interface_server([])
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        xmlrpc_server.new_network_interface.side_effect = ["primary-uid", "second-uid"]

        # Act
        server.add_bmc(testsys, "system-uid")

        # Assert
        self.assertEqual(xmlrpc_server.new_network_interface.call_count, 2)
        xmlrpc_server.modify_network_interface.assert_any_call(
            "primary-uid", ["name"], "testsys.orthos2.test-bmc", server._token
        )
        xmlrpc_server.modify_network_interface.assert_any_call(
            "primary-uid",
            ["mac_address"],
            testsys.bmcs.get(primary=True).mac,
            server._token,
        )
        xmlrpc_server.modify_network_interface.assert_any_call(
            "second-uid",
            ["name"],
            f"testsys.orthos2.test-bmc-{second.pk}",
            server._token,
        )
        xmlrpc_server.modify_network_interface.assert_any_call(
            "second-uid", ["interface_type"], "bmc", server._token
        )
        xmlrpc_server.modify_network_interface.assert_any_call(
            "second-uid", ["mac_address"], second.mac, server._token
        )
        xmlrpc_server.modify_network_interface.assert_any_call(
            "second-uid", ["dns", "name"], second.fqdn, server._token
        )
        xmlrpc_server.modify_network_interface.assert_any_call(
            "second-uid", ["ipv4", "address"], "192.0.2.42", server._token
        )
        xmlrpc_server.save_network_interface.assert_any_call(
            "primary-uid", True, True, "new", server._token
        )
        xmlrpc_server.save_network_interface.assert_any_call(
            "second-uid", True, True, "new", server._token
        )
        xmlrpc_server.remove_network_interface.assert_not_called()

    def test_cobbler_add_bmc_prunes_stale_bmc_interfaces(self) -> None:
        """
        BMC interfaces in Cobbler whose BMC doesn't exist in Orthos 2 anymore are removed.
        """
        # Arrange
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        second = self._add_second_bmc(testsys)
        server = self._legacy_interface_server(
            [
                {
                    "uid": "primary-uid",
                    "name": "testsys.orthos2.test-bmc",
                    "interface_type": "bmc",
                    "mac_address": testsys.bmcs.get(primary=True).mac.lower(),
                },
                {
                    "uid": "second-uid",
                    "name": f"testsys.orthos2.test-bmc-{second.pk}",
                    "interface_type": "bmc",
                    "mac_address": second.mac.lower(),
                },
                {
                    "uid": "stale-uid",
                    "name": "testsys.orthos2.test-bmc-9999",
                    "interface_type": "bmc",
                    "mac_address": "aa:bb:cc:dd:ee:99",
                },
                {
                    "uid": "default-uid",
                    "name": "testsys.orthos2.test-default",
                    "interface_type": "na",
                    "mac_address": "aa:bb:cc:dd:ee:00",
                },
            ]
        )

        # Act
        server.add_bmc(testsys, "system-uid")

        # Assert
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        xmlrpc_server.new_network_interface.assert_not_called()
        xmlrpc_server.remove_network_interface.assert_called_once_with(
            "stale-uid", server._token
        )
        xmlrpc_server.save_network_interface.assert_any_call(
            "primary-uid", True, True, "bypass", server._token
        )
        xmlrpc_server.save_network_interface.assert_any_call(
            "second-uid", True, True, "bypass", server._token
        )

    def test_cobbler_add_bmc_without_bmc(self) -> None:
        # Arrange
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        testsys.bmcs.all().delete()
        server = self._legacy_interface_server([])

        # Act
        server.add_bmc(testsys, "system-uid")

        # Assert
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        xmlrpc_server.new_network_interface.assert_not_called()
        xmlrpc_server.save_network_interface.assert_not_called()

    def test_cobbler_remove_bmc_removes_all_bmc_interfaces(self) -> None:
        # Arrange
        server = self._legacy_interface_server(
            [
                {"uid": "primary-uid", "name": "testsys.orthos2.test-bmc"},
                {"uid": "second-uid", "name": "testsys.orthos2.test-bmc-7"},
                {"uid": "default-uid", "name": "testsys.orthos2.test-default"},
            ]
        )
        xmlrpc_server: mock.MagicMock = server._xmlrpc_server  # type: ignore
        xmlrpc_server.get_system_handle.return_value = "system-uid"

        # Act
        server.remove_bmc("testsys.orthos2.test")

        # Assert
        removed = sorted(
            call.args[0]
            for call in xmlrpc_server.remove_network_interface.call_args_list
        )
        self.assertEqual(removed, ["primary-uid", "second-uid"])

    def test_cobbler_add_serial_console(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with mock.patch.object(
            server._xmlrpc_server, "modify_system"  # type: ignore
        ) as mock_system_modify:
            server.add_serial_console(testsys, "system::testsys.orthos2.test")

            # Assert
            self.assertEqual(mock_system_modify.call_count, 2)

    def test_cobbler_add_power_options(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        object_id = "system::testsys.orthos2.test"

        # Act
        with mock.patch.object(
            server._xmlrpc_server, "modify_system"  # type: ignore
        ) as mock_system_modify:
            server.add_power_options(testsys, object_id)

            # Assert
            self.assertEqual(mock_system_modify.call_count, 4)
            # Power fields need a ["power", <field>] path; flat "power_*" names silently
            # land on a disconnected attribute.
            for call in mock_system_modify.mock_calls:
                attribute_path = call.args[1]
                self.assertEqual(len(attribute_path), 2)
                self.assertEqual(attribute_path[0], "power")

    def test_cobbler_add_power_options_bmc_without_username(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        server._token = "token"  # skip the real login, the test is hermetic
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        bmc_agent = RemotePowerType.objects.get(name="ipmilanplus")
        testsys.bmcs.update(fence_agent=bmc_agent, username="", password="secret")
        testsys.remotepower.fence_agent = bmc_agent
        ServerConfig.objects.update_or_create(
            key="remotepower.default.username", defaults={"value": "default-user"}
        )
        object_id = "system::testsys.orthos2.test"

        # Act
        with mock.patch.object(
            server._xmlrpc_server, "modify_system"  # type: ignore
        ) as mock_system_modify:
            server.add_power_options(testsys, object_id)

        # Assert
        mock_system_modify.assert_any_call(
            object_id, ["power", "user"], "", server._token
        )
        mock_system_modify.assert_any_call(
            object_id, ["power", "password"], "secret", server._token
        )

    def test_cobbler_set_netboot_state(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with mock.patch.object(
            server._xmlrpc_server,  # type: ignore
            "get_system_handle",
            return_value="system::testsys.orthos2.test",
        ) as mock_system_handle:
            with mock.patch.object(
                server._xmlrpc_server, "modify_system"  # type: ignore
            ) as mock_system_modify:
                server.set_netboot_state(testsys, True)

                # Assert
                self.assertEqual(mock_system_handle.call_count, 1)
                self.assertEqual(mock_system_modify.call_count, 1)

    def test_cobbler_machine_deployed(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        result = server.machine_deployed(testsys)

        # Assert
        self.assertFalse(result)

    def test_cobbler_update_or_add(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with mock.patch.object(server, "add_machine") as mock_add_machine:
            server.update_or_add(testsys)

            # Assert
            self.assertEqual(mock_add_machine.call_count, 1)
            mock_add_machine.assert_called_with(
                testsys, save=cobbler.CobblerSaveModes.NEW
            )

    def test_cobbler_remove(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with (
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_system_handle",
                return_value="system-uid",
            ) as mock_system_handle,
            mock.patch.object(
                server._xmlrpc_server, "remove_system"  # type: ignore
            ) as mock_system_remove,
        ):
            server.remove(testsys)

            # Assert
            self.assertEqual(mock_system_handle.call_count, 1)
            mock_system_handle.assert_any_call(testsys.fqdn)
            mock_system_remove.assert_called_once_with(
                "system-uid", server._token, True
            )

    def test_cobbler_remove_by_name(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        server._token = "token"  # type: ignore

        # Act
        with (
            mock.patch.object(server, "is_running", return_value=True),
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_system_handle",
                return_value="system-uid",
            ) as mock_system_handle,
            mock.patch.object(
                server._xmlrpc_server, "remove_system"  # type: ignore
            ) as mock_system_remove,
        ):
            server.remove_by_name("stale.orthos2.test")

            # Assert
            mock_system_handle.assert_called_once_with("stale.orthos2.test")
            mock_system_remove.assert_called_once_with("system-uid", mock.ANY, True)

    def test_cobbler_remove_by_name_not_running(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        server._token = "token"  # type: ignore

        # Act/Assert
        with mock.patch.object(server, "is_running", return_value=False):
            self.assertRaises(
                cobbler.CobblerException,
                server.remove_by_name,
                "stale.orthos2.test",
            )

    def test_cobbler_prune_stale_dry_run(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with (
            mock.patch.object(
                server,
                "get_machines",
                return_value=["testsys.orthos2.test", "stale.orthos2.test"],
            ),
            mock.patch.object(server, "remove_by_name") as mock_remove_by_name,
        ):
            result = server.prune_stale({"testsys.orthos2.test"}, dry_run=True)

            # Assert
            self.assertEqual(result, ["stale.orthos2.test"])
            mock_remove_by_name.assert_not_called()

    def test_cobbler_prune_stale_removes(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with (
            mock.patch.object(
                server,
                "get_machines",
                return_value=["testsys.orthos2.test", "stale.orthos2.test"],
            ),
            mock.patch.object(server, "remove_by_name") as mock_remove_by_name,
        ):
            result = server.prune_stale({"testsys.orthos2.test"}, dry_run=False)

            # Assert
            self.assertEqual(result, ["stale.orthos2.test"])
            mock_remove_by_name.assert_called_once_with("stale.orthos2.test")

    def test_cobbler_prune_stale_no_stale(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with (
            mock.patch.object(
                server, "get_machines", return_value=["testsys.orthos2.test"]
            ),
            mock.patch.object(server, "remove_by_name") as mock_remove_by_name,
        ):
            result = server.prune_stale({"testsys.orthos2.test"}, dry_run=False)

            # Assert
            self.assertEqual(result, [])
            mock_remove_by_name.assert_not_called()

    def test_cobbler_prune_stale_foreign_domain_protected(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with (
            mock.patch.object(
                server,
                "get_machines",
                return_value=["testsys.orthos2.test", "other.foreign-domain.test"],
            ),
            mock.patch.object(server, "remove_by_name") as mock_remove_by_name,
        ):
            result = server.prune_stale({"testsys.orthos2.test"}, dry_run=False)

            # Assert
            self.assertEqual(result, [])
            mock_remove_by_name.assert_not_called()

    def test_cobbler_remove_bmc(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        with (
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_system_handle",
                return_value="system-uid",
            ) as mock_system_handle,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "find_network_interface",
                return_value=[
                    {
                        "uid": "intf-uid",
                        "name": "testsys.orthos2.test-bmc",
                        "interface_type": "bmc",
                    },
                    {"uid": "default-uid", "name": "testsys.orthos2.test-default"},
                ],
            ),
            mock.patch.object(
                server._xmlrpc_server, "remove_network_interface"  # type: ignore
            ) as mock_intf_remove,
        ):
            server.remove_bmc("testsys.orthos2.test")

            mock_system_handle.assert_called_once_with("testsys.orthos2.test")
            mock_intf_remove.assert_called_once_with("intf-uid", server._token)

    def test_cobbler_remove_bmc_legacy_name(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        with (
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_system_handle",
                return_value="system-uid",
            ),
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "find_network_interface",
                return_value=[
                    {"uid": "intf-uid", "name": "testsys-sp.orthos2.test-bmc"}
                ],
            ),
            mock.patch.object(
                server._xmlrpc_server, "remove_network_interface"  # type: ignore
            ) as mock_intf_remove,
        ):
            server.remove_bmc("testsys.orthos2.test")

            mock_intf_remove.assert_called_once_with("intf-uid", server._token)

    def test_cobbler_remove_bmc_unknown_system(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        with (
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_system_handle",
                return_value="~",
            ),
            mock.patch.object(
                server._xmlrpc_server, "remove_network_interface"  # type: ignore
            ) as mock_intf_remove,
        ):
            server.remove_bmc("testsys.orthos2.test")

            mock_intf_remove.assert_not_called()

    def test_cobbler_remove_serial_console(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with mock.patch.object(
            server._xmlrpc_server, "modify_system"  # type: ignore
        ) as mock_system_modify:
            server.remove_serial_console("system::testsys.orthos2.test")

            # Assert
            self.assertEqual(mock_system_modify.call_count, 2)

    def test_cobbler_remove_power_options(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with mock.patch.object(
            server._xmlrpc_server, "modify_system"  # type: ignore
        ) as mock_system_modify:
            server.remove_power_options("system::testsys.orthos2.test")

            # Assert
            self.assertEqual(mock_system_modify.call_count, 7)
            for call in mock_system_modify.mock_calls:
                attribute_path = call.args[1]
                self.assertEqual(len(attribute_path), 2)
                self.assertEqual(attribute_path[0], "power")

    def test_cobbler_sync_dhcp(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with mock.patch.object(server._xmlrpc_server, "sync_dhcp") as mock_sync_dhcp:  # type: ignore
            server.sync_dhcp()

            # Assert
            self.assertEqual(mock_sync_dhcp.call_count, 1)

    def test_cobbler_is_running(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        running = server.is_running()

        # Assert
        self.assertTrue(running)

    def test_cobbler_get_profiles(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        with mock.patch.object(
            server._xmlrpc_server,  # type: ignore
            "find_profile",
            return_value=[],
        ) as mock_find_profile:
            # Act
            profiles = server.get_profiles("x86_64")

            # Assert: Cobbler 4.0.0 signature: (criteria, expand, resolved, token)
            mock_find_profile.assert_called_once_with(
                {"name": "x86_64*"}, False, False, server._token
            )
        self.assertTrue(isinstance(profiles, list))  # type: ignore
        self.assertEqual(len(profiles), 0)

    def test_cobbler_get_machines(self) -> None:
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)

        # Act
        with (
            mock.patch.object(server, "is_running", return_value=True),
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_item_names",
                return_value=["a.orthos2.test", "b.orthos2.test"],
            ) as mock_item_names,
        ):
            machines = server.get_machines()

        # Assert
        mock_item_names.assert_called_once_with("system")
        self.assertEqual(machines, ["a.orthos2.test", "b.orthos2.test"])

    def test_cobbler_powerswitch_uses_system_uid(self) -> None:
        """
        Cobbler >=4.0.0 identifies systems by uid, so powerswitch must pass the uid handle to
        background_power_system() and not the FQDN.
        """
        # Arrange
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        server._token = "token"  # skip the real login, the test is hermetic
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with (
            mock.patch.object(server, "is_running", return_value=True),
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_system_handle",
                return_value="system-uid",
            ) as mock_system_handle,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "background_power_system",
                return_value="task-id",
            ) as mock_power,
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_task_status",
                return_value=["", "", "complete"],
            ),
            mock.patch.object(
                server._xmlrpc_server,  # type: ignore
                "get_event_log",
                return_value="event log",
            ),
        ):
            result = server.powerswitch(testsys, "reboot")

        # Assert
        mock_system_handle.assert_called_once_with(testsys.fqdn)
        mock_power.assert_called_once_with(
            {"systems": ["system-uid"], "power": "reboot"}, server._token
        )
        self.assertEqual(result, "event log")

    def _hermetic_server(self) -> cobbler.CobblerServer:
        """
        Create a CobblerServer that skips the real login and has a mocked XML-RPC proxy.
        """
        domain = Domain.objects.get(name="orthos2.test")
        domain.cobbler_server = Machine.objects.get(fqdn="cobbler.orthos2.test")
        server = cobbler.CobblerServer(domain)
        server._token = "token"
        server._xmlrpc_server = mock.MagicMock()  # type: ignore
        return server

    def test_cobbler_powerswitch_unknown_system(self) -> None:
        # Arrange
        server = self._hermetic_server()
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        server._xmlrpc_server.get_system_handle.side_effect = xmlrpc.client.Fault(  # type: ignore
            1, "unknown system"
        )

        # Act & Assert
        with mock.patch.object(server, "is_running", return_value=True):
            with self.assertRaises(cobbler.CobblerException):
                server.powerswitch(testsys, "reboot")
        server._xmlrpc_server.background_power_system.assert_not_called()  # type: ignore

    def test_cobbler_powerswitch_not_running(self) -> None:
        # Arrange
        server = self._hermetic_server()
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act & Assert
        with mock.patch.object(server, "is_running", return_value=False):
            with self.assertRaises(cobbler.CobblerException):
                server.powerswitch(testsys, "reboot")

    def test_cobbler_get_profile_uid(self) -> None:
        # Arrange
        server = self._hermetic_server()
        server._xmlrpc_server.get_profile_handle.return_value = "profile-uid"  # type: ignore

        # Act
        result = server._get_profile_uid("x86_64:sles")  # type: ignore

        # Assert
        self.assertEqual(result, "profile-uid")
        server._xmlrpc_server.get_profile_handle.assert_called_once_with(  # type: ignore
            "x86_64:sles"
        )

    def test_cobbler_get_profile_uid_wrong_type(self) -> None:
        # Arrange
        server = self._hermetic_server()
        server._xmlrpc_server.get_profile_handle.return_value = False  # type: ignore

        # Act & Assert
        with self.assertRaises(TypeError):
            server._get_profile_uid("x86_64:sles")  # type: ignore

    def test_cobbler_setup_with_profile(self) -> None:
        # Arrange
        server = self._hermetic_server()
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        proxy = server._xmlrpc_server
        proxy.get_system_handle.return_value = "system-uid"  # type: ignore
        proxy.get_profile_handle.return_value = "profile-uid"  # type: ignore

        # Act
        server.setup(testsys, "sles")

        # Assert
        proxy.get_profile_handle.assert_called_once_with(  # type: ignore
            f"{testsys.architecture}:sles"
        )
        proxy.modify_system.assert_any_call(  # type: ignore
            "system-uid", ["profile"], "profile-uid", "token"
        )
        proxy.modify_system.assert_any_call(  # type: ignore
            "system-uid", ["netboot_enabled"], True, "token"
        )
        proxy.save_system.assert_called_once_with(  # type: ignore
            "system-uid", True, True, "bypass", "token"
        )

    def test_cobbler_setup_without_profile(self) -> None:
        # Arrange
        server = self._hermetic_server()
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        proxy = server._xmlrpc_server
        proxy.get_system_handle.return_value = "system-uid"  # type: ignore

        # Act
        server.setup(testsys, "")

        # Assert
        proxy.get_profile_handle.assert_not_called()  # type: ignore
        proxy.modify_system.assert_called_once_with(  # type: ignore
            "system-uid", ["netboot_enabled"], True, "token"
        )
        proxy.save_system.assert_called_once_with(  # type: ignore
            "system-uid", True, True, "bypass", "token"
        )

    def test_cobbler_login_sets_token(self) -> None:
        # Arrange
        server = self._hermetic_server()
        server._token = ""
        server._xmlrpc_server.login.return_value = "new-token"  # type: ignore

        # Act
        server._login()  # type: ignore

        # Assert
        self.assertEqual(server._token, "new-token")
        server._xmlrpc_server.login.assert_called_once_with(  # type: ignore
            server._domain.cobbler_server_username,  # type: ignore
            server._domain.cobbler_server_password,  # type: ignore
        )

    def test_cobbler_login_wrong_type(self) -> None:
        # Arrange
        server = self._hermetic_server()
        server._token = ""
        server._xmlrpc_server.login.return_value = 42  # type: ignore

        # Act & Assert
        with self.assertRaises(TypeError):
            server._login()  # type: ignore
        self.assertEqual(server._token, "")

    def test_cobbler_login_errors_keep_token_empty(self) -> None:
        """
        Current behaviour: login errors are logged and swallowed, the token stays empty.
        """
        for error in (xmlrpc.client.Fault(1, "denied"), OSError("unreachable")):
            with self.subTest(error=type(error).__name__):
                # Arrange
                server = self._hermetic_server()
                server._token = ""
                server._xmlrpc_server.login.side_effect = error  # type: ignore

                # Act
                server._login()  # type: ignore

                # Assert
                self.assertEqual(server._token, "")

    def test_cobbler_login_required_logs_in_without_token(self) -> None:
        # Arrange
        server = self._hermetic_server()
        server._token = ""
        server._xmlrpc_server.token_check.return_value = False  # type: ignore
        server._xmlrpc_server.has_item.return_value = True  # type: ignore
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with mock.patch.object(server, "_login") as mock_login:
            server.machine_deployed(testsys)

        # Assert
        mock_login.assert_called_once_with()

    def test_cobbler_login_required_skips_login_with_token(self) -> None:
        # Arrange
        server = self._hermetic_server()
        server._xmlrpc_server.has_item.return_value = True  # type: ignore
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")

        # Act
        with mock.patch.object(server, "_login") as mock_login:
            server.machine_deployed(testsys)

        # Assert
        mock_login.assert_not_called()

    def test_cobbler_get_task_status(self) -> None:
        # Arrange
        server = self._hermetic_server()
        server._xmlrpc_server.get_task_status.return_value = [  # type: ignore
            "name",
            1.0,
            "running",
            [],
        ]

        # Act
        status = server._CobblerServer__get_task_status("event-1")  # type: ignore

        # Assert
        self.assertEqual(status, "running")
        server._xmlrpc_server.get_task_status.assert_called_once_with("event-1")  # type: ignore

    def test_cobbler_get_task_status_wrong_types(self) -> None:
        for value in ("running", ["name", 1.0, 3, []]):
            with self.subTest(value=value):
                # Arrange
                server = self._hermetic_server()
                server._xmlrpc_server.get_task_status.return_value = value  # type: ignore

                # Act & Assert
                with self.assertRaises(TypeError):
                    server._CobblerServer__get_task_status("event-1")  # type: ignore

    def _powerswitch(self, server: cobbler.CobblerServer, statuses: List[Any]) -> Any:
        """
        Run powerswitch with a sequence of task statuses and return (result, sleep mock).
        """
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        proxy = server._xmlrpc_server
        proxy.get_system_handle.return_value = "system-uid"  # type: ignore
        proxy.background_power_system.return_value = "event-1"  # type: ignore
        proxy.get_task_status.side_effect = [["", 0.0, st, []] for st in statuses]  # type: ignore
        proxy.get_event_log.return_value = "event log"  # type: ignore
        with (
            mock.patch.object(server, "is_running", return_value=True),
            mock.patch("orthos2.utils.cobbler.time.sleep") as mock_sleep,
        ):
            result = server.powerswitch(testsys, "reboot")
        return result, mock_sleep

    def test_cobbler_powerswitch_waits_for_running_task(self) -> None:
        # Arrange
        server = self._hermetic_server()

        # Act
        result, mock_sleep = self._powerswitch(
            server, ["running", "running", "complete"]
        )

        # Assert
        self.assertEqual(result, "event log")
        self.assertEqual(mock_sleep.call_count, 2)
        server._xmlrpc_server.get_event_log.assert_called_once_with("event-1")  # type: ignore

    def test_cobbler_powerswitch_waits_while_task_reports_notification(self) -> None:
        """
        Cobbler >=4.0.0 reports a background task as "notification" until it is finished and never as "running". The
        event log must only be read once the task reached a final state.
        """
        # Arrange
        server = self._hermetic_server()

        # Act
        result, mock_sleep = self._powerswitch(
            server, ["notification", "notification", "complete"]
        )

        # Assert
        self.assertEqual(result, "event log")
        self.assertEqual(server._xmlrpc_server.get_task_status.call_count, 3)  # type: ignore
        self.assertEqual(mock_sleep.call_count, 2)
        server._xmlrpc_server.get_event_log.assert_called_once_with("event-1")  # type: ignore

    def test_cobbler_powerswitch_stops_waiting_for_failed_task(self) -> None:
        # Arrange
        server = self._hermetic_server()

        # Act
        result, mock_sleep = self._powerswitch(server, ["notification", "failed"])

        # Assert
        self.assertEqual(result, "event log")
        self.assertEqual(mock_sleep.call_count, 1)

    def test_cobbler_powerswitch_raises_when_task_does_not_finish(self) -> None:
        """
        A task that does not finish in time must raise, since its partial event log can't be interpreted and
        would be reported as an inconclusive result or, for on/off/reboot, as a success.
        """
        # Arrange
        server = self._hermetic_server()

        # Act & Assert
        with (
            mock.patch.object(cobbler, "POWER_TASK_MAX_WAIT", 6),
            mock.patch.object(cobbler, "POWER_TASK_POLL_INTERVAL", 2),
            self.assertRaises(cobbler.CobblerException),
        ):
            self._powerswitch(server, ["notification"] * 4)
        server._xmlrpc_server.get_event_log.assert_not_called()  # type: ignore

    def test_cobbler_powerswitch_task_fault(self) -> None:
        # Arrange
        server = self._hermetic_server()
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        proxy = server._xmlrpc_server
        proxy.get_system_handle.return_value = "system-uid"  # type: ignore
        proxy.background_power_system.return_value = "event-1"  # type: ignore
        proxy.get_task_status.side_effect = xmlrpc.client.Fault(1, "no event")  # type: ignore

        # Act & Assert
        with mock.patch.object(server, "is_running", return_value=True):
            with self.assertRaises(cobbler.CobblerException):
                server.powerswitch(testsys, "reboot")

    def test_cobbler_powerswitch_logs_event_id(self) -> None:
        """
        The Cobbler event ID is informational and lets operators find the task on the Cobbler server.
        """
        # Arrange: the module disables logging globally, enable it for this test only.
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        server = self._hermetic_server()
        testsys = Machine.objects.get(fqdn="testsys.orthos2.test")
        proxy = server._xmlrpc_server
        proxy.get_system_handle.return_value = "system-uid"  # type: ignore
        proxy.background_power_system.return_value = "event-123"  # type: ignore
        proxy.get_task_status.return_value = ["", "", "complete"]  # type: ignore
        proxy.get_event_log.return_value = "event log"  # type: ignore

        # Act
        with (
            mock.patch.object(server, "is_running", return_value=True),
            self.assertLogs("utils", level="INFO") as logs,
        ):
            server.powerswitch(testsys, "reboot")

        # Assert
        event_lines = [r for r in logs.records if "event-123" in r.getMessage()]
        self.assertEqual(len(event_lines), 1)
        self.assertEqual(event_lines[0].levelno, logging.INFO)
        self.assertIn(testsys.fqdn, event_lines[0].getMessage())
        self.assertNotIn("event log", event_lines[0].getMessage())


class SharedBMCTests(TestCase):
    """
    Enclosure BMCs that two or more machines use are written as dedicated Cobbler systems.
    """

    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def setUp(self) -> None:
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        self.machine_a = Machine.objects.get(fqdn="cobbler.orthos2.test")
        self.machine_b = Machine.objects.get(fqdn="testsys.orthos2.test")
        self.machine_a.bmcs.all().delete()
        self.machine_b.bmcs.all().delete()
        self.domain = Domain.objects.get(name="orthos2.test")
        self.domain.cobbler_server = self.machine_a
        self.domain.save()
        self.bmc = BMC.objects.create(
            enclosure=Enclosure.objects.get(name="test"),
            fqdn="fsp.orthos2.test",
            mac="AA:BB:CC:EE:00:01",
            fence_agent=RemotePowerType.objects.get(name="ipmilanplus"),
            ip_address_v4="192.0.2.77",
        )
        ServerConfig.objects.update_or_create(
            key="cobbler.bmc.placeholder.image",
            defaults={"value": "orthos2-bmc-placeholder"},
        )
        self.systems: Dict[str, Dict[str, Any]] = {}
        self.interfaces: Dict[str, List[Dict[str, Any]]] = {}
        self.server = cobbler.CobblerServer(self.domain)
        self.proxy = mock.MagicMock()
        self.server._xmlrpc_server = self.proxy  # type: ignore
        self.proxy.get_item_names.side_effect = lambda what: list(self.systems)
        self.proxy.get_system_handle.side_effect = lambda name: f"uid-{name}"
        self.proxy.get_system.side_effect = lambda uid, *args: next(
            (s for s in self.systems.values() if s.get("uid") == uid), {}
        )
        self.proxy.find_system.side_effect = lambda criteria, *args: [
            s for s in self.systems.values() if s.get("comment") == criteria["comment"]
        ]
        self.proxy.find_network_interface.side_effect = (
            lambda criteria, *args: self.interfaces.get(criteria["system_uid"], [])
        )
        self.proxy.get_image_handle.return_value = "image-uid"
        self.proxy.new_system.return_value = "new-system-uid"
        self.proxy.new_network_interface.return_value = "new-intf-uid"

    def _add_system(self, name: str, comment: str = "") -> None:
        self.systems[name] = {"name": name, "uid": f"uid-{name}", "comment": comment}

    def _call_names(self) -> List[str]:
        return [call[0] for call in self.proxy.mock_calls]

    def _deploy_by_add_bmc(self) -> mock.MagicMock:
        """
        Replace the full machine update by writing the BMC interfaces only, which is what changes here.
        """
        return mock.patch.object(  # type: ignore[return-value]
            self.server,
            "update_or_add",
            side_effect=lambda machine: self.server.add_bmc(
                machine, f"uid-{machine.fqdn}"
            ),
        )

    def test_add_bmc_skips_shared_enclosure_bmc(self) -> None:
        # Arrange
        self.interfaces["uid-testsys.orthos2.test"] = [
            {
                "uid": "old-bmc-intf",
                "name": "testsys.orthos2.test-bmc",
                "interface_type": "bmc",
                "mac_address": self.bmc.mac.lower(),
            }
        ]

        # Act
        self.server.add_bmc(self.machine_b, "uid-testsys.orthos2.test")

        # Assert
        self.proxy.new_network_interface.assert_not_called()
        self.proxy.save_network_interface.assert_not_called()
        self.proxy.remove_network_interface.assert_called_once_with(
            "old-bmc-intf", self.server._token
        )

    def test_add_bmc_writes_enclosure_bmc_with_single_user(self) -> None:
        # Arrange
        Machine.objects.filter(pk=self.machine_a.pk).update(active=False)

        # Act
        self.server.add_bmc(self.machine_b, "uid-testsys.orthos2.test")

        # Assert
        self.proxy.new_network_interface.assert_called_once_with(
            "uid-testsys.orthos2.test", self.server._token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["name"], "testsys.orthos2.test-bmc", self.server._token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["mac_address"], self.bmc.mac, self.server._token
        )
        self.proxy.save_network_interface.assert_called_once_with(
            "new-intf-uid", True, True, "new", self.server._token
        )

    def test_add_bmc_skips_enclosure_bmc_for_inactive_machine(self) -> None:
        """
        An inactive machine is not a user of the enclosure BMC, so it must not keep its MAC address.
        """
        # Arrange
        Machine.objects.filter(pk=self.machine_b.pk).update(active=False)
        self.interfaces["uid-testsys.orthos2.test"] = [
            {
                "uid": "old-bmc-intf",
                "name": "testsys.orthos2.test-bmc",
                "interface_type": "bmc",
                "mac_address": self.bmc.mac.lower(),
            }
        ]

        # Act
        self.server.add_bmc(
            Machine.objects.get(pk=self.machine_b.pk), "uid-testsys.orthos2.test"
        )

        # Assert
        self.proxy.new_network_interface.assert_not_called()
        self.proxy.save_network_interface.assert_not_called()
        self.proxy.remove_network_interface.assert_called_once_with(
            "old-bmc-intf", self.server._token
        )

    def test_shared_bmcs_counts_users_of_all_domains_of_the_server(self) -> None:
        # Arrange
        other_domain = Domain.objects.create(
            name="sub.orthos2.test",
            ip_v4="192.168.7.0",
            ip_v6="2001:db8:7::",
            dynamic_range_v4_start="192.168.7.200",
            dynamic_range_v4_end="192.168.7.250",
            dynamic_range_v6_start="2001:db8:7::200",
            dynamic_range_v6_end="2001:db8:7::250",
            cobbler_server=self.machine_a,
        )
        Machine.objects.filter(pk=self.machine_b.pk).update(fqdn_domain=other_domain)

        # Act & Assert
        self.assertEqual(self.server.shared_bmcs(), [self.bmc])

        Domain.objects.filter(pk=other_domain.pk).update(cobbler_server=self.machine_b)
        self.assertEqual(self.server.shared_bmcs(), [])

    def test_deploy_shared_bmc_creates_dedicated_system(self) -> None:
        # Act
        self.server.deploy_shared_bmc(self.bmc)

        # Assert
        token = self.server._token
        self.proxy.get_image_handle.assert_called_once_with("orthos2-bmc-placeholder")
        self.proxy.new_system.assert_called_once_with(token)
        self.proxy.modify_system.assert_any_call(
            "new-system-uid", ["name"], "fsp.orthos2.test", token
        )
        self.proxy.modify_system.assert_any_call(
            "new-system-uid", ["image"], "image-uid", token
        )
        self.proxy.modify_system.assert_any_call(
            "new-system-uid", ["comment"], "Shared BMC managed by Orthos 2", token
        )
        self.proxy.modify_system.assert_any_call(
            "new-system-uid", ["netboot_enabled"], False, token
        )
        self.proxy.new_network_interface.assert_called_once_with(
            "new-system-uid", token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["name"], "fsp.orthos2.test-bmc", token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["interface_type"], "bmc", token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["mac_address"], self.bmc.mac, token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["dns", "name"], "fsp.orthos2.test", token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["ipv4", "address"], "192.0.2.77", token
        )
        modified = [
            call.args[1] for call in self.proxy.modify_network_interface.mock_calls
        ]
        self.assertNotIn(["static"], modified)
        self.proxy.save_network_interface.assert_called_once_with(
            "new-intf-uid", True, True, "new", token
        )
        self.proxy.save_system.assert_called_once_with(
            "new-system-uid", True, True, "new", token
        )

    def test_deploy_shared_bmc_updates_existing_dedicated_system(self) -> None:
        # Arrange
        self._add_system("fsp.orthos2.test", "Shared BMC managed by Orthos 2")

        # Act
        self.server.deploy_shared_bmc(self.bmc)

        # Assert
        self.proxy.new_system.assert_not_called()
        self.proxy.modify_system.assert_any_call(
            "uid-fsp.orthos2.test", ["image"], "image-uid", self.server._token
        )
        self.proxy.save_system.assert_called_once_with(
            "uid-fsp.orthos2.test", True, True, "bypass", self.server._token
        )

    def test_deploy_shared_bmc_refuses_foreign_system(self) -> None:
        """
        A system with the name of the BMC that Orthos 2 didn't create is never overwritten.
        """
        # Arrange
        self._add_system("fsp.orthos2.test", "added by hand")

        # Act
        with mock.patch("orthos2.utils.cobbler.logger") as mock_logger:
            self.server.deploy_shared_bmc(self.bmc)

        # Assert
        mock_logger.error.assert_called_once()
        self.proxy.modify_system.assert_not_called()
        self.proxy.save_system.assert_not_called()

    def test_deploy_shared_bmc_without_placeholder_logs_error(self) -> None:
        # Arrange
        ServerConfig.objects.filter(key="cobbler.bmc.placeholder.image").update(
            value=""
        )

        # Act
        with mock.patch("orthos2.utils.cobbler.logger") as mock_logger:
            self.server.deploy_shared_bmc(self.bmc)

        # Assert
        mock_logger.error.assert_called_once()
        self.proxy.new_system.assert_not_called()
        self.proxy.save_system.assert_not_called()

    def test_deploy_shared_bmc_missing_image_logs_error(self) -> None:
        # Arrange
        self.proxy.get_image_handle.return_value = "~"

        # Act
        with mock.patch("orthos2.utils.cobbler.logger") as mock_logger:
            self.server.deploy_shared_bmc(self.bmc)

        # Assert
        mock_logger.error.assert_called_once()
        self.proxy.new_system.assert_not_called()
        self.proxy.save_system.assert_not_called()

    def test_reconcile_order_one_to_two_users(self) -> None:
        """
        The BMC interface of the former single user is removed before the dedicated system is created.
        """
        # Arrange
        self._add_system("cobbler.orthos2.test")
        self._add_system("testsys.orthos2.test")
        self.interfaces["uid-testsys.orthos2.test"] = [
            {
                "uid": "old-bmc-intf",
                "name": "testsys.orthos2.test-bmc",
                "interface_type": "bmc",
                "mac_address": self.bmc.mac.lower(),
            }
        ]

        # Act
        with self._deploy_by_add_bmc():
            names = self.server.reconcile_shared_bmcs([self.machine_a, self.machine_b])

        # Assert
        self.assertEqual(names, ["fsp.orthos2.test"])
        calls = self._call_names()
        self.proxy.remove_network_interface.assert_called_once_with(
            "old-bmc-intf", self.server._token
        )
        self.proxy.remove_system.assert_not_called()
        self.assertLess(
            calls.index("remove_network_interface"), calls.index("new_system")
        )

    def test_reconcile_order_two_to_one_user(self) -> None:
        """
        The dedicated system is removed before the BMC interface is added to the remaining user.
        """
        # Arrange
        Machine.objects.filter(pk=self.machine_a.pk).update(active=False)
        self._add_system("testsys.orthos2.test")
        self._add_system("fsp.orthos2.test", "Shared BMC managed by Orthos 2")

        # Act
        with self._deploy_by_add_bmc():
            names = self.server.reconcile_shared_bmcs([self.machine_b])

        # Assert
        self.assertEqual(names, [])
        calls = self._call_names()
        self.proxy.remove_system.assert_called_once_with(
            "uid-fsp.orthos2.test", self.server._token, True
        )
        self.proxy.new_system.assert_not_called()
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["name"], "testsys.orthos2.test-bmc", self.server._token
        )
        self.assertLess(
            calls.index("remove_system"), calls.index("new_network_interface")
        )

    def test_reconcile_own_bmc_turns_shared_bmc_back_into_interface(self) -> None:
        """
        A machine with own BMC stops using the enclosure BMC, so a BMC with two users drops to one user.
        """
        # Arrange
        own = BMC.objects.create(
            machine=self.machine_a,
            fqdn="cobbler-sp.orthos2.test",
            mac="AA:BB:CC:DD:00:01",
            fence_agent=self.bmc.fence_agent,
        )
        self._add_system("cobbler.orthos2.test")
        self._add_system("testsys.orthos2.test")
        self._add_system("fsp.orthos2.test", "Shared BMC managed by Orthos 2")
        self.proxy.new_network_interface.side_effect = ["own-intf", "enclosure-intf"]

        # Act
        with self._deploy_by_add_bmc():
            names = self.server.reconcile_shared_bmcs([self.machine_a, self.machine_b])

        # Assert
        token = self.server._token
        self.assertEqual(names, [])
        self.proxy.remove_system.assert_called_once_with(
            "uid-fsp.orthos2.test", token, True
        )
        self.proxy.modify_network_interface.assert_any_call(
            "own-intf", ["mac_address"], own.mac, token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "enclosure-intf", ["name"], "testsys.orthos2.test-bmc", token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "enclosure-intf", ["mac_address"], self.bmc.mac, token
        )
        calls = self._call_names()
        self.assertLess(
            calls.index("remove_system"), calls.index("new_network_interface")
        )

    def test_reconcile_strips_enclosure_bmc_from_inactive_machine(self) -> None:
        """
        A deactivated former single user releases the MAC address before the new single user gets the interface.
        """
        # Arrange
        Machine.objects.filter(pk=self.machine_b.pk).update(active=False)
        self._add_system("cobbler.orthos2.test")
        self._add_system("testsys.orthos2.test")
        self.interfaces["uid-testsys.orthos2.test"] = [
            {
                "uid": "old-bmc-intf",
                "name": "testsys.orthos2.test-bmc",
                "interface_type": "bmc",
                "mac_address": self.bmc.mac.lower(),
            }
        ]

        # Act
        with self._deploy_by_add_bmc():
            names = self.server.reconcile_shared_bmcs([self.machine_a])

        # Assert
        self.assertEqual(names, [])
        self.proxy.remove_network_interface.assert_called_once_with(
            "old-bmc-intf", self.server._token
        )
        self.proxy.modify_network_interface.assert_any_call(
            "new-intf-uid", ["name"], "cobbler.orthos2.test-bmc", self.server._token
        )
        calls = self._call_names()
        self.assertLess(
            calls.index("remove_network_interface"),
            calls.index("new_network_interface"),
        )

    def test_reconcile_keeps_interfaces_of_inactive_machine_with_own_bmc(
        self,
    ) -> None:
        # Arrange
        BMC.objects.create(
            machine=self.machine_b,
            fqdn="testsys-sp.orthos2.test",
            mac="AA:BB:CC:DD:00:02",
            fence_agent=self.bmc.fence_agent,
        )
        Machine.objects.filter(pk=self.machine_b.pk).update(active=False)
        self._add_system("testsys.orthos2.test")
        self.interfaces["uid-testsys.orthos2.test"] = [
            {
                "uid": "own-bmc-intf",
                "name": "testsys.orthos2.test-bmc",
                "interface_type": "bmc",
                "mac_address": "aa:bb:cc:dd:00:02",
            }
        ]

        # Act
        self.server.reconcile_shared_bmcs([])

        # Assert
        self.proxy.remove_network_interface.assert_not_called()

    def test_remove_unwanted_shared_bmc_systems(self) -> None:
        # Arrange
        Machine.objects.filter(pk=self.machine_b.pk).update(active=False)
        self._add_system("fsp.orthos2.test", "Shared BMC managed by Orthos 2")

        # Act
        removed = self.server.remove_unwanted_shared_bmc_systems()

        # Assert
        self.assertEqual(removed, ["fsp.orthos2.test"])
        self.proxy.remove_system.assert_called_once_with(
            "uid-fsp.orthos2.test", self.server._token, True
        )

    def test_reconcile_removes_marked_systems_not_wanted(self) -> None:
        # Arrange
        self._add_system("fsp.orthos2.test", "Shared BMC managed by Orthos 2")
        self._add_system("old-fsp.orthos2.test", "Shared BMC managed by Orthos 2")
        self._add_system("testsys.orthos2.test")

        # Act
        names = self.server.reconcile_shared_bmcs([])

        # Assert
        self.assertEqual(names, ["fsp.orthos2.test"])
        self.proxy.find_system.assert_called_once_with(
            {"comment": "Shared BMC managed by Orthos 2"},
            True,
            False,
            self.server._token,
        )
        self.proxy.remove_system.assert_called_once_with(
            "uid-old-fsp.orthos2.test", self.server._token, True
        )

    def test_reconcile_only_removes_systems_with_the_exact_marker(self) -> None:
        # Arrange
        self.proxy.find_system.side_effect = None
        self.proxy.find_system.return_value = [
            {
                "name": "manual.orthos2.test",
                "uid": "uid-manual.orthos2.test",
                "comment": "Shared BMC managed by Orthos 2 (by hand)",
            }
        ]

        # Act
        self.server.reconcile_shared_bmcs([])

        # Assert
        self.proxy.remove_system.assert_not_called()

    def test_reconcile_continues_after_shared_bmc_fault(self) -> None:
        # Arrange
        second = BMC.objects.create(
            enclosure=self.bmc.enclosure,
            fqdn="fsp2.orthos2.test",
            mac="AA:BB:CC:EE:00:02",
            fence_agent=self.bmc.fence_agent,
        )

        # Act
        with mock.patch.object(
            self.server,
            "deploy_shared_bmc",
            side_effect=[xmlrpc.client.Fault(1, "duplicate MAC"), None],
        ) as mock_deploy:
            names = self.server.reconcile_shared_bmcs([])

        # Assert
        self.assertEqual(
            [call.args[0] for call in mock_deploy.mock_calls], [self.bmc, second]
        )
        self.assertEqual(names, ["fsp.orthos2.test", "fsp2.orthos2.test"])

    def test_reconcile_continues_after_machine_error(self) -> None:
        """
        A machine that can't be written must not keep the other machines and the shared BMCs from being written.
        """
        # Act
        with (
            mock.patch.object(
                self.server,
                "update_or_add",
                side_effect=[ValueError("No default profile"), None],
            ) as mock_update,
            mock.patch.object(self.server, "deploy_shared_bmc") as mock_deploy,
            mock.patch("orthos2.utils.cobbler.logger") as mock_logger,
        ):
            names = self.server.reconcile_shared_bmcs([self.machine_a, self.machine_b])

        # Assert
        self.assertEqual(
            [call.args[0] for call in mock_update.mock_calls],
            [self.machine_a, self.machine_b],
        )
        mock_deploy.assert_called_once_with(self.bmc)
        self.assertEqual(names, ["fsp.orthos2.test"])
        self.assertIn(self.machine_a.fqdn, mock_logger.exception.call_args.args)

    def test_reconcile_continues_after_shared_bmc_error(self) -> None:
        # Arrange
        second = BMC.objects.create(
            enclosure=self.bmc.enclosure,
            fqdn="fsp2.orthos2.test",
            mac="AA:BB:CC:EE:00:02",
            fence_agent=self.bmc.fence_agent,
        )

        # Act
        with (
            mock.patch.object(
                self.server,
                "deploy_shared_bmc",
                side_effect=[cobbler.CobblerException("no image"), None],
            ) as mock_deploy,
            mock.patch("orthos2.utils.cobbler.logger") as mock_logger,
        ):
            names = self.server.reconcile_shared_bmcs([])

        # Assert
        self.assertEqual(
            [call.args[0] for call in mock_deploy.mock_calls], [self.bmc, second]
        )
        self.assertEqual(names, ["fsp.orthos2.test", "fsp2.orthos2.test"])
        self.assertIn(self.bmc.fqdn, mock_logger.exception.call_args.args)

    def test_deploy_machines_skips_machine_of_other_cobbler_server(self) -> None:
        # Arrange
        other = mock.MagicMock(fqdn="other.orthos2.test")
        other.fqdn_domain.cobbler_server_id = self.machine_b.pk

        # Act
        with (
            mock.patch.object(self.server, "update_or_add") as mock_update,
            mock.patch("orthos2.utils.cobbler.logger") as mock_logger,
        ):
            self.server.deploy_machines([other])

        # Assert
        mock_update.assert_not_called()
        message = mock_logger.warning.call_args.args[0]
        self.assertIn("Cobbler server", message)
        self.assertNotIn("domain", message)
        self.assertIn(self.machine_a.fqdn, mock_logger.warning.call_args.args)
