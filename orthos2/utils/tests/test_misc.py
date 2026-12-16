import datetime
import logging
import os
import subprocess
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from orthos2.data.models.architecture import Architecture
from orthos2.data.models.bmc import BMC
from orthos2.data.models.domain import Domain
from orthos2.data.models.machine import Machine
from orthos2.data.models.networkinterface import NetworkInterface
from orthos2.data.models.serverconfig import ServerConfig
from orthos2.data.models.system import System
from orthos2.utils.machinechecks import nmap_check, ping_check
from orthos2.utils.misc import (
    add_offset_to_date,
    execute,
    get_domain,
    get_hostname,
    has_valid_domain_ending,
    is_dns_resolvable,
    normalize_ascii,
    str_time_to_datetime,
    suggest_host_ip,
)

logging.disable(logging.CRITICAL)


class MiscMethodTests(TestCase):
    def test_get_domain(self) -> None:
        """get_domain() should return the domain for a given FQDN."""
        fqdn = "foo.orthos2.test"
        assert get_domain(fqdn) == "orthos2.test"

        fqdn = "foo.sub.orthos2.test"
        assert get_domain(fqdn) == "sub.orthos2.test"

        fqdn = "foo.deep.sub.orthos2.test"
        assert get_domain(fqdn) == "deep.sub.orthos2.test"

    def test_get_hostname(self) -> None:
        """get_hostname() should return the hostname for a given FQDN."""
        fqdn = "foo.orthos2.test"
        assert get_hostname(fqdn) == "foo"

        fqdn = "foo.sub.orthos2.test"
        assert get_hostname(fqdn) == "foo"

        fqdn = "foo.deep.sub.orthos2.test"
        assert get_hostname(fqdn) == "foo"

    @mock.patch("orthos2.utils.misc.socket.gethostbyname")
    def test_is_dns_resolvable(self, mocked_gethostbyname: mock.MagicMock) -> None:
        """is_dns_resolvable() should return True if a FQDN is resolvable, False otherwise."""
        import socket

        fqdn = "foo.orthos2.test"
        mocked_gethostbyname.return_value = "192.168.0.1"
        assert is_dns_resolvable(fqdn) is True

        mocked_gethostbyname.side_effect = socket.gaierror()
        assert is_dns_resolvable(fqdn) is False

    def test_has_valid_domain_ending(self) -> None:
        """
        has_valid_domain_ending() should return True if given FQDN has a valid domain ending,
        False otherwise.
        """
        assert has_valid_domain_ending("test.foo", "foo") is True
        assert has_valid_domain_ending("test.orthos2.test", "orthos2.test") is True
        assert has_valid_domain_ending("test.foo", ["foo"]) is True
        assert has_valid_domain_ending("test.foo", ["bar", "foo"]) is True

        assert has_valid_domain_ending("test.foo", []) is False
        assert has_valid_domain_ending("test.foo", ["bar"]) is False

    def test_str_time_to_datetime(self) -> None:
        """
        str_time_to_datetime() should return a valid datetime.datetime object, None otherwise.
        """
        from datetime import datetime

        assert str_time_to_datetime("") is None
        assert str_time_to_datetime("foo") is None
        assert str_time_to_datetime("12:34") == datetime(1900, 1, 1, 12, 34)


class MiscSuggestIpTests(TestCase):
    def setUp(self) -> None:
        ServerConfig(
            key="domain.validendings",
            value="orthos2.test, sub.orthos2.test, other.orthos2.test",
        ).save()

        self.domain = Domain(
            name="orthos2.test",
            ip_v4="192.168.178.0",
            ip_v6="fe80:0:0:1::",
            subnet_mask_v4=29,
            subnet_mask_v6=64,
            dynamic_range_v4_start="192.168.178.6",
            dynamic_range_v4_end="192.168.178.6",
            dynamic_range_v6_start="fe80:0:0:1::6",
            dynamic_range_v6_end="fe80:0:0:1:ffff:ffff:ffff:fffe",
        )
        self.domain.save()

        self.sys = System(name="Bare Metal")
        self.sys.save()

        self.arch = Architecture(name="foobar64")
        self.arch.save()

        self.machine = Machine(
            fqdn="test.orthos2.test", system=self.sys, architecture=self.arch
        )
        self.machine.save()

        for i in range(1, 5):
            NetworkInterface(
                ip_address_v4=f"192.168.178.{i}",
                ip_address_v6=f"fe80:0:0:1::{i}",
                mac_address=f"AA:BB:CC:DD:EE:F{i}",
                machine=self.machine,
            ).save()

    def test_suggest_host_ip_v4(self) -> None:
        """
        suggest_host_ip() should return a valid IP address.
        """
        # Act
        suggested_ip = suggest_host_ip(4, self.domain)
        # Assert
        self.assertEqual(suggested_ip, "192.168.178.5")

    def test_suggest_host_ip_full_network_v4(self) -> None:
        """
        suggest_host_ip() should return the localhost address if the network has no free host addresses.
        """
        # Arrange
        NetworkInterface(
            ip_address_v4="192.168.178.5",
            mac_address="AA:BB:CC:DD:EE:F5",
            machine=self.machine,
        ).save()
        # Act
        suggested_ip = suggest_host_ip(4, self.domain)
        # Assert
        self.assertEqual(suggested_ip, "127.0.0.1")

    def test_suggest_host_ip_v6(self) -> None:
        """
        suggest_host_ip() should return a valid IP address.
        """
        # Act
        suggested_ip = suggest_host_ip(6, self.domain)
        # Assert
        self.assertEqual(suggested_ip, "fe80:0:0:1::5")

    def test_suggest_host_ip_full_network_v6(self) -> None:
        """
        suggest_host_ip() should return the localhost address because everything is blocked by the dynamic range.
        """
        # Arrange
        NetworkInterface(
            ip_address_v6="fe80:0:0:1::5",
            mac_address="AA:BB:CC:DD:EE:F5",
            machine=self.machine,
        ).save()
        # Act
        suggested_ip = suggest_host_ip(6, self.domain)
        # Assert
        self.assertEqual(suggested_ip, "::1")

    def test_suggest_host_ip_v6_small_network_value(self) -> None:
        """
        netaddr.IPAddress() infers version 4 for any integer that fits in 32
        bits. A small-valued IPv6 network (e.g. "::1/64", as used by some test/
        dev domain fixtures) must still produce a valid IPv6 address, not a
        bogus dotted-decimal string like "0.0.0.2".
        """
        # Arrange
        small_domain = Domain(
            name="small.orthos2.test",
            ip_v4="192.168.179.0",
            ip_v6="::1",
            subnet_mask_v4=29,
            subnet_mask_v6=64,
            dynamic_range_v4_start="192.168.179.6",
            dynamic_range_v4_end="192.168.179.6",
            dynamic_range_v6_start="::1",
            dynamic_range_v6_end="::1",
        )
        small_domain.save()

        # Act
        suggested_ip = suggest_host_ip(6, small_domain)

        # Assert
        self.assertEqual(suggested_ip, "::2")


class ChecksMethodTests(TestCase):
    @mock.patch("orthos2.utils.misc.subprocess.Popen")
    def test_ping_check(self, mocked_popen: mock.MagicMock):
        """ping_check() should return True if a FQDN is pingable, False otherwise."""
        fqdn = "foo.orthos2.test"
        mocked_popen.return_value.returncode = 0
        assert ping_check(fqdn) is True

        mocked_popen.return_value.returncode = 1
        assert ping_check(fqdn) is False

    @mock.patch("orthos2.utils.machinechecks.socket.socket.connect")
    @mock.patch("orthos2.utils.machinechecks.ping_check")
    def test_nmap_check(
        self,
        mocked_ping_check: mock.MagicMock,
        mocked_connect: mock.MagicMock,
    ):
        """nmap_check() should return True if a host runs SSH, False otherwise."""
        import socket

        fqdn = "foo.orthos2.test"
        mocked_ping_check.return_value = False
        mocked_connect.return_value = True
        assert nmap_check(fqdn) is False

        mocked_ping_check.return_value = True
        mocked_connect.side_effect = socket.error
        assert nmap_check(fqdn) is False

        mocked_ping_check.return_value = True
        mocked_connect.return_value = socket.socket.connect

    #         assert nmap_check(fqdn) == True

    def test_execute(self) -> None:
        """execute() should return a tuple with the output and the exit status code."""
        result = execute("foobar -baz")
        assert result[0] == ""
        assert result[2] == 127

        result = execute("echo foo")
        assert result[0] == "foo\n"
        assert result[2] == 0

    def test_execute_gives_child_a_closed_blocking_stdin(self) -> None:
        """execute() must not let the child inherit the caller's stdin fd.

        Otherwise tools like ansible-playbook can fail with
        "Ansible requires blocking IO on stdin/stdout/stderr" when the
        taskmanager's own stdin is non-blocking/unusable.
        """
        with mock.patch("orthos2.utils.misc.subprocess.Popen") as mocked_popen:
            mocked_popen.return_value.communicate.return_value = (b"", b"")
            mocked_popen.return_value.returncode = 0

            execute("true")

            _, kwargs = mocked_popen.call_args
            assert kwargs["stdin"] == subprocess.DEVNULL

        # cat immediately hits EOF on a DEVNULL stdin instead of blocking for input.
        result = execute("cat")
        assert result[0] == ""
        assert result[2] == 0

    def test_execute_env_is_merged_into_environment(self) -> None:
        """execute() merges env into the child environment only."""
        result = execute("echo $FOO", env={"FOO": "bar"})
        assert result[0] == "bar\n"
        assert result[2] == 0
        assert "FOO" not in os.environ

    def test_execute_without_env_inherits_environment(self) -> None:
        """execute() without env keeps inheriting the caller's environment."""
        with mock.patch.dict(os.environ, {"ORTHOS_TEST_INHERIT": "yes"}):
            result = execute("echo $ORTHOS_TEST_INHERIT")
        assert result[0] == "yes\n"
        assert result[2] == 0

    def test_normalize_ascii(self) -> None:
        """
        normalize_ascii() should only return a string containing ascii characters with decimal
        codes between 1 and 127. All other codes are translated to space.
        """
        string = ""
        for i in range(1, 256):
            string += chr(i)

        self.assertEqual(len(string), 255)

        string = normalize_ascii(string)

        self.assertEqual(len(string), 255)

        for char in string:
            self.assertTrue(ord(char) > 0)
            self.assertTrue(ord(char) < 127)


class AddOffsetToDateTests(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/frontend/tests/user/fixtures/users.json",
    ]

    def test_offset_uses_today_not_import_day(self) -> None:
        """The default begin date must be evaluated on every call, not at import."""
        fake_today = datetime.date(2031, 3, 10)
        with mock.patch(
            "orthos2.utils.misc.timezone.localdate", return_value=fake_today
        ):
            self.assertEqual(add_offset_to_date(5), datetime.date(2031, 3, 15))
            self.assertEqual(add_offset_to_date(5, as_string=True), "2031-03-15")

    def test_offset_explicit_begin_unchanged(self) -> None:
        self.assertEqual(
            add_offset_to_date(25, begin=datetime.date(2017, 12, 24)),
            datetime.date(2018, 1, 18),
        )

    def test_vm_auto_reservation_not_in_past(self) -> None:
        """A 30 day auto reservation must end 30 days after the current day."""
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        machine = Machine.objects.get(fqdn="testsys.orthos2.test")
        BMC.objects.filter(machine=machine).delete()
        machine = Machine.objects.get(pk=machine.pk)
        user = User.objects.get(username="user")
        fake_today = timezone.localdate() + datetime.timedelta(days=60)

        with mock.patch(
            "orthos2.utils.misc.timezone.localdate", return_value=fake_today
        ):
            machine.reserve(
                reason="VM auto reservation",
                until=add_offset_to_date(30),  # type: ignore[arg-type]
                user=user,
            )

        machine.refresh_from_db()
        assert machine.reserved_until is not None
        reserved_until = timezone.localtime(machine.reserved_until).date()
        self.assertEqual(reserved_until, fake_today + datetime.timedelta(days=30))
        self.assertGreater(reserved_until, fake_today)
