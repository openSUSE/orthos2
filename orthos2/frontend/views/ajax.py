import logging
import uuid
from typing import List

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, JsonResponse
from django.utils.html import escape
from django.views.decorators.http import require_POST

from orthos2.data.models import Machine
from orthos2.frontend.decorators import check_permissions
from orthos2.frontend.templatetags.tags import vm_record
from orthos2.taskmanager.models import TaskResult
from orthos2.taskmanager.tasks.power import describe_power_result

logger = logging.getLogger("views")


@require_POST
@login_required
@check_permissions(key="machine_id")
def powercycle(request: HttpRequest, machine_id: int) -> JsonResponse:
    """
    Queue a power action for the TaskManager and return the task ID as JSON.

    The action can take longer than a web request may last, so the outcome has to be polled from
    `task_result`.
    """
    action = request.POST.get("action", None)

    try:
        machine = Machine.objects.get(pk=machine_id)
        task = machine.queue_powercycle(action, user=request.user)
    except Machine.DoesNotExist:
        return JsonResponse(
            {"type": "status", "cls": "danger", "message": "Machine does not exist!"}
        )
    except PermissionDenied as e:
        return JsonResponse(
            {"type": "status", "cls": "danger", "message": escape(str(e))}
        )
    except Exception as e:
        logger.exception(e)
        return JsonResponse(
            {"type": "status", "cls": "danger", "message": escape(str(e))}
        )

    return JsonResponse(
        {
            "type": "status",
            "cls": "info",
            "task_id": str(task.pk),
            "message": "Power action queued...",
        }
    )


@login_required
def task_result(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    """Return the state of a queued power action as JSON (for the submitting user or superusers)."""
    queryset = TaskResult.objects.filter(pk=task_id)
    if not request.user.is_superuser:  # type: ignore
        queryset = queryset.filter(user=request.user)

    result = queryset.first()
    if result is None:
        return JsonResponse(
            {"type": "status", "cls": "danger", "message": "Task not found!"},
            status=404,
        )

    done, cls, message = describe_power_result(result)
    # Keep it on one line: the status bar renders additional lines into an alert() call.
    message = " ".join(message.split())
    return JsonResponse(
        {
            "type": "status",
            "cls": cls,
            "state": result.state,
            "done": done,
            "message": escape(message),
        }
    )


@require_POST
@login_required
@check_permissions(key="machine_id")
def deactivate_sol(request: HttpRequest, machine_id: int) -> JsonResponse:
    """Deactivate the machine SOL session and return result as JSON."""

    try:
        machine = Machine.objects.get(pk=machine_id)
        # Keep queueing logic in the model layer so permissions and validation stay centralized.
        result = machine.deactivate_sol(user=request.user)

        if result:
            return JsonResponse(
                {
                    "type": "status",
                    "cls": "success",
                    "message": "SOL deactivation was queued and will run in the background.",
                }
            )

        return JsonResponse(
            {"type": "status", "cls": "danger", "message": "SOL deactivate failed!"}
        )

    except Machine.DoesNotExist:
        return JsonResponse(
            {"type": "status", "cls": "danger", "message": "Machine does not exist!"}
        )
    except Exception as e:
        logger.exception(e)
        return JsonResponse({"type": "status", "cls": "danger", "message": str(e)})


@login_required
def virtualization_list(request: HttpRequest, host_id: int) -> JsonResponse:
    """Return VM list (libvirt)."""
    try:
        host = Machine.objects.get(pk=host_id)
        output = host.virtualization_api.get_list()  # type: ignore

        return JsonResponse({"type": "output", "output": output})
    except Exception as e:
        logger.exception(e)
        return JsonResponse({"type": "status", "cls": "danger", "message": str(e)})


@login_required
@check_permissions(key="host_id")
def virtualization_delete(request: HttpRequest, host_id: int) -> JsonResponse:
    """Delete a VM."""
    vm_id = request.GET.get("vm", None)

    if vm_id is None:
        raise Exception("No valid VM ID!")

    try:
        vm = Machine.objects.get(pk=vm_id)
        host = Machine.objects.get(pk=host_id)

        if host.virtualization_api is None:
            raise Exception("No virtualization API found!")

        if host.virtualization_api.remove(vm):
            vm.delete()

        vm_list: List[str] = []

        vms = host.get_virtual_machines()
        if vms is not None:
            for vm in vms:
                vm_list.append(vm_record(request, vm))

        return JsonResponse(
            {
                "type": "status",
                "cls": "success",
                "message": "Virtual machine successfully deleted!",
                "vm_list": vm_list,
            }
        )
    except Exception as e:
        logger.exception(e)
        return JsonResponse({"type": "status", "cls": "danger", "message": str(e)})
