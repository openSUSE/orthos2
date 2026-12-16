from unittest import mock

import paramiko
from django.test import TestCase

from orthos2.data.models import ServerConfig
from orthos2.utils.ssh import SSH


class ParamikoUserTest(TestCase):
    def setUp(self) -> None:
        ServerConfig.objects.update_or_create(
            key="ssh.remote.user", defaults={"value": "svc"}
        )
        ServerConfig.objects.update_or_create(
            key="ssh.use.systemuser", defaults={"value": "bool:false"}
        )

    def test_paramiko_connect_uses_configured_user(self) -> None:
        # Arrange
        ssh = SSH("host.example.org")

        # Act
        with mock.patch.object(paramiko.SSHClient, "connect") as connect:
            ssh.connect()

        # Assert
        assert connect.call_args.kwargs["username"] == "svc"

    def test_paramiko_connect_explicit_user_wins(self) -> None:
        # Arrange
        ssh = SSH("host.example.org")

        # Act
        with mock.patch.object(paramiko.SSHClient, "connect") as connect:
            ssh.connect(user="_cscreen")

        # Assert
        assert connect.call_args.kwargs["username"] == "_cscreen"

    def test_paramiko_reconnect_keeps_user(self) -> None:
        # Arrange
        ssh = SSH("host.example.org")
        stdout = mock.Mock()
        stdout.channel.recv_exit_status.return_value = 0
        stdout.readlines.return_value = []
        stderr = mock.Mock()
        stderr.readlines.return_value = []

        # Act
        with mock.patch.object(paramiko.SSHClient, "connect") as connect:
            ssh.connect(user="_cscreen")
            with mock.patch.object(
                paramiko.SSHClient,
                "exec_command",
                side_effect=[OSError("dropped"), (None, stdout, stderr)],
            ):
                ssh.execute("true")

        # Assert
        assert connect.call_count == 2
        assert connect.call_args.kwargs["username"] == "_cscreen"
