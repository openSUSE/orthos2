"""Tests for the BMC Edit/Delete API commands."""

import json

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from orthos2.data.models import BMC, Enclosure, Machine, RemotePowerType
from orthos2.taskmanager.models import SingleTask


class BMCCommandTestCase(APITestCase):
    fixtures = ["orthos2/utils/tests/fixtures/machines.json"]

    def setUp(self) -> None:
        self.superuser = User.objects.create_superuser(
            username="superuser", email="super@orthos2.test", password="secret"
        )
        self.regular_user = User.objects.create_user(
            username="user", email="user@orthos2.test", password="secret"
        )
        superuser_token, _ = Token.objects.get_or_create(user=self.superuser)
        self.superuser_token = superuser_token.key
        regular_token, _ = Token.objects.get_or_create(user=self.regular_user)
        self.regular_user_token = regular_token.key

        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        # Machine pk=1 (cobbler.orthos2.test) has a BMC ("my-bmc.foo.lan") in the fixture.
        self.machine = Machine.objects.get(pk=1)
        self.bmc = BMC.objects.get(machine=self.machine, primary=True)

    def _auth_superuser(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION="Token " + self.superuser_token)

    def _auth_regular(self) -> None:
        self.client.credentials(HTTP_AUTHORIZATION="Token " + self.regular_user_token)


class EditBMCTest(BMCCommandTestCase):
    def test_unauthenticated_returns_auth_required(self) -> None:
        url = reverse("api:bmc_edit")
        response = self.client.get(url, {"id": self.bmc.pk})
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "AUTHREQUIRED"

    def test_get_returns_input_form(self) -> None:
        self._auth_superuser()
        url = reverse("api:bmc_edit")
        response = self.client.get(url, {"id": self.bmc.pk})
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "INPUT"

    def test_get_no_bmc_returns_error(self) -> None:
        url = reverse("api:bmc_edit")
        self._auth_superuser()
        response = self.client.get(url, {"id": 9999})
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "MESSAGE"

    def test_regular_user_post_is_rejected(self) -> None:
        self._auth_regular()
        url = reverse("api:bmc_edit")
        response = self.client.post(
            url,
            {
                "form": {
                    "id": self.bmc.pk,
                    "fqdn": self.bmc.fqdn,
                    "mac": "AA:BB:CC:DD:EE:05",
                    "username": "",
                    "password": "",
                    "fence_agent": self.fence_agent.pk,
                }
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "MESSAGE"
        assert "superuser" in data["data"]["message"].lower()
        self.bmc.refresh_from_db()
        assert self.bmc.mac != "AA:BB:CC:DD:EE:05"

    def test_superuser_post_updates_bmc(self) -> None:
        self._auth_superuser()
        url = reverse("api:bmc_edit")
        response = self.client.post(
            url,
            {
                "form": {
                    "id": self.bmc.pk,
                    "fqdn": self.bmc.fqdn,
                    "mac": "AA:BB:CC:DD:EE:05",
                    "username": "",
                    "password": "",
                    "fence_agent": self.fence_agent.pk,
                }
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        self.bmc.refresh_from_db()
        assert self.bmc.mac == "AA:BB:CC:DD:EE:05"

    def test_superuser_post_no_bmc_returns_error(self) -> None:
        self._auth_superuser()
        url = reverse("api:bmc_edit")
        response = self.client.post(
            url,
            {
                "form": {
                    "id": 9999,
                    "fqdn": self.bmc.fqdn,
                    "mac": "AA:BB:CC:DD:EE:05",
                    "username": "",
                    "password": "",
                    "fence_agent": self.fence_agent.pk,
                }
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "MESSAGE"

    def test_superuser_post_username_without_password_returns_error(self) -> None:
        self._auth_superuser()
        url = reverse("api:bmc_edit")
        response = self.client.post(
            url,
            {
                "form": {
                    "id": self.bmc.pk,
                    "fqdn": self.bmc.fqdn,
                    "mac": "AA:BB:CC:DD:EE:05",
                    "username": "root",
                    "password": "",
                    "fence_agent": self.fence_agent.pk,
                }
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "MESSAGE"
        self.bmc.refresh_from_db()
        assert self.bmc.mac != "AA:BB:CC:DD:EE:05"


class MultipleBMCTest(BMCCommandTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.second = BMC(
            machine=self.machine,
            fqdn="second-bmc.orthos2.test",
            mac="AA:BB:CC:DD:EE:02",
            fence_agent=self.fence_agent,
        )
        self.second.save()

    def _edit(self, bmc: BMC, **extra: object) -> None:
        self._auth_superuser()
        form = {
            "id": bmc.pk,
            "fqdn": bmc.fqdn,
            "mac": bmc.mac or "AA:BB:CC:DD:EE:07",
            "username": "",
            "password": "",
            "fence_agent": self.fence_agent.pk,
        }
        form.update(extra)
        response = self.client.post(
            reverse("api:bmc_edit"), {"form": form}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK
        assert json.loads(response.content)["data"]["message"] == "Ok."

    def test_get_offers_primary_flag(self) -> None:
        self._auth_superuser()
        response = self.client.get(reverse("api:bmc_edit"), {"id": self.second.pk})
        data = json.loads(response.content)
        assert data["header"]["type"] == "INPUT"
        assert data["data"]["primary"]["type"] == "BOOLEAN"
        assert data["data"]["primary"]["initial"] == "n"

    def test_edit_with_primary_promotes_bmc(self) -> None:
        self._edit(self.second, primary=True)

        self.second.refresh_from_db()
        self.bmc.refresh_from_db()
        assert self.second.primary
        assert not self.bmc.primary

    def test_edit_with_primary_updates_cobbler(self) -> None:
        SingleTask.objects.all().delete()

        self._edit(self.second, primary=True)

        assert SingleTask.objects.filter(
            name="UpdateCobblerMachine",
            arguments=json.dumps([[self.machine.fqdn_domain_id, self.machine.pk], {}]),
        ).exists()

    def test_edit_primary_without_flag_keeps_it_primary(self) -> None:
        self._edit(self.bmc)

        self.bmc.refresh_from_db()
        self.second.refresh_from_db()
        assert self.bmc.primary
        assert not self.second.primary

    def test_delete_primary_promotes_remaining_bmc(self) -> None:
        self._auth_superuser()
        response = self.client.post(
            reverse("api:bmc_delete"), {"form": {"fqdn": self.bmc.fqdn}}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK
        self.second.refresh_from_db()
        assert self.second.primary


class DeleteBMCTest(BMCCommandTestCase):
    def test_unauthenticated_returns_auth_required(self) -> None:
        url = reverse("api:bmc_delete")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "AUTHREQUIRED"

    def test_get_returns_input_form(self) -> None:
        self._auth_superuser()
        url = reverse("api:bmc_delete")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "INPUT"

    def test_regular_user_post_is_rejected(self) -> None:
        self._auth_regular()
        url = reverse("api:bmc_delete")
        response = self.client.post(
            url, {"form": {"fqdn": self.bmc.fqdn}}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "MESSAGE"
        assert "superuser" in data["data"]["message"].lower()
        assert BMC.objects.filter(pk=self.bmc.pk).exists()

    def test_superuser_post_deletes_bmc(self) -> None:
        self._auth_superuser()
        url = reverse("api:bmc_delete")
        response = self.client.post(
            url, {"form": {"fqdn": self.bmc.fqdn}}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "TABLE"
        assert not BMC.objects.filter(pk=self.bmc.pk).exists()

    def test_superuser_post_unknown_fqdn_returns_error(self) -> None:
        self._auth_superuser()
        url = reverse("api:bmc_delete")
        response = self.client.post(
            url, {"form": {"fqdn": "does-not-exist.orthos2.test"}}, format="json"
        )
        assert response.status_code == status.HTTP_200_OK
        data = json.loads(response.content)
        assert data["header"]["type"] == "MESSAGE"


class EnclosureBMCTest(BMCCommandTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enclosure = Enclosure.objects.create(name="AcmeEnclosure")
        self.enclosure_bmc = BMC(
            enclosure=self.enclosure,
            fqdn="fsp1.orthos2.test",
            mac="AA:BB:CC:DD:EE:21",
            fence_agent=self.fence_agent,
        )
        self.enclosure_bmc.save()
        self.second = BMC(
            enclosure=self.enclosure,
            fqdn="fsp2.orthos2.test",
            mac="AA:BB:CC:DD:EE:22",
            fence_agent=self.fence_agent,
        )
        self.second.save()

    def _edit(self, bmc: BMC, **extra: object) -> object:
        form = {
            "id": bmc.pk,
            "fqdn": bmc.fqdn,
            "mac": bmc.mac,
            "username": "",
            "password": "",
            "fence_agent": self.fence_agent.pk,
        }
        form.update(extra)
        return self.client.post(reverse("api:bmc_edit"), {"form": form}, format="json")

    def test_edit_enclosure_bmc(self) -> None:
        self._auth_superuser()

        response = self._edit(self.second, fqdn="fsp3.orthos2.test", primary=True)

        assert json.loads(response.content)["data"]["message"] == "Ok."  # type: ignore[attr-defined]
        self.second.refresh_from_db()
        self.enclosure_bmc.refresh_from_db()
        assert self.second.fqdn == "fsp3.orthos2.test"
        assert self.second.primary
        assert self.second.enclosure == self.enclosure
        assert self.second.machine is None
        assert not self.enclosure_bmc.primary

    def test_edit_enclosure_bmc_get_returns_form(self) -> None:
        self._auth_superuser()

        response = self.client.get(reverse("api:bmc_edit"), {"id": self.second.pk})

        data = json.loads(response.content)
        assert data["header"]["type"] == "INPUT"
        assert data["data"]["fqdn"]["initial"] == "fsp2.orthos2.test"

    def test_edit_enclosure_bmc_non_superuser_rejected(self) -> None:
        self._auth_regular()

        response = self._edit(self.second, fqdn="fsp3.orthos2.test")

        assert "superuser" in json.loads(response.content)["data"]["message"].lower()  # type: ignore[attr-defined]
        self.second.refresh_from_db()
        assert self.second.fqdn == "fsp2.orthos2.test"

    def test_delete_enclosure_bmc(self) -> None:
        self._auth_superuser()

        response = self.client.post(
            reverse("api:bmc_delete"),
            {"form": {"fqdn": self.enclosure_bmc.fqdn}},
            format="json",
        )

        assert response.status_code == status.HTTP_200_OK
        assert not BMC.objects.filter(fqdn="fsp1.orthos2.test").exists()
        self.second.refresh_from_db()
        assert self.second.primary

    def test_delete_enclosure_bmc_non_superuser_rejected(self) -> None:
        self._auth_regular()

        self.client.post(
            reverse("api:bmc_delete"),
            {"form": {"fqdn": self.enclosure_bmc.fqdn}},
            format="json",
        )

        assert BMC.objects.filter(fqdn="fsp1.orthos2.test").exists()
