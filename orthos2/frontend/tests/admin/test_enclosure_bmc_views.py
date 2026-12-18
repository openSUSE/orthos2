"""
Tests for the frontend views that manage the BMCs of an enclosure.
"""

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orthos2.data.models import (
    BMC,
    Enclosure,
    Machine,
    RemotePower,
    RemotePowerType,
    System,
)


class EnclosureBMCViewTestCase(TestCase):
    fixtures = [
        "orthos2/utils/tests/fixtures/machines.json",
        "orthos2/data/fixtures/tests/test_serverconfig_domainending.json",
        "orthos2/frontend/tests/user/fixtures/users.json",
    ]

    def setUp(self) -> None:
        self.fence_agent = RemotePowerType.objects.get(name="ipmilanplus")
        System.objects.filter(name="BareMetal").update(allowBMC=True)
        self.enclosure = Enclosure.objects.get(name="test")
        self.machine = Machine.objects.get(fqdn="cobbler.orthos2.test")
        self.machine.bmcs.all().delete()
        RemotePower.objects.all().delete()
        self.enclosure_url = reverse(
            "frontend:enclosure_detail", kwargs={"id": self.enclosure.pk}
        )
        self.superuser = User.objects.get(username="superuser")

    def _new_bmc(self, suffix: str) -> BMC:
        bmc = BMC(
            enclosure=self.enclosure,
            fqdn=f"fsp-{suffix}.orthos2.test",
            mac=f"AA:BB:CC:EE:00:{suffix}",
            fence_agent=self.fence_agent,
        )
        bmc.save()
        return bmc

    def _form_data(self, suffix: str = "01") -> dict[str, object]:
        return {
            "fqdn": f"fsp-{suffix}.orthos2.test",
            "mac": f"AA:BB:CC:EE:00:{suffix}",
            "username": "",
            "password": "",
            "fence_agent": self.fence_agent.pk,
        }


class EnclosureBMCViewTest(EnclosureBMCViewTestCase):
    def test_superuser_adds_enclosure_bmc(self) -> None:
        self.client.force_login(self.superuser)
        url = reverse("frontend:enclosure_bmc_add", kwargs={"id": self.enclosure.pk})

        response = self.client.get(url)
        assert response.status_code == 200

        response = self.client.post(url, self._form_data())

        assert response.status_code == 302
        assert response.url == self.enclosure_url  # type: ignore[attr-defined]
        bmc = BMC.objects.get(fqdn="fsp-01.orthos2.test")
        assert bmc.enclosure == self.enclosure
        assert bmc.machine is None
        assert bmc.primary

    def test_superuser_edits_enclosure_bmc(self) -> None:
        bmc = self._new_bmc("01")
        self.client.force_login(self.superuser)
        url = reverse(
            "frontend:enclosure_bmc_edit",
            kwargs={"id": self.enclosure.pk, "bmc_id": bmc.pk},
        )

        response = self.client.get(url)
        assert response.status_code == 200
        data = self._form_data()
        data["mac"] = "AA:BB:CC:EE:00:09"
        response = self.client.post(url, data)

        assert response.status_code == 302
        assert response.url == self.enclosure_url  # type: ignore[attr-defined]
        bmc.refresh_from_db()
        assert bmc.mac == "AA:BB:CC:EE:00:09"
        assert bmc.enclosure == self.enclosure

    def test_superuser_deletes_enclosure_bmc(self) -> None:
        bmc = self._new_bmc("01")
        self.client.force_login(self.superuser)
        url = reverse(
            "frontend:enclosure_bmc_delete",
            kwargs={"id": self.enclosure.pk, "bmc_id": bmc.pk},
        )

        response = self.client.get(url)
        assert response.status_code == 200
        response = self.client.post(url)

        assert response.status_code == 302
        assert response.url == self.enclosure_url  # type: ignore[attr-defined]
        assert not BMC.objects.filter(pk=bmc.pk).exists()

    def test_superuser_makes_enclosure_bmc_primary(self) -> None:
        first = self._new_bmc("01")
        second = self._new_bmc("02")
        self.client.force_login(self.superuser)
        url = reverse(
            "frontend:enclosure_bmc_make_primary",
            kwargs={"id": self.enclosure.pk, "bmc_id": second.pk},
        )

        assert self.client.get(url).status_code == 405
        response = self.client.post(url)

        assert response.status_code == 302
        assert response.url == self.enclosure_url  # type: ignore[attr-defined]
        first.refresh_from_db()
        second.refresh_from_db()
        assert second.primary
        assert not first.primary

    def test_non_superuser_forbidden(self) -> None:
        bmc = self._new_bmc("01")
        self.client.force_login(User.objects.get(username="user"))
        kwargs = {"id": self.enclosure.pk, "bmc_id": bmc.pk}

        add = reverse("frontend:enclosure_bmc_add", kwargs={"id": self.enclosure.pk})
        assert self.client.get(add).status_code == 403
        assert self.client.post(add, self._form_data("02")).status_code == 403
        edit = reverse("frontend:enclosure_bmc_edit", kwargs=kwargs)
        assert self.client.get(edit).status_code == 403
        assert self.client.post(edit, self._form_data()).status_code == 403
        delete = reverse("frontend:enclosure_bmc_delete", kwargs=kwargs)
        assert self.client.get(delete).status_code == 403
        assert self.client.post(delete).status_code == 403
        primary = reverse("frontend:enclosure_bmc_make_primary", kwargs=kwargs)
        assert self.client.post(primary).status_code == 403
        assert BMC.objects.filter(enclosure=self.enclosure).count() == 1

    def test_bmc_of_another_enclosure_is_not_found(self) -> None:
        bmc = self._new_bmc("01")
        other = Enclosure.objects.create(name="other")
        self.client.force_login(self.superuser)
        kwargs = {"id": other.pk, "bmc_id": bmc.pk}

        assert (
            self.client.get(
                reverse("frontend:enclosure_bmc_edit", kwargs=kwargs)
            ).status_code
            == 404
        )
        assert (
            self.client.post(
                reverse("frontend:enclosure_bmc_delete", kwargs=kwargs)
            ).status_code
            == 404
        )
        assert BMC.objects.filter(pk=bmc.pk).exists()

    def test_enclosure_page_lists_bmcs(self) -> None:
        bmc = self._new_bmc("01")
        second = self._new_bmc("02")
        self.client.force_login(self.superuser)

        response = self.client.get(self.enclosure_url)

        assert response.status_code == 200
        self.assertContains(response, bmc.fqdn)
        self.assertContains(response, second.fqdn)
        self.assertContains(
            response,
            reverse("frontend:enclosure_bmc_add", kwargs={"id": self.enclosure.pk}),
        )
        self.assertContains(
            response,
            reverse(
                "frontend:enclosure_bmc_edit",
                kwargs={"id": self.enclosure.pk, "bmc_id": second.pk},
            ),
        )
        self.assertContains(
            response,
            reverse(
                "frontend:enclosure_bmc_make_primary",
                kwargs={"id": self.enclosure.pk, "bmc_id": second.pk},
            ),
        )
        self.assertNotContains(
            response,
            reverse(
                "frontend:enclosure_bmc_make_primary",
                kwargs={"id": self.enclosure.pk, "bmc_id": bmc.pk},
            ),
        )

    def test_machine_page_marks_enclosure_bmc(self) -> None:
        bmc = self._new_bmc("01")
        self.client.force_login(self.superuser)

        response = self.client.get(
            reverse("frontend:networkinterfaces", kwargs={"id": self.machine.pk})
        )

        assert response.status_code == 200
        self.assertContains(response, bmc.fqdn)
        self.assertContains(response, "Enclosure")
        self.assertContains(response, self.enclosure_url)
        self.assertNotContains(response, reverse("frontend:edit_bmc", args=[bmc.pk]))
        self.assertNotContains(response, reverse("frontend:delete_bmc", args=[bmc.pk]))

    def test_generic_bmc_views_redirect_to_enclosure_for_enclosure_bmc(self) -> None:
        first = self._new_bmc("01")
        second = self._new_bmc("02")
        self.client.force_login(self.superuser)

        response = self.client.post(
            reverse("frontend:edit_bmc", args=[first.pk]), self._form_data()
        )
        assert response.status_code == 302
        assert response.url == self.enclosure_url  # type: ignore[attr-defined]

        response = self.client.post(
            reverse("frontend:make_bmc_primary", args=[second.pk])
        )
        assert response.status_code == 302
        assert response.url == self.enclosure_url  # type: ignore[attr-defined]

        response = self.client.post(reverse("frontend:delete_bmc", args=[second.pk]))
        assert response.status_code == 302
        assert response.url == self.enclosure_url  # type: ignore[attr-defined]
