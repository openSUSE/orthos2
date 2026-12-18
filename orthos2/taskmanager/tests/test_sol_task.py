from unittest import mock

from django.test import TestCase

from orthos2.data.models import (
    BMC,
    Enclosure,
    Machine,
    RemotePowerType,
    ServerConfig,
    System,
)
from orthos2.taskmanager.tasks.sol import DeactivateSerialOverLan


class DeactivateSerialOverLanTaskTest(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    @mock.patch("orthos2.taskmanager.tasks.sol.SSH")
    def test_execute_runs_ipmitool_via_cscreen_server(
        self, mocked_ssh: mock.MagicMock
    ) -> None:
        """Task should execute SOL deactivation over SSH on the cscreen server."""
        machine = Machine.objects.get(pk=2)
        machine.fqdn_domain.__class__.objects.filter(pk=machine.fqdn_domain.pk).update(
            cscreen_server=machine
        )

        mocked_conn = mocked_ssh.return_value
        mocked_conn.execute.return_value = (["ok"], [], 0)

        task = DeactivateSerialOverLan(machine.pk)
        task.execute()

        mocked_ssh.assert_called_once_with(machine.fqdn)
        mocked_conn.connect.assert_called_once_with(user="_cscreen")
        mocked_conn.execute.assert_called_once()

        called_args = mocked_conn.execute.call_args.args
        called_kwargs = mocked_conn.execute.call_args.kwargs

        self.assertIn("/usr/bin/ipmitool", called_args[0])
        self.assertIn("-E", called_args[0])
        self.assertEqual(called_kwargs["timeout"], 30.0)
        self.assertEqual(called_kwargs["environment"]["IPMI_PASSWORD"], "root")
        mocked_conn.close.assert_called_once()

    @mock.patch("orthos2.taskmanager.tasks.sol.SSH")
    def test_execute_skips_when_no_cscreen_server(
        self, mocked_ssh: mock.MagicMock
    ) -> None:
        """Task should not attempt SSH when no serial console server is configured."""
        machine = Machine.objects.get(pk=2)
        machine.fqdn_domain.__class__.objects.filter(pk=machine.fqdn_domain.pk).update(
            cscreen_server=None
        )

        task = DeactivateSerialOverLan(machine.pk)
        task.execute()

        mocked_ssh.assert_not_called()

    @mock.patch("orthos2.taskmanager.tasks.sol.SSH")
    def test_execute_password_only_bmc_omits_username(
        self, mocked_ssh: mock.MagicMock
    ) -> None:
        """
        A BMC that only uses a password logs in without -U instead of the default user.
        """
        # Arrange
        machine = Machine.objects.get(pk=2)
        machine.fqdn_domain.__class__.objects.filter(pk=machine.fqdn_domain.pk).update(
            cscreen_server=machine
        )
        BMC.objects.filter(machine=machine).update(username="", password="secret")
        ServerConfig.objects.update_or_create(
            key="serialconsole.ipmi.username", defaults={"value": "default-user"}
        )
        mocked_conn = mocked_ssh.return_value
        mocked_conn.execute.return_value = (["ok"], [], 0)

        # Act
        DeactivateSerialOverLan(machine.pk).execute()

        # Assert
        mocked_conn.execute.assert_called_once()
        command = mocked_conn.execute.call_args.args[0]
        self.assertNotIn("-U", command.split())
        self.assertNotIn("default-user", command)
        self.assertTrue(command.endswith("-E sol deactivate"))
        environment = mocked_conn.execute.call_args.kwargs["environment"]
        self.assertEqual(environment["IPMI_PASSWORD"], "secret")

    @mock.patch("orthos2.taskmanager.tasks.sol.SSH")
    def test_execute_bmc_without_credentials_uses_defaults(
        self, mocked_ssh: mock.MagicMock
    ) -> None:
        """
        A BMC without any credentials uses the serialconsole.ipmi.* defaults.
        """
        # Arrange
        machine = Machine.objects.get(pk=2)
        machine.fqdn_domain.__class__.objects.filter(pk=machine.fqdn_domain.pk).update(
            cscreen_server=machine
        )
        BMC.objects.filter(machine=machine).update(username="", password="")
        ServerConfig.objects.update_or_create(
            key="serialconsole.ipmi.username", defaults={"value": "default-user"}
        )
        ServerConfig.objects.update_or_create(
            key="serialconsole.ipmi.password", defaults={"value": "default-password"}
        )
        mocked_conn = mocked_ssh.return_value
        mocked_conn.execute.return_value = (["ok"], [], 0)

        # Act
        DeactivateSerialOverLan(machine.pk).execute()

        # Assert
        command = mocked_conn.execute.call_args.args[0]
        self.assertIn("-U default-user -E sol deactivate", command)
        environment = mocked_conn.execute.call_args.kwargs["environment"]
        self.assertEqual(environment["IPMI_PASSWORD"], "default-password")


class DeactivateSerialOverLanEnclosureBMCTest(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    @mock.patch("orthos2.taskmanager.tasks.sol.SSH")
    def test_sol_deactivate_skips_enclosure_bmc(
        self, mocked_ssh: mock.MagicMock
    ) -> None:
        """
        Task must not deactivate SOL on a BMC of the enclosure.
        """
        # Arrange
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        machine = Machine.objects.get(pk=2)
        machine.fqdn_domain.__class__.objects.filter(pk=machine.fqdn_domain.pk).update(
            cscreen_server=machine
        )
        machine.bmcs.all().delete()
        BMC.objects.create(
            enclosure=Enclosure.objects.get(name="test"),
            fqdn="fsp-01.orthos2.test",
            mac="AA:BB:CC:EE:00:01",
            fence_agent=RemotePowerType.objects.get(name="ipmilanplus"),
        )

        # Act
        DeactivateSerialOverLan(machine.pk).execute()

        # Assert
        mocked_ssh.assert_not_called()
