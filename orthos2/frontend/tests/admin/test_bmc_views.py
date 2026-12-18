"""Tests for the BMC CRUD frontend views."""

import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orthos2.data.models import BMC, Machine, RemotePowerType
from orthos2.taskmanager.models import SingleTask


class BMCViewTestCase(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/frontend/tests/user/fixtures/users.json",
    ]

    def setUp(self) -> None:
        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        # Machine pk=1 (cobbler.orthos2.test) has a BMC ("my-bmc.foo.lan") in the fixture.
        self.machine = Machine.objects.get(pk=1)
        self.bmc = BMC.objects.get(machine=self.machine, primary=True)


class NewBMCViewTest(BMCViewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.bmc.delete()

    def test_unauthenticated_get_redirects_to_login(self) -> None:
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})
        response = self.client.get(url)
        assert response.status_code == 302
        assert "login" in response.url.lower()  # type: ignore[attr-defined]

    def test_regular_user_get_is_forbidden(self) -> None:
        self.client.force_login(User.objects.get(username="user"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})
        response = self.client.get(url)
        assert response.status_code == 403

    def test_superuser_get_shows_form(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})
        response = self.client.get(url)
        assert response.status_code == 200
        self.assertContains(response, "Cancel")
        self.assertContains(
            response,
            reverse("frontend:networkinterfaces", kwargs={"id": self.machine.pk}),
        )

    def test_superuser_post_creates_bmc(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})
        response = self.client.post(
            url,
            {
                "fqdn": "new-bmc.orthos2.test",
                "mac": "AA:BB:CC:DD:EE:01",
                "username": "",
                "password": "",
                "fence_agent": self.fence_agent.pk,
            },
        )
        assert response.status_code == 302
        assert BMC.objects.filter(machine=self.machine).exists()
        # Creating a BMC auto-creates a matching remote power for the machine.
        self.machine.refresh_from_db()
        assert self.machine.has_remotepower()

    def test_regular_user_post_does_not_create_bmc(self) -> None:
        self.client.force_login(User.objects.get(username="user"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})
        response = self.client.post(
            url,
            {
                "fqdn": "new-bmc.orthos2.test",
                "mac": "AA:BB:CC:DD:EE:01",
                "username": "",
                "password": "",
                "fence_agent": self.fence_agent.pk,
            },
        )
        assert response.status_code == 403
        assert not BMC.objects.filter(machine=self.machine).exists()

    def test_superuser_post_username_without_password_shows_error(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})
        response = self.client.post(
            url,
            {
                "fqdn": "new-bmc.orthos2.test",
                "mac": "AA:BB:CC:DD:EE:01",
                "username": "root",
                "password": "",
                "fence_agent": self.fence_agent.pk,
            },
        )
        assert response.status_code == 200
        assert not BMC.objects.filter(machine=self.machine).exists()

    def test_superuser_post_password_without_username_creates_bmc(self) -> None:
        # Arrange
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})

        # Act
        response = self.client.post(
            url,
            {
                "fqdn": "new-bmc.orthos2.test",
                "mac": "AA:BB:CC:DD:EE:01",
                "username": "",
                "password": "secret",
                "fence_agent": self.fence_agent.pk,
            },
        )

        # Assert
        assert response.status_code == 302
        bmc = BMC.objects.get(machine=self.machine)
        assert bmc.username == ""
        assert bmc.password == "secret"

    def test_superuser_get_marks_username_optional(self) -> None:
        # Arrange
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})

        # Act
        response = self.client.get(url)

        # Assert
        self.assertContains(response, "Leave empty for BMCs that only use a password")


class BMCDetailedEditViewTest(BMCViewTestCase):
    def test_unauthenticated_get_redirects_to_login(self) -> None:
        url = reverse("frontend:edit_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.get(url)
        assert response.status_code == 302
        assert "login" in response.url.lower()  # type: ignore[attr-defined]

    def test_regular_user_get_is_forbidden(self) -> None:
        self.client.force_login(User.objects.get(username="user"))
        url = reverse("frontend:edit_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.get(url)
        assert response.status_code == 403

    def test_superuser_get_shows_form(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:edit_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.get(url)
        assert response.status_code == 200
        self.assertContains(response, "Cancel")
        self.assertContains(
            response,
            reverse("frontend:networkinterfaces", kwargs={"id": self.machine.pk}),
        )

    def test_superuser_post_updates_bmc(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:edit_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.post(
            url,
            {
                "fqdn": "edit-bmc.orthos2.test",
                "mac": "AA:BB:CC:DD:EE:03",
                "username": "",
                "password": "",
                "fence_agent": self.fence_agent.pk,
            },
        )
        assert response.status_code == 302
        self.bmc.refresh_from_db()
        assert self.bmc.mac == "AA:BB:CC:DD:EE:03"

    def test_regular_user_post_does_not_update_bmc(self) -> None:
        self.client.force_login(User.objects.get(username="user"))
        url = reverse("frontend:edit_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.post(
            url,
            {
                "fqdn": "edit-bmc.orthos2.test",
                "mac": "AA:BB:CC:DD:EE:03",
                "username": "",
                "password": "",
                "fence_agent": self.fence_agent.pk,
            },
        )
        assert response.status_code == 403
        self.bmc.refresh_from_db()
        assert self.bmc.mac == ""


class DeleteBMCViewTest(BMCViewTestCase):
    def test_unauthenticated_get_redirects_to_login(self) -> None:
        url = reverse("frontend:delete_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.get(url)
        assert response.status_code == 302
        assert "login" in response.url.lower()  # type: ignore[attr-defined]

    def test_regular_user_get_is_forbidden(self) -> None:
        self.client.force_login(User.objects.get(username="user"))
        url = reverse("frontend:delete_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.get(url)
        assert response.status_code == 403

    def test_superuser_get_shows_confirmation_page(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:delete_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.get(url)
        assert response.status_code == 200
        self.assertContains(response, "Cancel")
        self.assertContains(
            response,
            reverse("frontend:networkinterfaces", kwargs={"id": self.machine.pk}),
        )

    def test_superuser_post_deletes_bmc(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:delete_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.post(url)
        assert response.status_code == 302
        assert not BMC.objects.filter(pk=self.bmc.pk).exists()

    def test_regular_user_post_does_not_delete_bmc(self) -> None:
        self.client.force_login(User.objects.get(username="user"))
        url = reverse("frontend:delete_bmc", kwargs={"pk": self.bmc.pk})
        response = self.client.post(url)
        assert response.status_code == 403
        assert BMC.objects.filter(pk=self.bmc.pk).exists()


class MultipleBMCViewTest(BMCViewTestCase):
    """
    A machine can have more than one BMC; the first one is the primary BMC.
    """

    def _add_second_bmc(self) -> BMC:
        second = BMC(
            machine=self.machine,
            fqdn="second-bmc.orthos2.test",
            mac="AA:BB:CC:DD:EE:02",
            fence_agent=self.fence_agent,
        )
        second.save()
        return second

    def test_superuser_post_creates_second_bmc(self) -> None:
        self.client.force_login(User.objects.get(username="superuser"))
        url = reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk})
        response = self.client.post(
            url,
            {
                "fqdn": "second-bmc.orthos2.test",
                "mac": "AA:BB:CC:DD:EE:02",
                "username": "",
                "password": "",
                "fence_agent": self.fence_agent.pk,
            },
        )
        assert response.status_code == 302
        assert BMC.objects.filter(machine=self.machine).count() == 2
        second = BMC.objects.get(fqdn="second-bmc.orthos2.test")
        assert not second.primary
        assert self.machine.bmc == self.bmc

    def test_networkinterfaces_lists_all_bmcs_and_offers_add(self) -> None:
        second = self._add_second_bmc()
        self.client.force_login(User.objects.get(username="superuser"))
        response = self.client.get(
            reverse("frontend:networkinterfaces", kwargs={"id": self.machine.pk})
        )
        assert response.status_code == 200
        self.assertContains(
            response,
            reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk}),
        )
        self.assertContains(response, self.bmc.fqdn)
        self.assertContains(response, second.fqdn)
        self.assertContains(response, reverse("frontend:edit_bmc", args=[second.pk]))
        self.assertContains(response, reverse("frontend:delete_bmc", args=[second.pk]))
        # Only the non-primary BMC can be made primary.
        self.assertContains(
            response, reverse("frontend:make_bmc_primary", args=[second.pk])
        )
        self.assertNotContains(
            response, reverse("frontend:make_bmc_primary", args=[self.bmc.pk])
        )

    def test_regular_user_does_not_see_bmc_actions(self) -> None:
        second = self._add_second_bmc()
        self.client.force_login(User.objects.get(username="user"))
        response = self.client.get(
            reverse("frontend:networkinterfaces", kwargs={"id": self.machine.pk})
        )
        assert response.status_code == 200
        self.assertContains(response, second.fqdn)
        self.assertNotContains(
            response,
            reverse("frontend:new_bmc", kwargs={"machine_id": self.machine.pk}),
        )
        self.assertNotContains(
            response, reverse("frontend:make_bmc_primary", args=[second.pk])
        )

    def test_superuser_post_make_primary(self) -> None:
        second = self._add_second_bmc()
        self.client.force_login(User.objects.get(username="superuser"))
        response = self.client.post(
            reverse("frontend:make_bmc_primary", args=[second.pk])
        )
        assert response.status_code == 302
        assert response.url == reverse(  # type: ignore[attr-defined]
            "frontend:networkinterfaces", kwargs={"id": self.machine.pk}
        )
        second.refresh_from_db()
        self.bmc.refresh_from_db()
        assert second.primary
        assert not self.bmc.primary

    def test_make_primary_updates_cobbler(self) -> None:
        second = self._add_second_bmc()
        SingleTask.objects.all().delete()
        self.client.force_login(User.objects.get(username="superuser"))

        self.client.post(reverse("frontend:make_bmc_primary", args=[second.pk]))

        assert SingleTask.objects.filter(
            name="UpdateCobblerMachine",
            arguments=json.dumps([[self.machine.fqdn_domain_id, self.machine.pk], {}]),
        ).exists()

    def test_get_make_primary_is_not_allowed(self) -> None:
        second = self._add_second_bmc()
        self.client.force_login(User.objects.get(username="superuser"))
        response = self.client.get(
            reverse("frontend:make_bmc_primary", args=[second.pk])
        )
        assert response.status_code == 405
        second.refresh_from_db()
        assert not second.primary

    def test_regular_user_post_make_primary_is_forbidden(self) -> None:
        second = self._add_second_bmc()
        self.client.force_login(User.objects.get(username="user"))
        response = self.client.post(
            reverse("frontend:make_bmc_primary", args=[second.pk])
        )
        assert response.status_code == 403
        second.refresh_from_db()
        assert not second.primary

    def test_deleting_primary_promotes_remaining_bmc(self) -> None:
        second = self._add_second_bmc()
        self.client.force_login(User.objects.get(username="superuser"))
        response = self.client.post(
            reverse("frontend:delete_bmc", kwargs={"pk": self.bmc.pk})
        )
        assert response.status_code == 302
        second.refresh_from_db()
        assert second.primary
        assert self.machine.bmc == second
