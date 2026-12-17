from django.test import TestCase

from orthos2.data.models import ServerConfig


class RemoteUserTest(TestCase):
    def _set(self, key: str, value: str) -> None:
        ServerConfig.objects.update_or_create(key=key, defaults={"value": value})

    def test_remote_user_defaults_to_root(self) -> None:
        # Arrange
        ServerConfig.objects.filter(key="ssh.remote.user").delete()

        # Act
        result = ServerConfig.ssh.get_remote_user()

        # Assert
        assert result == "root"

    def test_remote_user_from_serverconfig(self) -> None:
        # Arrange
        self._set("ssh.remote.user", "orthos-svc")

        # Act
        result = ServerConfig.ssh.get_remote_user()

        # Assert
        assert result == "orthos-svc"

    def test_invalid_remote_user_falls_back_to_root(self) -> None:
        for invalid in ("root; rm -rf /", "a b", "", "1abc", "$(id)", "root\n"):
            with self.subTest(value=invalid):
                # Arrange
                self._set("ssh.remote.user", invalid)

                # Act
                result = ServerConfig.ssh.get_remote_user()

                # Assert
                assert result == "root"

    def test_become_defaults(self) -> None:
        # Arrange
        ServerConfig.objects.filter(key__startswith="ssh.remote.become").delete()

        # Act
        become = ServerConfig.ssh.get_become()
        method = ServerConfig.ssh.get_become_method()

        # Assert
        assert become is False
        assert method == "sudo"

    def test_become_from_serverconfig(self) -> None:
        # Arrange
        self._set("ssh.remote.become", "bool:true")
        self._set("ssh.remote.become.method", "doas")

        # Act / Assert
        assert ServerConfig.ssh.get_become() is True
        assert ServerConfig.ssh.get_become_method() == "doas"

    def test_become_method_invalid_falls_back_to_sudo(self) -> None:
        for invalid in ("su; id", "Sudo", "", "a b", "sudo\n"):
            with self.subTest(value=invalid):
                # Arrange
                self._set("ssh.remote.become.method", invalid)

                # Act
                result = ServerConfig.ssh.get_become_method()

                # Assert
                assert result == "sudo"
