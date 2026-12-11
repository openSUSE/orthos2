"""Tests for the admin-only TaskResult views."""

import uuid

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orthos2.taskmanager.models import SingleTask, TaskResult


class _Base(TestCase):
    fixtures = ["orthos2/frontend/tests/user/fixtures/users.json"]

    def login(self, name: str) -> None:
        self.client.force_login(User.objects.get(username=name))


class TaskResultListViewTest(_Base):
    def setUp(self) -> None:
        TaskResult.objects.create(
            task_name="AcmeTask", state=TaskResult.State.SUCCEEDED
        )
        TaskResult.objects.create(task_name="OtherTask", state=TaskResult.State.FAILED)

    def test_unauthenticated_redirects_to_login(self) -> None:
        response = self.client.get(reverse("frontend:taskresults"))
        assert response.status_code == 302
        assert "login" in response.url.lower()  # type: ignore[attr-defined]

    def test_regular_user_is_forbidden(self) -> None:
        self.login("user")
        assert self.client.get(reverse("frontend:taskresults")).status_code == 403

    def test_superuser_lists_results(self) -> None:
        self.login("superuser")
        response = self.client.get(reverse("frontend:taskresults"))
        assert response.status_code == 200
        assert b"AcmeTask" in response.content
        assert b"OtherTask" in response.content

    def test_filter_by_state(self) -> None:
        self.login("superuser")
        response = self.client.get(reverse("frontend:taskresults"), {"state": "failed"})
        assert b"OtherTask" in response.content
        assert b"AcmeTask" not in response.content

    def test_filter_by_task_name(self) -> None:
        self.login("superuser")
        response = self.client.get(reverse("frontend:taskresults"), {"task": "Acme"})
        assert b"AcmeTask" in response.content
        assert b"OtherTask" not in response.content

    def test_invalid_state_filter_is_ignored(self) -> None:
        self.login("superuser")
        response = self.client.get(reverse("frontend:taskresults"), {"state": "bogus"})
        assert response.status_code == 200
        assert b"AcmeTask" in response.content


class TaskResultDetailViewTest(_Base):
    def setUp(self) -> None:
        self.taskresult = TaskResult.objects.create(
            task_name="AcmeTask",
            state=TaskResult.State.FAILED,
            result={"action": "on"},
            error="<script>alert(1)</script>",
        )

    def url(self, pk: object = None) -> str:
        return reverse(
            "frontend:taskresult_detail", kwargs={"pk": pk or self.taskresult.pk}
        )

    def test_unauthenticated_redirects_to_login(self) -> None:
        assert self.client.get(self.url()).status_code == 302

    def test_regular_user_is_forbidden(self) -> None:
        self.login("user")
        assert self.client.get(self.url()).status_code == 403

    def test_superuser_sees_detail_and_escaped_error(self) -> None:
        self.login("superuser")
        response = self.client.get(self.url())
        assert response.status_code == 200
        assert b"AcmeTask" in response.content
        assert b"&quot;action&quot;: &quot;on&quot;" in response.content
        assert b"<script>alert(1)</script>" not in response.content
        assert b"&lt;script&gt;" in response.content

    def test_unknown_id_is_404(self) -> None:
        self.login("superuser")
        assert self.client.get(self.url(uuid.uuid4())).status_code == 404

    def test_links_pending_singletask(self) -> None:
        singletask = SingleTask.objects.create(
            name="AcmeTask", module="m", result=self.taskresult
        )
        self.login("superuser")
        response = self.client.get(self.url())
        assert (
            reverse("frontend:singletask_detail", kwargs={"id": singletask.pk})
            in response.content.decode()
        )


class DeleteTaskResultViewTest(_Base):
    def setUp(self) -> None:
        self.taskresult = TaskResult.objects.create(task_name="AcmeTask")
        self.url = reverse(
            "frontend:delete_taskresult", kwargs={"pk": self.taskresult.pk}
        )

    def test_unauthenticated_redirects_to_login(self) -> None:
        assert self.client.get(self.url).status_code == 302

    def test_regular_user_is_forbidden_and_cannot_delete(self) -> None:
        self.login("user")
        assert self.client.get(self.url).status_code == 403
        assert self.client.post(self.url).status_code == 403
        assert TaskResult.objects.filter(pk=self.taskresult.pk).exists()

    def test_superuser_get_shows_confirmation(self) -> None:
        self.login("superuser")
        response = self.client.get(self.url)
        assert response.status_code == 200
        assert b"AcmeTask" in response.content
        assert TaskResult.objects.filter(pk=self.taskresult.pk).exists()

    def test_superuser_post_deletes(self) -> None:
        self.login("superuser")
        response = self.client.post(self.url)
        assert response.status_code == 302
        assert not TaskResult.objects.filter(pk=self.taskresult.pk).exists()

    def test_delete_keeps_pending_singletask(self) -> None:
        singletask = SingleTask.objects.create(
            name="AcmeTask", module="m", result=self.taskresult
        )
        self.login("superuser")
        self.client.post(self.url)
        singletask.refresh_from_db()
        assert singletask.result_id is None
