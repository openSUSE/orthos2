from typing import Any

from django.test import TestCase

from orthos2.api.serializers.enclosure import EnclosureSerializer
from orthos2.data.models import BMC, Enclosure, RemotePowerType


class EnclosureSerializerTest(TestCase):
    """
    Verify that enclosure serialization is working as expected.
    """

    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def test_serialization(self) -> None:
        """
        Verify that enclosure serialization is working as expected.
        """
        # Arrange
        enclosure = Enclosure.objects.create(name="AcmeEnclosure")
        serializer = EnclosureSerializer(enclosure)

        # Act
        result = serializer.data_info

        # Assert
        self.assertEqual(result["name"], "AcmeEnclosure")

    def test_enclosure_serializer_lists_bmcs(self) -> None:
        """
        Verify that the BMCs are listed with a masked password, the primary BMC first.
        """
        # Arrange
        enclosure = Enclosure.objects.create(name="AcmeEnclosure")
        agent = RemotePowerType.objects.get(name="ipmilanplus")
        first = BMC(
            enclosure=enclosure,
            fqdn="fsp1.example.com",
            mac="AA:BB:CC:DD:EE:31",
            fence_agent=agent,
        )
        first.save()
        second = BMC(
            enclosure=enclosure,
            fqdn="fsp2.example.com",
            mac="AA:BB:CC:DD:EE:32",
            username="admin",
            password="secret",
            fence_agent=agent,
            primary=True,
        )
        second.save()

        # Act
        result: Any = EnclosureSerializer(enclosure).data["bmcs"]

        # Assert
        self.assertEqual(
            [bmc["fqdn"]["value"] for bmc in result],
            ["fsp2.example.com", "fsp1.example.com"],
        )
        self.assertEqual(result[0]["password"]["value"], "***")
        self.assertEqual(result[1]["password"]["value"], "-")
        self.assertTrue(result[0]["primary"]["value"])
        self.assertEqual(result[0]["owner"]["value"], "enclosure")
        self.assertNotIn("secret", str(result))
