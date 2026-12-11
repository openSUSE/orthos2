"""Tests for the asynchronous /powercycle API command and the /taskresult polling command."""

import json
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from orthos2.data.models import Architecture, Machine, System
from orthos2.taskmanager.models import SingleTask, TaskResult


class PowercycleApiTest(APITestCase):
    fixtures = ["orthos2/data/fixtures/tests/test_domain_orthos2test.json"]

    def setUp(self) -> None:
        self.machine = Machine.objects.create(
            fqdn="testmachine.orthos2.test",
            system=System.objects.get(name="BareMetal"),
            architecture=Architecture.objects.get(name="x86_64"),
        )
        self.root = User.objects.create_superuser("root", "r@x.test", "x")
        self.user = User.objects.create_user("alice", password="x")
        self.other = User.objects.create_user("bob", password="x")
        patcher = patch.object(Machine, "has_remotepower", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def auth(self, user: User) -> None:
        token, _ = Token.objects.get_or_create(user=user)
        self.client.credentials(HTTP_AUTHORIZATION="Token " + token.key)

    def powercycle(self, action: str = "reboot") -> dict:  # type: ignore[type-arg]
        response = self.client.get(
            reverse("api:powercycle"),
            {"fqdn": self.machine.fqdn, "action": action},
        )
        assert response.status_code == 200
        return json.loads(response.content)  # type: ignore[no-any-return]

    def poll(self, task_id: object) -> dict:  # type: ignore[type-arg]
        response = self.client.get(reverse("api:taskresult"), {"id": str(task_id)})
        assert response.status_code == 200
        return json.loads(response.content)  # type: ignore[no-any-return]

    def test_powercycle_returns_task_id_without_running_the_action(self) -> None:
        self.auth(self.root)
        with patch.object(Machine, "powercycle") as powercycle:
            body = self.powercycle()

        powercycle.assert_not_called()
        assert body["header"]["type"] == "TASKRESULT"
        assert body["data"]["state"] == "queued"
        result = TaskResult.objects.get(pk=body["data"]["task_id"])
        assert result.user == self.root
        assert SingleTask.objects.get().result_id == result.pk

    def test_powercycle_unauthenticated(self) -> None:
        body = self.powercycle()
        assert body["header"]["type"] == "AUTHREQUIRED"
        assert not TaskResult.objects.exists()

    def test_powercycle_unknown_action(self) -> None:
        self.auth(self.root)
        body = self.powercycle("explode")
        assert body["header"]["type"] == "MESSAGE"
        assert body["data"]["type"] == "ERROR"

    def test_powercycle_without_remotepower(self) -> None:
        self.auth(self.root)
        with patch.object(Machine, "has_remotepower", return_value=False):
            body = self.powercycle()
        assert body["data"]["type"] == "ERROR"
        assert not TaskResult.objects.exists()

    def test_powercycle_denied_for_unreserved_machine(self) -> None:
        self.auth(self.user)
        body = self.powercycle()
        assert body["data"]["type"] == "ERROR"
        assert not TaskResult.objects.exists()

    def test_poll_pending(self) -> None:
        self.auth(self.root)
        task_id = self.powercycle()["data"]["task_id"]

        data = self.poll(task_id)["data"]

        assert data["state"] == "queued"
        assert data["done"] is False

    def test_poll_finished_status(self) -> None:
        self.auth(self.root)
        result = TaskResult.objects.create(
            task_name="MachinePowercycle",
            user=self.root,
            state=TaskResult.State.SUCCEEDED,
            result={"action": "status", "status": "on", "device": "bmc1"},
        )

        data = self.poll(result.pk)["data"]

        assert data["done"] is True
        assert data["state"] == "succeeded"
        assert data["message"] == "Status: On (bmc1)"
        assert data["result"] == {"action": "status", "status": "on", "device": "bmc1"}

    def test_poll_failed(self) -> None:
        self.auth(self.root)
        result = TaskResult.objects.create(
            task_name="MachinePowercycle",
            user=self.root,
            state=TaskResult.State.FAILED,
            error="BMC unreachable",
        )

        data = self.poll(result.pk)["data"]

        assert data["done"] is True
        assert data["state"] == "failed"
        assert "BMC unreachable" in data["message"]
        assert data["error"] == "BMC unreachable"

    def test_poll_requires_authentication(self) -> None:
        result = TaskResult.objects.create(task_name="x", user=self.root)
        assert self.poll(result.pk)["header"]["type"] == "AUTHREQUIRED"

    def test_poll_owner_allowed_other_user_not_found(self) -> None:
        result = TaskResult.objects.create(task_name="x", user=self.user)

        self.auth(self.user)
        assert self.poll(result.pk)["data"]["task_id"] == str(result.pk)

        self.auth(self.other)
        foreign = self.poll(result.pk)
        unknown = self.poll(uuid.uuid4())
        assert foreign["data"]["type"] == "ERROR"
        assert foreign == unknown

    def test_poll_superuser_can_see_any(self) -> None:
        result = TaskResult.objects.create(task_name="x", user=self.user)
        self.auth(self.root)
        assert self.poll(result.pk)["data"]["task_id"] == str(result.pk)

    def test_poll_invalid_or_missing_id(self) -> None:
        self.auth(self.root)
        for value in ("not-a-uuid", ""):
            body = self.poll(value)
            assert body["data"]["type"] == "ERROR"
