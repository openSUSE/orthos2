"""
This test module verifies the functionality of "/<model>/add/".
"""

import json
from typing import Any

from django.contrib.auth.models import User
from django.urls import reverse  # type: ignore
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from orthos2.data.models import (
    BMC,
    Enclosure,
    Machine,
    RemotePowerDevice,
    ServerConfig,
    System,
)
from orthos2.data.models.remotepowertype import RemotePowerType


class AddBMCTest(APITestCase):
    """Test all routes that add instances of a BMC to the database."""

    fixtures = [
        "orthos2/api/fixtures/commands/add_bmc_post.json",
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def setUp(self) -> None:
        self.user = User.objects.create_superuser(
            username="testuser", email="test@orthos2.test", password="12345"
        )
        auth_token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + auth_token.key)
        # test.testing.suse.de's System (fixture default: allowBMC=False) must
        # allow a BMC, or BMCAPIForm's bmc_allowed() check rejects the add.
        System.objects.filter(pk=1).update(allowBMC=True)

    def test_add_bmc_get(self) -> None:
        # Arrange
        url = reverse("api:bmc_add_get")
        url += "/test"
        data = {
            "fqdn": "test.testing.suse.de",
            "mac": "aa:bb:cc:dd:ee:ff",
            "username": "",
            "password": "",
            "fence_name": "",
        }

        # Act
        response = self.client.get(url, data, format="json")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        json_response = json.loads(response.content)
        self.assertTrue(isinstance(json_response.get("header"), dict))
        self.assertEqual(json_response.get("header").get("type"), "INPUT")

    def test_add_bmc_post(self) -> None:
        """Test the route /bmc/add/{fqdn}"""
        # Arrange
        agent = RemotePowerType.objects.get(name="ipmilanplus")
        url = reverse("api:bmc_add_post", kwargs={"fqdn": "test.testing.suse.de"})
        data = {
            "form": {
                "fqdn": "test.testing.suse.de",
                # Distinct from the NetworkInterface MACs in test_machines.json,
                # which BMC's cross-model uniqueness validation now checks against.
                "mac": "aa:bb:cc:dd:ee:00",
                "username": "",
                "password": "",
                "fence_agent": agent.id,
            }
        }

        # Act
        response = self.client.post(url, data, format="json")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(BMC.objects.count(), 1)

    def _post_bmc(self, fqdn: str, mac: str, **extra: object) -> None:
        agent = RemotePowerType.objects.get(name="ipmilanplus")
        url = reverse("api:bmc_add_post", kwargs={"fqdn": "test.testing.suse.de"})
        form = {
            "fqdn": fqdn,
            "mac": mac,
            "username": "",
            "password": "",
            "fence_agent": agent.id,
        }
        form.update(extra)
        response = self.client.post(url, {"form": form}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json()["header"]["type"], "MESSAGE")
        self.assertEqual(response.json()["data"]["message"], "Ok.")

    def test_add_second_bmc_post(self) -> None:
        """
        A machine can get a second BMC, which is not primary by default.
        """
        # Act
        self._post_bmc("bmc1.testing.suse.de", "aa:bb:cc:dd:ee:01")
        self._post_bmc("bmc2.testing.suse.de", "aa:bb:cc:dd:ee:02")

        # Assert
        machine = Machine.objects.get(fqdn="test.testing.suse.de")
        self.assertEqual(machine.bmcs.count(), 2)
        self.assertTrue(BMC.objects.get(fqdn="bmc1.testing.suse.de").primary)
        self.assertFalse(BMC.objects.get(fqdn="bmc2.testing.suse.de").primary)

    def test_add_bmc_post_as_primary(self) -> None:
        """
        Adding a BMC with "primary" set demotes the previous primary BMC.
        """
        # Act
        self._post_bmc("bmc1.testing.suse.de", "aa:bb:cc:dd:ee:01")
        self._post_bmc("bmc2.testing.suse.de", "aa:bb:cc:dd:ee:02", primary=True)

        # Assert
        self.assertFalse(BMC.objects.get(fqdn="bmc1.testing.suse.de").primary)
        self.assertTrue(BMC.objects.get(fqdn="bmc2.testing.suse.de").primary)


class AddBMCPermissionTest(APITestCase):
    """Only superusers may add BMCs: a BMC controls where power actions and credentials are sent to."""

    fixtures = [
        "orthos2/api/fixtures/commands/add_bmc_post.json",
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def setUp(self) -> None:
        self.user = User.objects.create_user(
            username="regularuser", email="user@orthos2.test", password="12345"
        )
        auth_token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + auth_token.key)
        System.objects.filter(pk=1).update(allowBMC=True)

    def test_regular_user_get_is_rejected(self) -> None:
        url = reverse("api:bmc_add_get")
        response = self.client.get(url, {"fqdn": "test.testing.suse.de"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        json_response = response.json()
        self.assertEqual(json_response["header"]["type"], "MESSAGE")
        self.assertEqual(json_response["data"]["type"], "ERROR")
        self.assertEqual(
            json_response["data"]["message"],
            "Only superusers are allowed to perform this action!",
        )

    def test_regular_user_post_is_rejected(self) -> None:
        agent = RemotePowerType.objects.get(name="ipmilanplus")
        url = reverse("api:bmc_add_post", kwargs={"fqdn": "test.testing.suse.de"})
        data = {
            "form": {
                "fqdn": "evil-bmc.testing.suse.de",
                "mac": "aa:bb:cc:dd:ee:66",
                "username": "",
                "password": "",
                "fence_agent": agent.id,
                "primary": True,
            }
        }

        response = self.client.post(url, data, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        json_response = response.json()
        self.assertEqual(json_response["data"]["type"], "ERROR")
        self.assertEqual(
            json_response["data"]["message"],
            "Only superusers are allowed to perform this action!",
        )
        self.assertFalse(BMC.objects.exists())


class AddMachineTest(APITestCase):
    """Test the route /machine/add."""

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def setUp(self) -> None:
        self.user = User.objects.create_superuser(
            username="testuser", email="test@orthos2.test", password="12345"
        )
        auth_token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + auth_token.key)
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "our-org.tld"}
        )

    def test_add_machine_post(self) -> None:
        """
        A freshly constructed Machine has no primary key yet, so its primary
        network interface must be created and linked *after* Machine.save() -
        not before, and not left unattached (regression test for both).
        """
        # Arrange
        url = reverse("api:machine_add")
        data = {
            "form": {
                "fqdn": "new-machine.example.our-org.tld",
                "mac_address": "aa:bb:cc:dd:ee:02",
                "architecture_id": 1,
                "system_id": 1,
                "group_id": "none",
                "enclosure": "",
                "hypervisor_fqdn": "",
                "nda": False,
                "administrative": False,
                "check_connectivity": 0,
                "collect_system_information": False,
            }
        }

        # Act
        response = self.client.post(url, data, format="json")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        json_response = json.loads(response.content)
        self.assertIsNone(json_response.get("data", {}).get("type"))
        machine = Machine.objects.get(fqdn="new-machine.example.our-org.tld")
        primary_interface = machine.networkinterfaces.get(primary=True)
        self.assertEqual(primary_interface.mac_address, "AA:BB:CC:DD:EE:02")


class AddRemotePowerDeviceTest(APITestCase):
    """Test the route /remotepowerdevice/add."""

    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/data/fixtures/tests/test_machines.json",
    ]

    def setUp(self) -> None:
        self.user = User.objects.create_superuser(
            username="testuser", email="test@orthos2.test", password="12345"
        )
        auth_token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + auth_token.key)
        ServerConfig.objects.update_or_create(
            key="domain.validendings", defaults={"value": "our-org.tld"}
        )
        self.fence_agent = RemotePowerType.objects.create(
            name="dummy-rpowerdevice", device="rpowerdevice"
        )

    def test_add_remotepowerdevice_post(self) -> None:
        """
        RemotePowerDevice.architecture and .domain have no DB default and are
        not part of the API form's own fields - architecture must be
        supplied explicitly, and domain must be resolved from fqdn (mirroring
        the frontend's NetBox-backed creation view), or form.save() raises
        an IntegrityError (regression test for both).
        """
        # Arrange
        url = reverse("api:remotepowerdevice_add")
        data = {
            "form": {
                "fqdn": "new-rpd.example.our-org.tld",
                "mac": "aa:bb:cc:dd:ee:05",
                "username": "admin",
                "password": "secret",
                "fence_agent": self.fence_agent.id,
                "url": "http://new-rpd.example/",
                "architecture": 1,
            }
        }

        # Act
        response = self.client.post(url, data, format="json")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        json_response = json.loads(response.content)
        self.assertIsNone(json_response.get("data", {}).get("type"))
        device = RemotePowerDevice.objects.get(fqdn="new-rpd.example.our-org.tld")
        self.assertEqual(device.domain.name, "example.our-org.tld")
        self.assertEqual(device.architecture_id, 1)


class AddEnclosureBMCTest(APITestCase):
    """
    Test the routes that add a BMC to an enclosure.
    """

    fixtures = ["orthos2/api/fixtures/commands/add_bmc_post.json"]

    def setUp(self) -> None:
        self.superuser = User.objects.create_superuser(
            username="superuser", email="super@orthos2.test", password="12345"
        )
        self.regular_user = User.objects.create_user(
            username="user", email="user@orthos2.test", password="12345"
        )
        self.enclosure = Enclosure.objects.create(name="AcmeEnclosure")
        self.agent = RemotePowerType.objects.get(name="ipmilanplus")

    def _auth(self, user: User) -> None:
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token.key)

    def _post(self, name: str, fqdn: str, mac: str, **extra: object) -> Any:
        form = {
            "fqdn": fqdn,
            "mac": mac,
            "username": "",
            "password": "",
            "fence_agent": self.agent.id,
        }
        form.update(extra)
        url = reverse("api:enclosurebmc_add_post", kwargs={"name": name})
        return self.client.post(url, {"form": form}, format="json")

    def test_add_enclosure_bmc_superuser(self) -> None:
        self._auth(self.superuser)

        response = self._post(
            "AcmeEnclosure", "fsp1.testing.suse.de", "aa:bb:cc:dd:ee:11"
        )
        self._post("AcmeEnclosure", "fsp2.testing.suse.de", "aa:bb:cc:dd:ee:12")

        self.assertEqual(response.json()["data"]["message"], "Ok.")
        bmc = BMC.objects.get(fqdn="fsp1.testing.suse.de")
        self.assertEqual(bmc.enclosure, self.enclosure)
        self.assertIsNone(bmc.machine)
        self.assertTrue(bmc.primary)
        self.assertFalse(BMC.objects.get(fqdn="fsp2.testing.suse.de").primary)

    def test_add_enclosure_bmc_get_returns_form(self) -> None:
        self._auth(self.superuser)

        response = self.client.get(
            reverse("api:enclosurebmc_add_get"), {"name": "AcmeEnclosure"}
        )

        data = response.json()
        self.assertEqual(data["header"]["type"], "INPUT")
        self.assertEqual(data["data"]["fqdn"]["type"], "STRING")

    def test_add_enclosure_bmc_non_superuser_rejected(self) -> None:
        self._auth(self.regular_user)

        get_response = self.client.get(
            reverse("api:enclosurebmc_add_get"), {"name": "AcmeEnclosure"}
        )
        post_response = self._post(
            "AcmeEnclosure", "fsp1.testing.suse.de", "aa:bb:cc:dd:ee:11"
        )

        for response in (get_response, post_response):
            self.assertEqual(response.json()["header"]["type"], "MESSAGE")
            self.assertIn("superuser", response.json()["data"]["message"].lower())
        self.assertFalse(BMC.objects.exists())

    def test_add_enclosure_bmc_unknown_enclosure(self) -> None:
        self._auth(self.superuser)

        get_response = self.client.get(
            reverse("api:enclosurebmc_add_get"), {"name": "Missing"}
        )
        post_response = self._post(
            "Missing", "fsp1.testing.suse.de", "aa:bb:cc:dd:ee:11"
        )

        for response in (get_response, post_response):
            self.assertEqual(
                response.json()["data"]["message"],
                "Enclosure 'Missing' does not exist!",
            )
        self.assertFalse(BMC.objects.exists())
