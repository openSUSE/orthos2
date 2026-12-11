"""Tests for the asynchronous power cycle AJAX views."""

import json
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from orthos2.data.models import Architecture, Machine, System
from orthos2.taskmanager.models import SingleTask, TaskResult


class PowerAjaxTest(TestCase):
    fixtures = [
        "orthos2/data/fixtures/tests/test_domain_orthos2test.json",
        "orthos2/frontend/tests/user/fixtures/users.json",
    ]

    def setUp(self) -> None:
        self.machine = Machine.objects.create(
            fqdn="testmachine.orthos2.test",
            system=System.objects.get(name="BareMetal"),
            architecture=Architecture.objects.get(name="x86_64"),
        )
        self.superuser = User.objects.get(username="superuser")
        self.user = User.objects.get(username="user")
        patcher = patch.object(Machine, "has_remotepower", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def power_url(self) -> str:
        return reverse("frontend:ajax_powercycle", args=[self.machine.pk])

    def poll_url(self, task_id: object) -> str:
        return reverse("frontend:ajax_task_result", args=[task_id])

    def test_powercycle_rejects_get(self) -> None:
        self.client.force_login(self.superuser)
        response = self.client.get(self.power_url(), {"action": "reboot"})
        assert response.status_code == 405
        assert not TaskResult.objects.exists()

    def test_powercycle_requires_login(self) -> None:
        response = self.client.post(self.power_url(), {"action": "reboot"})
        assert response.status_code == 302
        assert not TaskResult.objects.exists()

    def test_powercycle_requires_csrf_token(self) -> None:
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.superuser)
        response = client.post(self.power_url(), {"action": "reboot"})
        assert response.status_code == 403
        assert not TaskResult.objects.exists()

    def test_powercycle_queues_and_returns_task_id(self) -> None:
        self.client.force_login(self.superuser)
        with patch.object(Machine, "powercycle") as powercycle:
            response = self.client.post(self.power_url(), {"action": "reboot"})

        powercycle.assert_not_called()
        payload = json.loads(response.content)
        assert payload["cls"] == "info"
        result = TaskResult.objects.get(pk=payload["task_id"])
        assert result.user == self.superuser
        assert SingleTask.objects.get().result_id == result.pk

    def test_powercycle_unknown_action_reports_error(self) -> None:
        self.client.force_login(self.superuser)
        response = self.client.post(self.power_url(), {"action": "explode"})
        payload = json.loads(response.content)
        assert payload["cls"] == "danger"
        assert "task_id" not in payload

    def test_powercycle_denied_for_non_owner(self) -> None:
        self.client.force_login(self.user)
        response = self.client.post(self.power_url(), {"action": "reboot"})
        payload = json.loads(response.content)
        assert payload["cls"] == "danger"
        assert not TaskResult.objects.exists()

    def test_poll_pending(self) -> None:
        result = TaskResult.objects.create(
            task_name="MachinePowercycle", user=self.user
        )
        self.client.force_login(self.user)

        payload = json.loads(self.client.get(self.poll_url(result.pk)).content)

        assert payload["done"] is False
        assert payload["state"] == "queued"

    def test_poll_success_message(self) -> None:
        result = TaskResult.objects.create(
            task_name="MachinePowercycle",
            user=self.user,
            state=TaskResult.State.SUCCEEDED,
            result={"action": "status", "status": "on"},
        )
        self.client.force_login(self.user)

        payload = json.loads(self.client.get(self.poll_url(result.pk)).content)

        assert payload["done"] is True
        assert payload["cls"] == "info"
        assert payload["message"] == "Status: On"

    def test_poll_failure_message_is_html_escaped(self) -> None:
        result = TaskResult.objects.create(
            task_name="MachinePowercycle",
            user=self.user,
            state=TaskResult.State.FAILED,
            error="<img src=x onerror=alert(1)>",
        )
        self.client.force_login(self.user)

        payload = json.loads(self.client.get(self.poll_url(result.pk)).content)

        assert payload["cls"] == "danger"
        assert "<img" not in payload["message"]
        assert "&lt;img" in payload["message"]

    def test_poll_failure_message_is_single_line(self) -> None:
        result = TaskResult.objects.create(
            task_name="MachinePowercycle",
            user=self.user,
            state=TaskResult.State.FAILED,
            error="first line\nsecond \\ line",
        )
        self.client.force_login(self.user)

        payload = json.loads(self.client.get(self.poll_url(result.pk)).content)

        assert "\n" not in payload["message"]
        assert "second" in payload["message"]

    def test_poll_other_users_result_is_404(self) -> None:
        result = TaskResult.objects.create(
            task_name="MachinePowercycle", user=self.superuser
        )
        self.client.force_login(self.user)
        assert self.client.get(self.poll_url(result.pk)).status_code == 404

    def test_poll_superuser_can_see_foreign_result(self) -> None:
        result = TaskResult.objects.create(
            task_name="MachinePowercycle", user=self.user
        )
        self.client.force_login(self.superuser)
        assert self.client.get(self.poll_url(result.pk)).status_code == 200

    def test_poll_unknown_is_404(self) -> None:
        self.client.force_login(self.superuser)
        assert self.client.get(self.poll_url(uuid.uuid4())).status_code == 404

    def test_poll_requires_login(self) -> None:
        result = TaskResult.objects.create(task_name="x", user=self.user)
        assert self.client.get(self.poll_url(result.pk)).status_code == 302
