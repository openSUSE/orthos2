import uuid
from typing import Any, List

from django.contrib.auth.models import AnonymousUser
from django.http import JsonResponse
from django.urls import URLPattern, re_path
from rest_framework.request import Request

from orthos2.api.commands.base import BaseAPIView
from orthos2.api.serializers.misc import AuthRequiredSerializer, ErrorMessage
from orthos2.api.serializers.taskresult import TaskResultSerializer
from orthos2.taskmanager.models import TaskResult

NOT_FOUND = "Task not found!"


class TaskResultCommand(BaseAPIView):

    METHOD = "GET"
    URL = "/taskresult"
    ARGUMENTS = (["id"],)

    HELP_SHORT = "Shows the state and result of a background task."
    HELP = """Poll the state of a background task, e.g. a power action queued by POWERCYCLE.

Usage:
    TASKRESULT <id>

Arguments:
    id - Task ID that was returned when the task was queued.

The task is finished when "done" is true. Only the user that queued the task and superusers
can see it.
"""

    @staticmethod
    def get_urls() -> List[URLPattern]:
        return [
            re_path(r"^taskresult$", TaskResultCommand.as_view(), name="taskresult"),
        ]

    def get(self, request: Request, *args: Any, **kwargs: Any) -> JsonResponse:
        if isinstance(request.user, AnonymousUser) or not request.auth:
            return AuthRequiredSerializer().as_json

        try:
            task_id = uuid.UUID(request.GET.get("id", ""))
        except ValueError:
            return ErrorMessage(NOT_FOUND).as_json

        queryset = TaskResult.objects.filter(pk=task_id)
        if not request.user.is_superuser:  # type: ignore
            # Foreign and unknown IDs must be indistinguishable.
            queryset = queryset.filter(user=request.user)

        result = queryset.first()
        if result is None:
            return ErrorMessage(NOT_FOUND).as_json

        return TaskResultSerializer(result).as_json
