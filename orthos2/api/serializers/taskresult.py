from typing import Optional

from orthos2.api.serializers.misc import Serializer
from orthos2.taskmanager.models import TaskResult
from orthos2.taskmanager.tasks.power import describe_power_result


def _iso(value: object) -> Optional[str]:
    return value.isoformat() if value is not None else None  # type: ignore[attr-defined]


class TaskResultSerializer(Serializer):
    """State of a background task, as returned when queueing it and when polling for it."""

    def __init__(self, result: TaskResult, message: Optional[str] = None) -> None:
        if message is None:
            _, _, message = describe_power_result(result, with_device=True)

        self._response = {
            "header": {"type": "TASKRESULT"},
            "data": {
                "task_id": str(result.pk),
                "task": result.task_name,
                "state": result.state,
                "done": result.is_final,
                "message": message,
                "result": result.result,
                "error": result.error,
                "created": _iso(result.created),
                "started": _iso(result.started),
                "finished": _iso(result.finished),
            },
        }
