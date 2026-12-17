from django.test import TestCase

from orthos2.data.models import BMC, Machine, ServerConfig
from orthos2.data.models.serialconsole import resolve_ipmi_credentials


class ResolveIPMICredentialsTests(TestCase):
    """
    Tests for the IPMI login of serial consoles.

    A BMC that only uses a password (e.g. the IPMI of IBM Power ASMI) must not pick up the default username.
    """

    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="serialconsole.ipmi.username", defaults={"value": "default-user"}
        )
        ServerConfig.objects.update_or_create(
            key="serialconsole.ipmi.password", defaults={"value": "default-password"}
        )

    def _set_bmc_credentials(self, username: str, password: str) -> BMC:
        BMC.objects.filter(pk=1).update(username=username, password=password)
        return BMC.objects.get(pk=1)

    def test_bmc_with_username_and_password(self) -> None:
        # Arrange
        bmc = self._set_bmc_credentials("admin", "secret")

        # Act
        result = resolve_ipmi_credentials(bmc)

        # Assert
        self.assertEqual(result, ("admin", "secret"))

    def test_password_only_bmc_has_empty_username(self) -> None:
        # Arrange
        bmc = self._set_bmc_credentials("", "secret")

        # Act
        result = resolve_ipmi_credentials(bmc)

        # Assert
        self.assertEqual(result, ("", "secret"))

    def test_bmc_without_credentials_uses_defaults(self) -> None:
        # Arrange
        bmc = self._set_bmc_credentials("", "")

        # Act
        result = resolve_ipmi_credentials(bmc)

        # Assert
        self.assertEqual(result, ("default-user", "default-password"))

    def test_no_bmc_uses_defaults(self) -> None:
        # Act
        result = resolve_ipmi_credentials(None)

        # Assert
        self.assertEqual(result, ("default-user", "default-password"))


class SerialConsoleCommandRecordTests(TestCase):
    """
    Tests for the cscreenrc record of an IPMI serial console.
    """

    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="serialconsole.ipmi.username", defaults={"value": "default-user"}
        )
        ServerConfig.objects.update_or_create(
            key="serialconsole.ipmi.password", defaults={"value": "default-password"}
        )

    def _render(self, username: str, password: str) -> str:
        BMC.objects.filter(pk=1).update(username=username, password=password)
        machine = Machine.objects.get(pk=2)
        return str(machine.serialconsole.get_command_record())

    def test_bmc_credentials_rendered(self) -> None:
        # Act
        record = self._render("admin", "secret")

        # Assert
        self.assertIn("-U admin -P secret sol activate", record)

    def test_password_only_bmc_renders_empty_username_argument(self) -> None:
        # Act
        record = self._render("", "secret")

        # Assert
        self.assertIn("-U '' -P secret sol activate", record)
        self.assertNotIn("default-user", record)

    def test_bmc_without_credentials_renders_defaults(self) -> None:
        # Act
        record = self._render("", "")

        # Assert
        self.assertIn("-U default-user -P default-password sol activate", record)
