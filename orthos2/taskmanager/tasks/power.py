"""Power actions on machines, run by the TaskManager."""

from typing import Any, Dict, Optional, Tuple

from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied

from orthos2.data.models import Machine, RemotePower
from orthos2.taskmanager.models import Task, TaskResult


class MachinePowercycle(Task):
    """
    Run a power action (or status query) of a machine's remote power.

    Permission is checked when the task is submitted (`Machine.queue_powercycle`) and again when it
    runs, because the reservation may have changed while the task was queued. Without a `user_id`
    the task is system-initiated and runs unchecked. `user_id` also keeps identical requests of
    different users from being merged.
    """

    def __init__(
        self, machine_id: int, action: str, user_id: Optional[int] = None
    ) -> None:
        self.machine_id = machine_id
        self.action = action
        self.user_id = user_id

    def execute(self) -> Dict[str, Any]:
        machine = Machine.objects.get(pk=self.machine_id)
        if self.user_id is None:
            outcome = machine.powercycle(self.action)
        else:
            try:
                user = get_user_model().objects.get(pk=self.user_id)
            except ObjectDoesNotExist:
                # Never fall back to an unchecked run for a user that no longer exists.
                raise PermissionDenied("The user that queued this action is gone.")
            outcome = machine.powercycle(self.action, user=user)

        if self.action == RemotePower.Action.STATUS:
            return {
                "action": self.action,
                "status": str(outcome),
                "device": machine.remotepower.name,
            }
        return {"action": self.action, "success": bool(outcome)}


def describe_power_result(
    result: TaskResult, with_device: bool = False
) -> Tuple[bool, str, str]:
    """
    Map the `TaskResult` of a `MachinePowercycle` task to `(done, css class, message)`.

    The message is plain text and must be escaped by the consumer if rendered as HTML.
    """
    if result.state == TaskResult.State.FAILED:
        message = "Power cycle failed!"
        if result.error:
            message = "{} {}".format(message, result.error)
        return True, "danger", message

    if result.state != TaskResult.State.SUCCEEDED:
        return False, "info", "Power action in progress..."

    data = result.result or {}
    if data.get("action") == RemotePower.Action.STATUS:
        message = "Status: {}".format(str(data.get("status", "")).capitalize())
        if with_device and data.get("device"):
            message = "{} ({})".format(message, data["device"])
        return True, "info", message

    if data.get("success"):
        return True, "success", "Machine successfully power cycled!"
    return True, "danger", "Power cycle failed!"
