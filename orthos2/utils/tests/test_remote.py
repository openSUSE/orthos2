import os
import tempfile
from typing import Tuple
from unittest import mock

from django.test import TestCase

from orthos2.data.models import ServerConfig
from orthos2.utils.remote import identity_files, scp_execute, ssh_execute

OK: Tuple[str, str, int] = ("", "", 0)


class RemoteExecuteTest(TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _set(self, key: str, value: str) -> None:
        ServerConfig.objects.update_or_create(key=key, defaults={"value": value})

    def _key_file(self, name: str) -> str:
        path = os.path.join(self._tmp.name, name)
        with open(path, "w") as f:
            f.write("key")
        return path

    def test_ssh_execute_uses_configured_user(self) -> None:
        # Arrange
        self._set("ssh.remote.user", "svc")
        self._set("ssh.keys.paths", "/nonexistent/key")

        # Act
        with mock.patch("orthos2.utils.remote.execute", return_value=OK) as execute:
            ssh_execute("exit", "host.example.org")

        # Assert
        assert " svc@host.example.org " in execute.call_args[0][0]

    def test_ssh_execute_passes_existing_key_files_only(self) -> None:
        # Arrange
        existing = self._key_file("id_a")
        missing = os.path.join(self._tmp.name, "missing")
        self._set("ssh.keys.paths", "{}, {}".format(existing, missing))
        self._set("ssh.use.systemuser", "bool:false")

        # Act
        with mock.patch("orthos2.utils.remote.execute", return_value=OK) as execute:
            ssh_execute("exit", "host")

        # Assert
        command = execute.call_args[0][0]
        assert "-i {} ".format(existing) in command
        assert missing not in command

    def test_ssh_execute_quotes_key_path(self) -> None:
        # Arrange
        existing = self._key_file("id with space; touch x")
        self._set("ssh.keys.paths", existing)
        self._set("ssh.use.systemuser", "bool:false")

        # Act
        with mock.patch("orthos2.utils.remote.execute", return_value=OK) as execute:
            ssh_execute("exit", "host")

        # Assert
        assert "-i '{}' ".format(existing) in execute.call_args[0][0]

    def test_ssh_execute_no_keys_with_systemuser(self) -> None:
        # Arrange
        self._set("ssh.keys.paths", self._key_file("id_a"))
        self._set("ssh.use.systemuser", "bool:true")

        # Act
        with mock.patch("orthos2.utils.remote.execute", return_value=OK) as execute:
            ssh_execute("exit", "host")

        # Assert
        assert "-i " not in execute.call_args[0][0]

    def test_ssh_execute_default_command_unchanged(self) -> None:
        # Arrange
        self._set("ssh.keys.paths", "/nonexistent/key")
        ServerConfig.objects.filter(key="ssh.remote.user").delete()

        # Act
        with mock.patch("orthos2.utils.remote.execute", return_value=OK) as execute:
            ssh_execute("echo 'x'", "host.example.org")

        # Assert
        assert execute.call_args[0][0] == (
            "ssh -o UserKnownHostsFile=/dev/null -o StrictHostKeyChecking=no "
            "-o ConnectTimeout=5 root@host.example.org 'echo '\\''x'\\'''"
        )

    def test_scp_execute_uses_configured_user_and_keys(self) -> None:
        # Arrange
        key = self._key_file("id_a")
        self._set("ssh.remote.user", "svc")
        self._set("ssh.keys.paths", key)
        self._set("ssh.use.systemuser", "bool:false")

        # Act
        with mock.patch("orthos2.utils.remote.execute", return_value=OK) as execute:
            result = scp_execute("/tmp/src", "host:/tmp/dst")

        # Assert
        assert result == 0
        assert execute.call_args[0][0] == (
            "scp -o UserKnownHostsFile=/dev/null -o StrictHostKeyChecking=no "
            "-o ConnectTimeout=5 -i {} /tmp/src svc@host:/tmp/dst".format(key)
        )

    def test_identity_files_logs_missing_key_at_debug(self) -> None:
        # Arrange
        missing = os.path.join(self._tmp.name, "missing")
        self._set("ssh.keys.paths", missing)
        self._set("ssh.use.systemuser", "bool:false")

        # Act
        with mock.patch("orthos2.utils.remote.logger") as logger:
            result = identity_files()

        # Assert
        assert result == []
        assert missing in logger.debug.call_args[0]
