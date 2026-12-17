from django.test import TestCase

from orthos2.api.serializers.machine import MachineSerializer
from orthos2.data.models import Machine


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
