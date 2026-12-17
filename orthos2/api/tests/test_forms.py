"""Test module to ensure the functionality of the API forms."""

from django.test import TestCase

from orthos2.api.forms import (
    ArchitectureAPIForm,
    BMCAPIForm,
    DailyTaskAPIForm,
    DeleteArchitectureAPIForm,
    DeleteDailyTaskAPIForm,
    DeleteDeviceTypeAPIForm,
    DeleteDomainAPIForm,
    DeleteDomainArchitectureAPIForm,
    DeleteEnclosureAPIForm,
    DeleteMachineAPIForm,
    DeleteManufacturerAPIForm,
    DeleteRemotePowerAPIForm,
    DeleteRemotePowerDeviceAPIForm,
    DeleteRemotePowerTypeAPIForm,
    DeleteSerialConsoleTypeAPIForm,
    DeleteServerConfigAPIForm,
    DeleteSingleTaskAPIForm,
    DeleteSystemAPIForm,
    DeviceTypeAPIForm,
    DomainAPIForm,
    DomainArchitectureAPIForm,
    EnclosureAPIForm,
    MachineAPIForm,
    ManufacturerAPIForm,
    NetworkInterfaceAPIForm,
    RemotePowerAPIForm,
    RemotePowerDeviceAPIForm,
    RemotePowerTypeAPIForm,
    ReserveMachineAPIForm,
    SerialConsoleAPIForm,
    SerialConsoleTypeAPIForm,
    ServerConfigAPIForm,
    SingleTaskAPIForm,
    SystemAPIForm,
    VirtualMachineAPIForm,
)
from orthos2.data.models import (
    BMC,
    Architecture,
    DeviceType,
    Domain,
    DomainAdmin,
    Enclosure,
    Manufacturer,
    SerialConsoleType,
    ServerConfig,
    System,
)
from orthos2.data.models.machine import Machine
from orthos2.data.models.remotepowertype import RemotePowerType
from orthos2.taskmanager.models import DailyTask, SingleTask


class ReserveMachineAPIFormTests(TestCase):
    def test_form_with_date(self) -> None:
        """Test the machine reservation API form with a concrete date"""
        import datetime

        future_date = (datetime.date.today() + datetime.timedelta(days=7)).strftime(
            "%Y-%m-%d"
        )
        form = ReserveMachineAPIForm(
            {"reason": "my reason", "until": future_date, "username": "testuser"}
        )

        self.assertTrue(form.is_valid())

    def test_form_permanently(self) -> None:
        """Test the machine reservation API form with permanently=True"""
        form = ReserveMachineAPIForm(
            {"reason": "my reason", "permanently": True, "username": "testuser"}
        )

        self.assertTrue(form.is_valid())


class VirtualMachineAPIFormTests(TestCase):
    fixtures = [
        "orthos2/data/fixtures/tests/test_machines.json",
        "orthos2/data/fixtures/systems.json",
    ]

    def test_form(self) -> None:
        """Test the virtual machine creation API form"""
        # Arrange & Act
        host = Machine.objects.get_by_natural_key("test.testing.suse.de")  # type: ignore
        system_id = System.objects.get(name="VM KVM").id
        form = VirtualMachineAPIForm(
            {
                "architecture": "x86_64",
                "system": system_id,
                "ram_amount": "2048",
                "disk_size": "30",
                "image": "none",
                "networkinterfaces": "2",
            },
            **{"virtualization_api": host.virtualization_api},  # type: ignore
        )

        # Assert
        self.assertTrue(form.is_valid())


class MachineAPIFormTests(TestCase):
    fixtures = [
        "orthos2/data/fixtures/architectures.json",
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
    ]

    def test_form(self) -> None:
        """Test the machine creation API form"""
        # Arrange & Act
        form = MachineAPIForm(
            {
                "fqdn": "test.foo.orthos2.test",
                "enclosure": "",
                "architecture_id": "1",
                "system_id": "1",
                "group_id": "none",
                "check_connectivity": "3",
            }
        )
        # This is removing the "validate_dns" validator, mocking this is not
        # possible since the validator is part of the class definition.
        form.fields["fqdn"].validators.pop(0)

        # Assert
        self.assertTrue(form.is_valid())


class DeleteMachineAPIFormTests(TestCase):

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def test_form(self) -> None:
        """test the machine deletion API form"""
        # Arrange & Act
        form = DeleteMachineAPIForm({"fqdn": "test.testing.suse.de"})

        # Assert
        self.assertTrue(form.is_valid())


class SerialConsoleAPIFormTests(TestCase):
    fixtures = ["orthos2/data/fixtures/serialconsoletypes.json"]

    def test_form(self) -> None:
        """Test the serial console creation API form"""
        # Arrange & Act
        form = SerialConsoleAPIForm(
            {
                "stype": "1",
                "baud_rate": "57600",
                "kernel_device": "ttyS",
                "kernel_device_num": "5",
            }
        )

        # Assert
        self.assertTrue(form.is_valid())


class BMCAPIFormTests(TestCase):
    fixtures = [
        "orthos2/api/fixtures/forms/create_bmc_api_form.json",
    ]

    def test_form(self) -> None:
        """Test the BMC creation API form"""
        # Arrange & Act
        agent = RemotePowerType.objects.get(name="ipmilanplus")
        form = BMCAPIForm(
            {
                "fqdn": "test.foo.de",
                "mac": "AA:BB:CC:DD:EE",
                "fence_agent": agent.id,
            }
        )

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_password_without_username(self) -> None:
        """
        A BMC may use a password without a username (e.g. IBM Power ASMI IPMI).
        """
        # Arrange
        agent = RemotePowerType.objects.get(name="ipmilanplus")

        # Act
        form = BMCAPIForm(
            {
                "fqdn": "test.foo.de",
                "mac": "AA:BB:CC:DD:EE",
                "fence_agent": agent.id,
                "password": "secret",
            }
        )

        # Assert
        self.assertTrue(form.is_valid(), form.errors)

    def test_form_username_without_password(self) -> None:
        """
        A BMC username is useless without a password.
        """
        # Arrange
        agent = RemotePowerType.objects.get(name="ipmilanplus")

        # Act
        form = BMCAPIForm(
            {
                "fqdn": "test.foo.de",
                "mac": "AA:BB:CC:DD:EE",
                "fence_agent": agent.id,
                "username": "admin",
            }
        )

        # Assert
        self.assertFalse(form.is_valid())
        self.assertIn("Username also needs a password!", str(form.errors))


class RemotePowerAPIFormTests(TestCase):
    fixtures = [
        "orthos2/api/fixtures/forms/create_remote_power_api_form.json",
    ]

    def test_form(self) -> None:
        """Test the remote power creation API form"""
        # Arrange & Act
        form = RemotePowerAPIForm(
            {"fence_agent": "", "remote_power_device": "", "port": ""}
        )

        # Assert
        self.assertTrue(form.is_valid())


class RemotePowerDeviceAPIFormTests(TestCase):
    fixtures = [
        "orthos2/api/fixtures/forms/create_remote_power_device_api_form.json",
    ]

    def test_form(self) -> None:
        """Test the remote power device creation API form"""
        # Arrange & Act
        agent = RemotePowerType.objects.get(name="apc")
        form = RemotePowerDeviceAPIForm(
            {
                "fqdn": "TODO",
                "password": "test",
                "mac": "AA:BB:CC:DD:EE:FF",
                "username": "TODO",
                "fence_agent": agent.id,
                "architecture": 1,
            }
        )

        # Assert
        self.assertTrue(form.is_valid())


class DeleteRemotePowerAPIFormTests(TestCase):

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def test_form(self) -> None:
        """Test the remote power deletion API form"""
        # Arrange & Act
        form = DeleteRemotePowerAPIForm({"fqdn": "test.testing.suse.de"})

        # Assert
        self.assertTrue(form.is_valid())


class DeleteRemotePowerDeviceAPIFormTests(TestCase):

    fixtures = ["orthos2/api/fixtures/forms/delete_remote_power_device_api_form.json"]

    def test_form(self) -> None:
        """Test the remote power device deletion API form"""
        # Arrange & Act
        form = DeleteRemotePowerDeviceAPIForm({"fqdn": "rpower.foo.de"})

        # Assert
        self.assertTrue(form.is_valid())


class ManufacturerAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the manufacturer creation API form"""
        # Arrange & Act
        form = ManufacturerAPIForm({"name": "AcmeCorp"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the manufacturer creation API form requires a name"""
        # Arrange & Act
        form = ManufacturerAPIForm({"name": ""})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteManufacturerAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the manufacturer deletion API form"""
        # Arrange
        Manufacturer.objects.create(name="AcmeCorp")

        # Act
        form = DeleteManufacturerAPIForm({"name": "AcmeCorp"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_manufacturer(self) -> None:
        """Test that the manufacturer deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteManufacturerAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class DeviceTypeAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the device type creation API form"""
        # Arrange
        manufacturer = Manufacturer.objects.create(name="AcmeCorp")

        # Act
        form = DeviceTypeAPIForm(
            {"name": "AcmeDeviceType", "manufacturer": manufacturer.pk}
        )

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the device type creation API form requires a name"""
        # Arrange
        manufacturer = Manufacturer.objects.create(name="AcmeCorp")

        # Act
        form = DeviceTypeAPIForm({"name": "", "manufacturer": manufacturer.pk})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteDeviceTypeAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the device type deletion API form"""
        # Arrange
        manufacturer = Manufacturer.objects.create(name="AcmeCorp")
        DeviceType.objects.create(name="AcmeDeviceType", manufacturer=manufacturer)

        # Act
        form = DeleteDeviceTypeAPIForm({"name": "AcmeDeviceType"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_devicetype(self) -> None:
        """Test that the device type deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteDeviceTypeAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class SerialConsoleTypeAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the serial console type creation API form"""
        # Arrange & Act
        form = SerialConsoleTypeAPIForm({"name": "AcmeConsole"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the serial console type creation API form requires a name"""
        # Arrange & Act
        form = SerialConsoleTypeAPIForm({"name": ""})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteSerialConsoleTypeAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the serial console type deletion API form"""
        # Arrange
        SerialConsoleType.objects.create(name="AcmeConsole")

        # Act
        form = DeleteSerialConsoleTypeAPIForm({"name": "AcmeConsole"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_serialconsoletype(self) -> None:
        """Test that the serial console type deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteSerialConsoleTypeAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class SystemAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the system creation API form"""
        # Arrange & Act
        form = SystemAPIForm({"name": "AcmeSystem"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the system creation API form requires a name"""
        # Arrange & Act
        form = SystemAPIForm({"name": ""})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteSystemAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the system deletion API form"""
        # Arrange
        System.objects.create(name="AcmeSystem")

        # Act
        form = DeleteSystemAPIForm({"name": "AcmeSystem"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_system(self) -> None:
        """Test that the system deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteSystemAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class ArchitectureAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the architecture creation API form"""
        # Arrange & Act
        form = ArchitectureAPIForm({"name": "AcmeArchitecture"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the architecture creation API form requires a name"""
        # Arrange & Act
        form = ArchitectureAPIForm({"name": ""})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteArchitectureAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the architecture deletion API form"""
        # Arrange
        Architecture.objects.create(name="AcmeArchitecture")

        # Act
        form = DeleteArchitectureAPIForm({"name": "AcmeArchitecture"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_architecture(self) -> None:
        """Test that the architecture deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteArchitectureAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class RemotePowerTypeAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the remote power type creation API form"""
        # Arrange & Act
        form = RemotePowerTypeAPIForm({"name": "AcmeRemotePowerType", "device": "bmc"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the remote power type creation API form requires a name"""
        # Arrange & Act
        form = RemotePowerTypeAPIForm({"name": "", "device": "bmc"})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteRemotePowerTypeAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the remote power type deletion API form"""
        # Arrange
        RemotePowerType.objects.create(name="AcmeRemotePowerType")

        # Act
        form = DeleteRemotePowerTypeAPIForm({"name": "AcmeRemotePowerType"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_remotepowertype(self) -> None:
        """Test that the remote power type deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteRemotePowerTypeAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class ServerConfigAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the server configuration creation API form"""
        # Arrange & Act
        form = ServerConfigAPIForm({"key": "acme.test.key", "value": "acme-value"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_key(self) -> None:
        """Test that the server configuration creation API form requires a key"""
        # Arrange & Act
        form = ServerConfigAPIForm({"key": "", "value": "acme-value"})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteServerConfigAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the server configuration deletion API form"""
        # Arrange
        ServerConfig.objects.create(key="acme.test.key", value="acme-value")

        # Act
        form = DeleteServerConfigAPIForm({"key": "acme.test.key"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_key(self) -> None:
        """Test that the server configuration deletion API form rejects an unknown key"""
        # Arrange & Act
        form = DeleteServerConfigAPIForm({"key": "nonexistent.key"})

        # Assert
        self.assertFalse(form.is_valid())


class SingleTaskAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the single task creation API form"""
        # Arrange & Act
        form = SingleTaskAPIForm(
            {
                # orthos2.taskmanager.tasks.netbox.NetboxFetchMachine
                "task": "orthos2.taskmanager.tasks.netbox.NetboxFetchMachine",
                "arguments": "[[], {}]",
                "priority": 10,
            }
        )

        # Assert
        self.assertTrue(form.is_valid())
        singletask = form.save()
        self.assertEqual(singletask.module, "orthos2.taskmanager.tasks.netbox")
        self.assertEqual(singletask.name, "NetboxFetchMachine")

    def test_form_requires_task(self) -> None:
        """Test that the single task creation API form requires a task"""
        # Arrange & Act
        form = SingleTaskAPIForm({"task": ""})

        # Assert
        self.assertFalse(form.is_valid())

    def test_form_rejects_unknown_task(self) -> None:
        """Test that the single task creation API form rejects an unknown task"""
        # Arrange & Act
        form = SingleTaskAPIForm(
            {
                "task": "not.a.real.Task",
                "arguments": "[[], {}]",
                "priority": 10,
            }
        )

        # Assert
        self.assertFalse(form.is_valid())


class DeleteSingleTaskAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the single task deletion API form"""
        # Arrange
        singletask = SingleTask.objects.create(
            name="AcmeTask", module="acme.module", arguments="[[], {}]"
        )

        # Act
        form = DeleteSingleTaskAPIForm({"id": singletask.pk})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_singletask(self) -> None:
        """Test that the single task deletion API form rejects an unknown id"""
        # Arrange & Act
        form = DeleteSingleTaskAPIForm({"id": 99999})

        # Assert
        self.assertFalse(form.is_valid())


class DailyTaskAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the daily task creation API form"""
        # Arrange & Act
        form = DailyTaskAPIForm(
            {
                # orthos2.taskmanager.tasks.daily.DailyCheckForPrimaryNetwork
                "task": "orthos2.taskmanager.tasks.daily.DailyCheckForPrimaryNetwork",
                "arguments": "[[], {}]",
                "priority": 10,
                "enabled": True,
            }
        )

        # Assert
        self.assertTrue(form.is_valid())
        dailytask = form.save()
        self.assertEqual(dailytask.module, "orthos2.taskmanager.tasks.daily")
        self.assertEqual(dailytask.name, "DailyCheckForPrimaryNetwork")

    def test_form_requires_task(self) -> None:
        """Test that the daily task creation API form requires a task"""
        # Arrange & Act
        form = DailyTaskAPIForm({"task": "", "priority": 10})

        # Assert
        self.assertFalse(form.is_valid())

    def test_form_rejects_unknown_task(self) -> None:
        """Test that the daily task creation API form rejects an unknown task"""
        # Arrange & Act
        form = DailyTaskAPIForm(
            {
                "task": "not.a.real.Task",
                "arguments": "[[], {}]",
                "priority": 10,
                "enabled": True,
            }
        )

        # Assert
        self.assertFalse(form.is_valid())

    def test_form_rejects_non_daily_task(self) -> None:
        """Test that the daily task creation API form rejects a one-off-only task"""
        # Arrange & Act
        form = DailyTaskAPIForm(
            {
                "task": "orthos2.taskmanager.tasks.netbox.NetboxFetchMachine",
                "arguments": "[[], {}]",
                "priority": 10,
                "enabled": True,
            }
        )

        # Assert
        self.assertFalse(form.is_valid())


class DeleteDailyTaskAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the daily task deletion API form"""
        # Arrange
        dailytask = DailyTask.objects.create(
            name="AcmeDailyTask", module="acme.module", arguments="[[], {}]"
        )

        # Act
        form = DeleteDailyTaskAPIForm({"id": dailytask.pk})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_dailytask(self) -> None:
        """Test that the daily task deletion API form rejects an unknown id"""
        # Arrange & Act
        form = DeleteDailyTaskAPIForm({"id": 99999})

        # Assert
        self.assertFalse(form.is_valid())


class EnclosureAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the enclosure creation API form"""
        # Arrange & Act
        form = EnclosureAPIForm({"name": "AcmeEnclosure", "netbox_id": 0})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the enclosure creation API form requires a name"""
        # Arrange & Act
        form = EnclosureAPIForm({"name": "", "netbox_id": 0})

        # Assert
        self.assertFalse(form.is_valid())


class DeleteEnclosureAPIFormTests(TestCase):
    def test_form(self) -> None:
        """Test the enclosure deletion API form"""
        # Arrange
        Enclosure.objects.create(name="AcmeEnclosure")

        # Act
        form = DeleteEnclosureAPIForm({"name": "AcmeEnclosure"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_enclosure(self) -> None:
        """Test that the enclosure deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteEnclosureAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class DomainArchitectureAPIFormTests(TestCase):
    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        self.domain = Domain.objects.create(
            name="orthos2.test",
            ip_v4="127.0.0.1",
            ip_v6="::1",
            dynamic_range_v4_start="127.0.0.1",
            dynamic_range_v4_end="127.0.0.1",
            dynamic_range_v6_start="::1",
            dynamic_range_v6_end="::1",
        )
        self.architecture = Architecture.objects.get(name="x86_64")

    def test_form(self) -> None:
        """Test the domain architecture creation API form"""
        # Arrange & Act
        form = DomainArchitectureAPIForm(
            {
                "domain": self.domain.pk,
                "arch": self.architecture.pk,
                "contact_email": "support@orthos2.test",
            }
        )

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_contact_email(self) -> None:
        """Test that the domain architecture creation API form requires a contact email"""
        # Arrange & Act
        form = DomainArchitectureAPIForm(
            {
                "domain": self.domain.pk,
                "arch": self.architecture.pk,
                "contact_email": "",
            }
        )

        # Assert
        self.assertFalse(form.is_valid())


class DeleteDomainArchitectureAPIFormTests(TestCase):
    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")
        self.domain = Domain.objects.create(
            name="orthos2.test",
            ip_v4="127.0.0.1",
            ip_v6="::1",
            dynamic_range_v4_start="127.0.0.1",
            dynamic_range_v4_end="127.0.0.1",
            dynamic_range_v6_start="::1",
            dynamic_range_v6_end="::1",
        )
        self.architecture = Architecture.objects.get(name="x86_64")

    def test_form(self) -> None:
        """Test the domain architecture deletion API form"""
        # Arrange
        DomainAdmin.objects.create(
            domain=self.domain,
            arch=self.architecture,
            contact_email="support@orthos2.test",
        )

        # Act
        form = DeleteDomainArchitectureAPIForm(
            {"domain": self.domain.name, "arch": self.architecture.name}
        )

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_entry(self) -> None:
        """Test that the domain architecture deletion API form rejects an unknown pair"""
        # Arrange & Act
        form = DeleteDomainArchitectureAPIForm(
            {"domain": self.domain.name, "arch": self.architecture.name}
        )

        # Assert
        self.assertFalse(form.is_valid())


class DomainAPIFormTests(TestCase):
    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")

    def _payload(self, **overrides) -> dict:
        payload = {
            "name": "orthos2.test",
            "cobbler_server_username": "cobbler",
            "cobbler_server_password": "cobbler",
            "ip_v4": "127.0.0.1",
            "ip_v6": "::1",
            "subnet_mask_v4": 24,
            "subnet_mask_v6": 64,
            "enable_v4": True,
            "enable_v6": True,
            "dynamic_range_v4_start": "127.0.0.1",
            "dynamic_range_v4_end": "127.0.0.1",
            "dynamic_range_v6_start": "::1",
            "dynamic_range_v6_end": "::1",
        }
        payload.update(overrides)
        return payload

    def test_form(self) -> None:
        """Test the domain creation API form"""
        # Arrange & Act
        form = DomainAPIForm(self._payload())

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_name(self) -> None:
        """Test that the domain creation API form requires a name"""
        # Arrange & Act
        form = DomainAPIForm(self._payload(name=""))

        # Assert
        self.assertFalse(form.is_valid())


class DeleteDomainAPIFormTests(TestCase):
    def setUp(self) -> None:
        ServerConfig.objects.create(key="domain.validendings", value="orthos2.test")

    def test_form(self) -> None:
        """Test the domain deletion API form"""
        # Arrange
        Domain.objects.create(
            name="orthos2.test",
            ip_v4="127.0.0.1",
            ip_v6="::1",
            dynamic_range_v4_start="127.0.0.1",
            dynamic_range_v4_end="127.0.0.1",
            dynamic_range_v6_start="::1",
            dynamic_range_v6_end="::1",
        )

        # Act
        form = DeleteDomainAPIForm({"name": "orthos2.test"})

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_rejects_nonexistent_domain(self) -> None:
        """Test that the domain deletion API form rejects an unknown name"""
        # Arrange & Act
        form = DeleteDomainAPIForm({"name": "Nonexistent"})

        # Assert
        self.assertFalse(form.is_valid())


class NetworkInterfaceAPIFormTests(TestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def test_form(self) -> None:
        """Test the network interface creation API form"""
        # Arrange & Act
        form = NetworkInterfaceAPIForm(
            {"mac_address": "AA:BB:CC:DD:EE:AA", "ip_address_v4": "127.0.0.50"}
        )

        # Assert
        self.assertTrue(form.is_valid())

    def test_form_requires_mac_address(self) -> None:
        """Test that the network interface creation API form requires a MAC address"""
        # Arrange & Act
        form = NetworkInterfaceAPIForm({"mac_address": ""})

        # Assert
        self.assertFalse(form.is_valid())

    def test_form_rejects_mac_address_used_by_bmc(self) -> None:
        """Test that the network interface creation API form rejects a BMC's MAC"""
        # Arrange
        bmc_mac = BMC.objects.get(pk=1).mac

        # Act
        form = NetworkInterfaceAPIForm(
            {"mac_address": bmc_mac, "ip_address_v4": "127.0.0.50"}
        )

        # Assert
        self.assertFalse(form.is_valid())
