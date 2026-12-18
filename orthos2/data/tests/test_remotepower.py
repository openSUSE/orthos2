from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase

from orthos2.data.models import (
    BMC,
    Domain,
    Enclosure,
    Machine,
    RemotePower,
    RemotePowerDevice,
    RemotePowerType,
    ServerConfig,
    System,
)


class RemotePowerSaveTests(TestCase):
    """
    RemotePower.save() dispatches on the fence agent's "device" value to
    decide which fields to populate/validate. This must actually match the
    real choices of RemotePowerType.device ("bmc", "rpowerdevice",
    "hypervisor") - a stale/misspelled literal here means an entire class of
    RemotePower never saves successfully.
    """

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def setUp(self) -> None:
        domain = Domain.objects.get(name="example.our-org.tld")
        self.fence_agent = RemotePowerType.objects.create(
            name="test-pdu", device="rpowerdevice"
        )
        self.remote_power_device = RemotePowerDevice.objects.create(
            fqdn="pdu.example.our-org.tld",
            mac="AA:BB:CC:DD:EE:F0",
            fence_agent=self.fence_agent,
            domain=domain,
            architecture_id=1,
        )
        self.machine = Machine.objects.get(fqdn="test.testing.suse.de")

    def test_save_with_remote_power_device_backed_fence_agent(self) -> None:
        """
        Regression test: RemotePower.save() used to compare the fence agent's
        device against "rpower_device" (an underscore-containing value that
        no longer matches RemotePowerType.device's actual "rpowerdevice"
        choice), so this branch was silently unreachable and fell through to
        a final "else" that itself crashed with a TypeError.
        """
        remote_power = RemotePower(
            machine=self.machine, remote_power_device=self.remote_power_device
        )

        remote_power.save()

        remote_power.refresh_from_db()
        self.assertEqual(remote_power.fence_agent, self.fence_agent)


class RemotePowerPerformTests(TestCase):
    """
    Cobbler's background power task never fails itself; it only logs
    "failed to execute power task on ..." to the event log. on/off/reboot
    must therefore inspect the log instead of reporting success blindly.
    """

    FAILED_LOG = "failed to execute power task on system-uid, exception: boom"

    def test_power_actions_raise_on_failed_task(self) -> None:
        remote_power = RemotePower()
        for method, action in (
            (remote_power.power_on, "on"),
            (remote_power.power_off, "off"),
            (remote_power.reboot, "reboot"),
        ):
            with self.subTest(action=action):
                with mock.patch.object(
                    remote_power, "_perform", return_value=self.FAILED_LOG
                ):
                    with self.assertRaises(RuntimeError) as ctx:
                        method()
                # The backend event log must not leak into the user-facing message.
                self.assertNotIn("boom", str(ctx.exception))
                self.assertNotIn("system-uid", str(ctx.exception))

    def test_power_actions_succeed_on_clean_log(self) -> None:
        remote_power = RemotePower()
        with mock.patch.object(
            remote_power, "_perform", return_value="task started"
        ) as mock_perform:
            remote_power.power_on()
            remote_power.power_off()
            remote_power.reboot()
        self.assertEqual(
            [c.args[0] for c in mock_perform.call_args_list], ["on", "off", "reboot"]
        )

    def test_get_status_unknown_on_failed_task(self) -> None:
        remote_power = RemotePower()
        with mock.patch.object(remote_power, "_perform", return_value=self.FAILED_LOG):
            self.assertEqual(remote_power.get_status(), RemotePower.Status.UNKNOWN)


class RemotePowerGetCredentialsTests(TestCase):
    """
    Tests for resolving the fence agent login with get_credentials().

    Some BMCs (e.g. the IPMI of IBM Power ASMI) only use a password, so a BMC with a password but no username must not
    pick up the global default username.
    """

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def setUp(self) -> None:
        self.fence_agent = RemotePowerType.objects.create(
            name="test-ipmi", device="bmc"
        )
        self.machine = Machine.objects.get(fqdn="test.testing.suse.de")
        self.bmc = BMC(
            machine=self.machine,
            fqdn="test-bmc.testing.suse.de",
            mac="AA:BB:CC:DD:EE:F1",
            fence_agent=self.fence_agent,
        )
        self.remote_power = RemotePower(
            machine=self.machine, fence_agent=self.fence_agent
        )
        # The BMC stays unsaved, so each test can change its credentials in memory.
        patcher = mock.patch.object(
            Machine, "own_bmc", new_callable=mock.PropertyMock, return_value=self.bmc
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _set_defaults(self, username: str, password: str) -> None:
        ServerConfig.objects.update_or_create(
            key="remotepower.default.username", defaults={"value": username}
        )
        ServerConfig.objects.update_or_create(
            key="remotepower.default.password", defaults={"value": password}
        )

    def test_bmc_full_credentials(self) -> None:
        # Arrange
        self._set_defaults("default-user", "default-password")
        self.bmc.username = "admin"
        self.bmc.password = "secret"

        # Act
        result = self.remote_power.get_credentials()

        # Assert
        self.assertEqual(result, ("admin", "secret"))

    def test_bmc_password_only_has_no_username(self) -> None:
        # Arrange
        self._set_defaults("default-user", "default-password")
        self.bmc.username = ""
        self.bmc.password = "secret"

        # Act
        result = self.remote_power.get_credentials()

        # Assert
        self.assertEqual(result, ("", "secret"))

    def test_bmc_password_only_without_default_username(self) -> None:
        # Arrange
        self._set_defaults("", "")
        self.bmc.username = ""
        self.bmc.password = "secret"

        # Act
        result = self.remote_power.get_credentials()

        # Assert
        self.assertEqual(result, ("", "secret"))

    def test_bmc_without_credentials_uses_defaults(self) -> None:
        # Arrange
        self._set_defaults("default-user", "default-password")
        self.bmc.username = ""
        self.bmc.password = ""

        # Act
        result = self.remote_power.get_credentials()

        # Assert
        self.assertEqual(result, ("default-user", "default-password"))

    def test_bmc_without_credentials_and_defaults_raises(self) -> None:
        # Arrange
        self._set_defaults("", "")
        self.bmc.username = ""
        self.bmc.password = ""

        # Act & Assert
        with self.assertRaisesMessage(ValueError, "Username not available"):
            self.remote_power.get_credentials()

    def test_remote_power_device_without_username_uses_default(self) -> None:
        # Arrange
        self._set_defaults("default-user", "default-password")
        rpower_agent = RemotePowerType.objects.create(
            name="test-pdu", device="rpowerdevice"
        )
        device = RemotePowerDevice(
            fqdn="pdu.example.our-org.tld",
            mac="AA:BB:CC:DD:EE:F0",
            fence_agent=rpower_agent,
            username="",
            password="secret",
        )
        remote_power = RemotePower(
            machine=self.machine,
            fence_agent=rpower_agent,
            remote_power_device=device,
        )

        # Act
        result = remote_power.get_credentials()

        # Assert
        self.assertEqual(result, ("default-user", "secret"))


class RemotePowerEnclosureBMCTests(TestCase):
    """
    Power control never uses a BMC of the enclosure.
    """

    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def setUp(self) -> None:
        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        self.machine = Machine.objects.get(fqdn="cobbler.orthos2.test")
        self.machine.bmcs.all().delete()
        RemotePower.objects.all().delete()
        BMC.objects.create(
            enclosure=Enclosure.objects.get(name="test"),
            fqdn="fsp-01.orthos2.test",
            mac="AA:BB:CC:EE:00:01",
            fence_agent=self.fence_agent,
        )
        self.remote_power = RemotePower(
            machine=self.machine, fence_agent=self.fence_agent
        )

    def test_remotepower_bmc_fence_rejects_enclosure_bmc(self) -> None:
        with self.assertRaises(ValidationError) as context:
            self.remote_power.clean()

        self.assertEqual(
            context.exception.messages,
            [
                "Remote power needs a BMC of the machine itself; enclosure BMCs can't be used."
            ],
        )

    def test_get_credentials_ignores_enclosure_bmc(self) -> None:
        with self.assertRaisesMessage(ValueError, "No BMC set for this machine"):
            self.remote_power.get_credentials()

    def test_get_power_address_ignores_enclosure_bmc(self) -> None:
        with self.assertRaisesMessage(ValueError, "No BMC set for this machine"):
            self.remote_power.get_power_address()
