from django.contrib.auth.models import User
from django.urls import reverse  # type: ignore
from rest_framework import status
from rest_framework.test import APITestCase

from orthos2.data.models import BMC, Machine, RemotePowerType, System


class InfoTest(APITestCase):
    """
    Test all routes that are related to the info endpoint.
    """

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/api/fixtures/serializers/machines.json",
        "orthos2/api/fixtures/serializers/remotepowerdevice.json",
    ]

    def setUp(self) -> None:
        self.user = User.objects.create_superuser(
            username="testuser", email="test@orthos2.test", password="12345"
        )
        self.client.force_authenticate(user=self.user)

    def test_info_get_infinite_reservation(self) -> None:
        """
        Verify that retrieving a machine with a permanent reservation is possible.
        """
        # Arrange
        url = reverse("api:machine")
        url += "?fqdn=test.testing.suse.de"
        self.maxDiff = None

        # Act
        response = self.client.get(url, format="json")
        json_response = response.json()

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue("data" in json_response)
        self.assertTrue("header" in json_response)
        self.assertTrue("type" in json_response["header"])
        self.assertEqual(json_response["header"]["type"], "INFO")
        self.assertIsNone(json_response["data"]["reserved_until"]["value"])
        self.assertTrue(json_response["data"]["reserved_permanently"]["value"])

    def test_info_get_remote_power(self) -> None:
        """
        Verify that retrieving a machine with a permanent reservation is possible.
        """
        # Arrange
        url = reverse("api:machine")
        url += "?fqdn=testsys.orthos2.test"
        self.maxDiff = None

        # Act
        response = self.client.get(url, format="json")
        json_response = response.json()

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue("data" in json_response)
        self.assertTrue("header" in json_response)
        self.assertTrue("type" in json_response["header"])
        self.assertEqual(json_response["header"]["type"], "INFO")
        self.assertIsNone(json_response["data"]["reserved_until"]["value"])
        self.assertTrue(json_response["data"]["reserved_permanently"]["value"])
        self.assertEqual(
            json_response["data"]["bmc"]["value"]["fence_agent"]["value"], "apc"
        )
        bmcs = json_response["data"]["bmcs"]["value"]
        self.assertEqual(len(bmcs), 1)
        self.assertTrue(bmcs[0]["primary"]["value"])
        self.assertEqual(bmcs[0]["password"]["value"], "***")
        self.assertIn(
            [
                "bmcs",
                [
                    "fqdn",
                    "mac",
                    "primary",
                    "owner",
                    "fence_agent",
                    "username",
                    "password",
                ],
            ],
            json_response["header"]["order"],
        )

    def test_info_get_remote_power_device(self) -> None:
        """
        Verify that retrieving a remote power device is possible.
        """
        # Arrange
        url = reverse("api:remotepowerdevice")
        url += "?fqdn=pdu01.example.our-org.tld"
        self.maxDiff = None

        # Act
        response = self.client.get(url, format="json")
        json_response = response.json()

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue("data" in json_response)
        self.assertTrue("header" in json_response)
        self.assertTrue("type" in json_response["header"])
        self.assertEqual(json_response["header"]["type"], "INFO")
        print(json_response["data"])
        self.assertEqual(json_response["data"]["fqdn"], "pdu01.example.our-org.tld")
        self.assertEqual(json_response["data"]["mac"], "00:11:22:33:44:55")
        self.assertEqual(json_response["data"]["username"], "admin")
        self.assertEqual(
            json_response["data"]["url"], "http://pdu01.example.our-org.tld"
        )

    def test_info_command_contains_virtualization_role(self) -> None:
        """
        Verify that the info command output contains the virtualization role.
        """
        # Arrange
        Machine.objects.filter(fqdn="testsys.orthos2.test").update(
            virtualization_role="xen_dom0"
        )
        url = reverse("api:machine")
        url += "?fqdn=testsys.orthos2.test"

        # Act
        response = self.client.get(url, format="json")
        json_response = response.json()

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            json_response["data"]["virtualization_role"]["value"], "xen_dom0"
        )
        self.assertIn("virtualization_role", json_response["header"]["order"])

    def test_query_virtualization_role(self) -> None:
        """
        Verify that QUERY finds machines by their virtualization role.
        """
        # Arrange
        Machine.objects.filter(fqdn="testsys.orthos2.test").update(
            virtualization_role="xen_dom0"
        )
        url = reverse("api:query")
        body = {"data": "fqdn where virtualization_role = xen_dom0"}

        # Act
        response = self.client.post(url, body, format="json")
        json_response = response.json()

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(json_response["data"], [{"fqdn": "testsys.orthos2.test"}])

    def test_info_lists_enclosure_bmc(self) -> None:
        """
        Verify that INFO lists the BMCs of the enclosure for a machine without own BMC.
        """
        # Arrange
        machine = Machine.objects.get(fqdn="testsys.orthos2.test")
        fence_agent = RemotePowerType.objects.get(name="apc")
        System.objects.filter(pk=machine.system_id).update(allowBMC=True)
        machine.bmcs.all().delete()
        BMC(
            enclosure=machine.enclosure,
            fqdn="fsp.orthos2.test",
            mac="AA:BB:CC:EE:00:01",
            fence_agent=fence_agent,
        ).save()
        url = reverse("api:machine") + "?fqdn=testsys.orthos2.test"

        # Act
        response = self.client.get(url, format="json")
        json_response = response.json()

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        bmcs = json_response["data"]["bmcs"]["value"]
        self.assertEqual(len(bmcs), 1)
        self.assertEqual(bmcs[0]["fqdn"]["value"], "fsp.orthos2.test")
        self.assertEqual(bmcs[0]["owner"]["value"], "enclosure")
        self.assertIn(
            [
                "bmcs",
                [
                    "fqdn",
                    "mac",
                    "primary",
                    "owner",
                    "fence_agent",
                    "username",
                    "password",
                ],
            ],
            json_response["header"]["order"],
        )
