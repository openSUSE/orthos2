"""
All views that are under "/taskresults".
"""

from typing import Any, Dict

from django.db.models import QuerySet
from django.urls import reverse_lazy
from django.views.generic import DeleteView, DetailView, ListView

from orthos2.frontend.mixins import SuperuserRequiredMixin
from orthos2.taskmanager.models import TaskResult


class TaskResultListView(SuperuserRequiredMixin, ListView):
    model = TaskResult
    template_name = "frontend/taskresults/taskresults.html"
    paginate_by = 50

    def get_queryset(self) -> "QuerySet[TaskResult]":
        queryset = TaskResult.objects.select_related("user").order_by("-created")
        state = self.request.GET.get("state", "")
        if state in dict(TaskResult.State.CHOICES):
            queryset = queryset.filter(state=state)
        task = self.request.GET.get("task", "").strip()
        if task:
            queryset = queryset.filter(task_name__icontains=task)
        return queryset

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["title"] = "Task Results"
        context["states"] = [name for name, _ in TaskResult.State.CHOICES]
        context["selected_state"] = self.request.GET.get("state", "")
        context["task_filter"] = self.request.GET.get("task", "")
        return context


class TaskResultDetailView(SuperuserRequiredMixin, DetailView):
    model = TaskResult
    template_name = "frontend/taskresults/detail.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        import json

        context = super().get_context_data(**kwargs)
        context["title"] = "Task Result {}".format(self.object.task_name)
        context["result_json"] = (
            json.dumps(self.object.result, indent=2, sort_keys=True)
            if self.object.result is not None
            else ""
        )
        context["singletask"] = getattr(self.object, "singletask", None)
        return context


class DeleteTaskResult(SuperuserRequiredMixin, DeleteView):  # type: ignore
    model = TaskResult
    template_name = "frontend/taskresults/taskresult_confirm_deletion.html"
    success_url = reverse_lazy("frontend:taskresults")

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["title"] = "Delete Task Result"
        return context
