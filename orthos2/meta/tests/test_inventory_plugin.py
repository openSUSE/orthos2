import importlib.util
import os
import tempfile
from types import ModuleType
from typing import Any, Dict, List, Tuple
from unittest import mock

from django.test import TestCase

from orthos2.data.models import ServerConfig
from orthos2.taskmanager.models import SingleTask

PLUGIN_PATH = os.path.join(
    os.path.dirname(__file__),
    "..",
    "data",
    "ansible",
    "inventory_plugins",
    "orthos2.py",
)
BASE_ARGS = "-o ConnectionAttempts=1 -o ConnectTimeout=5 -o StrictHostKeyChecking=no"


def load_plugin() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "orthos2_inventory_plugin", PLUGIN_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StubInventory:
    def __init__(self) -> None:
        self.variables: Dict[Tuple[str, str], Any] = {}
        self.hosts: List[str] = []

    def add_group(self, name: str) -> str:
        return name

    def add_host(self, host: str, group: str) -> None:
        self.hosts.append(host)

    def set_variable(self, host: str, name: str, value: Any) -> None:
        self.variables[(host, name)] = value


class InventoryPluginTest(TestCase):
    def setUp(self) -> None:
        self.plugin = load_plugin()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _set(self, key: str, value: str) -> None:
        ServerConfig.objects.update_or_create(key=key, defaults={"value": value})

    def _key_file(self, name: str) -> str:
        path = os.path.join(self._tmp.name, name)
        with open(path, "w") as f:
            f.write("key")
        return path

    def test_inventory_sets_ansible_user_become_key(self) -> None:
        # Arrange
        key = self._key_file("id_a")
        self._set("ssh.remote.user", "svc")
        self._set("ssh.remote.become", "bool:true")
        self._set("ssh.remote.become.method", "doas")
        self._set("ssh.keys.paths", key)
        self._set("ssh.use.systemuser", "bool:false")
        task = SingleTask.objects.create(
            hash="abc", arguments=repr((["a.example.org", "b.example.org"], {}))
        )
        inventory = StubInventory()
        machines = mock.MagicMock()
        machines.exists.return_value = True
        machines.count.return_value = 2
        a, b = mock.Mock(pk=1, fqdn="a.example.org"), mock.Mock(
            pk=2, fqdn="b.example.org"
        )
        machines.__iter__.return_value = iter([a, b])
        plugin = self.plugin.InventoryModule()

        # Act
        with (
            mock.patch.dict(os.environ, {"ORTHOS_SCAN_TASK_HASH": task.hash}),
            mock.patch.object(self.plugin.BaseInventoryPlugin, "parse"),
            mock.patch.object(
                self.plugin.Machine.objects, "filter", return_value=machines
            ) as filt,
            mock.patch.object(self.plugin.InventoryModule, "display", create=True),
            mock.patch.object(
                self.plugin,
                "connection_variables",
                wraps=self.plugin.connection_variables,
            ) as conn,
        ):
            plugin.parse(inventory, None, "orthos2.yml")

        # Assert
        assert filt.called
        assert conn.call_count == 1
        for host in ("a.example.org", "b.example.org"):
            assert inventory.variables[(host, "ansible_user")] == "svc"
            assert inventory.variables[(host, "ansible_become")] is True
            assert inventory.variables[(host, "ansible_become_method")] == "doas"
            assert inventory.variables[(host, "ansible_ssh_extra_args")] == (
                BASE_ARGS + " -i " + key
            )
        assert inventory.variables[("a.example.org", "orthos2_machine_pk")] == 1

    def test_default_user_root(self) -> None:
        # Arrange / Act
        variables = self.plugin.connection_variables()

        # Assert
        assert variables["ansible_user"] == "root"
        assert variables["ansible_become"] is False

    def test_become_method_only_set_when_become_enabled(self) -> None:
        # Arrange
        self._set("ssh.remote.become.method", "doas")

        # Act
        off = self.plugin.connection_variables()
        self._set("ssh.remote.become", "bool:true")
        on = self.plugin.connection_variables()

        # Assert
        assert "ansible_become_method" not in off
        assert on["ansible_become_method"] == "doas"

    def test_keys_appended_to_extra_args_and_existing_args_kept(self) -> None:
        # Arrange
        key_a = self._key_file("id a")
        key_b = self._key_file("id_b")
        self._set("ssh.keys.paths", "{}, {}".format(key_a, key_b))
        self._set("ssh.use.systemuser", "bool:false")

        # Act
        args = self.plugin.connection_variables()["ansible_ssh_extra_args"]

        # Assert
        assert args == "{} -i '{}' -i {}".format(BASE_ARGS, key_a, key_b)

    def test_no_keys_with_systemuser(self) -> None:
        # Arrange
        self._set("ssh.keys.paths", self._key_file("id_a"))
        self._set("ssh.use.systemuser", "bool:true")

        # Act
        args = self.plugin.connection_variables()["ansible_ssh_extra_args"]

        # Assert
        assert args == BASE_ARGS

    def test_missing_key_files_ignored(self) -> None:
        # Arrange
        self._set("ssh.keys.paths", os.path.join(self._tmp.name, "missing"))
        self._set("ssh.use.systemuser", "bool:false")

        # Act
        args = self.plugin.connection_variables()["ansible_ssh_extra_args"]

        # Assert
        assert args == BASE_ARGS
