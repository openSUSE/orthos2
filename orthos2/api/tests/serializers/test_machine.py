from django.test import TestCase

from orthos2.api.serializers.machine import MachineSerializer
from orthos2.data.models import BMC, Machine


class MachineSerializerTest(TestCase):
    """
    Verify that machine serialization is working as expected.
    """

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/api/fixtures/serializers/machines.json",
    ]

    def test_machine_serialization_infinite_reservation(self):
        """
        Verify that serializing machines with an infinite reservation is working as expected.
        """
        # Arrange
        machine = Machine.objects.get(pk=1)
        serializer = MachineSerializer(machine)

        # Act
        result = serializer.data_info

        # Assert
        self.assertNotEqual(result, {})

    def test_machine_serialization_with_remote_power(self):
        """
        Verify that serializing machines with remote power is working as expected.
        """
        # Arrange
        machine = Machine.objects.get(pk=2)
        serializer = MachineSerializer(machine)

        # Act
        result = serializer.data_info

        # Assert
        self.assertNotEqual(result, {})

    def test_serializer_exposes_virtualization_role(self) -> None:
        """
        Verify that the virtualization role is part of the serialized machine.
        """
        # Arrange
        machine = Machine.objects.get(pk=1)
        machine.virtualization_role = "xen_dom0"
        serializer = MachineSerializer(machine)

        # Act
        result = serializer.data_info

        # Assert
        self.assertEqual(result["virtualization_role"]["value"], "xen_dom0")

    def test_machine_serialization_multiple_bmcs(self):
        """
        "bmc" and the flat "bmc_*" fields describe the primary BMC, "bmcs" lists all BMCs of the machine.
        """
        # Arrange
        machine = Machine.objects.get(pk=2)
        primary = machine.bmc
        second = BMC(
            machine=machine,
            fqdn="testsys-sp2.orthos2.test",
            mac="AA:BB:CC:DD:EE:02",
            username="admin",
            password="secret",
            fence_agent=primary.fence_agent,
        )
        second.save()
        serializer = MachineSerializer(machine)

        # Act
        data = serializer.data

        # Assert
        self.assertEqual(data["bmc_fqdn"], primary.fqdn)
        self.assertEqual(data["bmc"]["fqdn"]["value"], primary.fqdn)
        self.assertEqual(data["bmc_password"], "***")
        self.assertEqual(
            [bmc["fqdn"]["value"] for bmc in data["bmcs"]],
            [primary.fqdn, second.fqdn],
        )
        self.assertEqual(
            [bmc["primary"]["value"] for bmc in data["bmcs"]], [True, False]
        )
        self.assertEqual(data["bmcs"][1]["password"]["value"], "***")
        self.assertEqual(
            data["bmcs"][1]["fence_agent"]["value"], primary.fence_agent.name
        )

    def test_machine_serialization_without_bmc(self):
        # Arrange
        machine = Machine.objects.get(pk=2)
        machine.bmcs.all().delete()
        serializer = MachineSerializer(machine)

        # Act
        data = serializer.data

        # Assert
        self.assertIsNone(data["bmc"])
        self.assertEqual(data["bmcs"], [])
        self.assertEqual(data["bmc_password"], "-")
