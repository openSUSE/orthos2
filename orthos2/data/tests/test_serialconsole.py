from django.test import TestCase

from orthos2.data.models import BMC, Machine, SerialConsole, ServerConfig
from orthos2.data.models.serialconsole import resolve_ipmi_credentials, screenrc_quote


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


class ScreenrcQuoteTests(TestCase):
    """
    Tests for quoting values for a screenrc command line.

    The expected values were checked against screen 5.0.2: inside single quotes, screen takes every character literally.
    """

    def test_safe_value_unchanged(self) -> None:
        self.assertEqual(
            screenrc_quote("Admin_1@bmc.example-2:x=y,%+/"),
            "Admin_1@bmc.example-2:x=y,%+/",
        )

    def test_empty_value(self) -> None:
        self.assertEqual(screenrc_quote(""), "''")

    def test_special_characters_single_quoted(self) -> None:
        self.assertEqual(screenrc_quote('a&b c"$x\\y^#<>'), "'a&b c\"$x\\y^#<>'")

    def test_single_quote(self) -> None:
        self.assertEqual(screenrc_quote("a'b"), "'a'\\''b'")

    def test_line_breaks_rejected(self) -> None:
        for value in ("a\nb", "a\rb", "a\x00b"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    screenrc_quote(value)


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

    def test_password_special_characters_rendered_verbatim(self) -> None:
        # Act
        record = self._render("admin", "a&b c'd\"$x<y>")

        # Assert
        self.assertIn("-U admin -P 'a&b c'\\''d\"$x<y>' sol activate", record)

    def test_username_special_characters_quoted(self) -> None:
        # Act
        record = self._render("ad min", "secret")

        # Assert
        self.assertIn("-U 'ad min' -P secret sol activate", record)

    def test_password_with_template_syntax_rendered_verbatim(self) -> None:
        # Act
        record = self._render("admin", "{{ x }}{% if %}{#")

        # Assert
        self.assertIn("-P '{{ x }}{% if %}{#' sol activate", record)

    def test_command_field_is_rendered_as_template(self) -> None:
        # Arrange
        BMC.objects.filter(pk=1).update(username="admin", password="a b")
        machine = Machine.objects.get(pk=2)
        machine.serialconsole.stype.command = "{{ command }}"
        machine.serialconsole.stype.save()
        SerialConsole.objects.filter(pk=machine.serialconsole.pk).update(
            command="ipmitool -U {{ ipmi.user }} -P {{ ipmi.password }} sol activate"
        )
        machine = Machine.objects.get(pk=2)

        # Act
        record = str(machine.serialconsole.get_command_record())

        # Assert
        self.assertIn("-L ipmitool -U admin -P 'a b' sol activate", record)
