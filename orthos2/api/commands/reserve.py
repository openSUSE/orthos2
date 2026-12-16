import json
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Any, Dict, List, Union

from django.contrib.auth.models import AnonymousUser, User
from django.http import HttpResponseRedirect, JsonResponse
from django.urls import URLPattern, re_path
from django.utils import timezone
from rest_framework.request import Request

from orthos2.api.commands.base import BaseAPIView, get_machine
from orthos2.api.forms import ReserveMachineAPIForm
from orthos2.api.serializers.misc import (
    AuthRequiredSerializer,
    ErrorMessage,
    InputSerializer,
    Message,
    Serializer,
)
from orthos2.data.models import Machine
from orthos2.utils.misc import add_offset_to_date, format_cli_form_errors


def _parse_until_hours(value: Any) -> int:
    """
    Convert the ``until_hours`` request value to a positive integer.

    :raises ValueError: If the value is not a positive integer.
    """
    if isinstance(value, bool):
        raise ValueError("until_hours must be an integer")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value.strip())
    if not isinstance(value, int) or value <= 0:
        raise ValueError("until_hours must be a positive integer")
    return value


def _is_set(value: Any) -> bool:
    """Return whether a request value was actually provided."""
    return value is not None and value != ""


def apply_until_hours(data: Dict[str, Any], until_hours: int) -> None:
    """
    Convert a duration in hours into the ``until`` and ``until_hour`` form fields.

    The end is now plus the duration, rounded up to the next full local hour. The arithmetic is done on aware
    datetimes in UTC so that DST changes yield the correct wall-clock hour.

    :raises OverflowError: If the resulting date is out of range.
    """
    end = timezone.now().astimezone(dt_timezone.utc) + timedelta(hours=until_hours)
    if (end.minute, end.second, end.microsecond) != (0, 0, 0):
        end = end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    local_end: datetime = timezone.localtime(end)
    data["until"] = local_end.strftime("%Y-%m-%d")
    data["until_hour"] = local_end.hour


class ReserveCommandGet(BaseAPIView):

    METHOD = "GET"
    URL = "/reserve"
    URL_POST = "/machine/{id}/reserve"
    ARGUMENTS = (["fqdn"],)

    HELP_SHORT = "Reserve machines."
    HELP = """Reserves a machine.

Usage:
    RESERVE <fqdn>

Arguments:
    fqdn - FQDN or hostname of the machine.

Form fields:
    until       - Reservation duration in days (end of that day).
    until_hours - Reservation duration in hours instead of days. The end is rounded up to the next full hour.
                  Specify either 'until' or 'until_hours', not both.

Example:
    RESERVE foo.domain.tld
"""

    @staticmethod
    def get_urls() -> List[URLPattern]:
        return [
            re_path(r"^reserve$", ReserveCommandGet.as_view(), name="reserve_get"),
        ]

    def get(
        self, request: Request, *args: Any, **kwargs: Any
    ) -> Union[JsonResponse, HttpResponseRedirect]:
        """Return reservation form for valid machine."""
        fqdn = request.GET.get("fqdn", None)
        if fqdn is None:
            # FIXME: Use BadRequest
            return JsonResponse({"error": "FQDN is required"}, status=400)

        try:
            result = get_machine(fqdn, redirect_to="api:reserve", data=request.GET)
            if isinstance(result, Serializer):
                return result.as_json
            elif isinstance(result, HttpResponseRedirect):
                return result
            machine = result
        except Exception as e:
            return ErrorMessage(str(e)).as_json

        if isinstance(request.user, AnonymousUser) or not request.auth:
            return AuthRequiredSerializer().as_json

        form = ReserveMachineAPIForm(
            username=request.user.username,  # type: ignore
            reason=machine.reserved_reason,
            machine=machine,
        )

        input = InputSerializer(
            form.as_dict(), self.URL_POST.format(id=machine.pk), form.get_order()
        )
        return input.as_json


class ReserveCommandPost(BaseAPIView):

    METHOD = "POST"
    URL = "/machine/{id}/reserve"
    ARGUMENTS = ()

    HELP_SHORT = "Reserve machines."
    HELP = """Reserves a machine.

Usage:
    RESERVE <fqdn>

Arguments:
    fqdn - FQDN or hostname of the machine.

Form fields:
    until       - Reservation duration in days (end of that day).
    until_hours - Reservation duration in hours instead of days. The end is rounded up to the next full hour.
                  Specify either 'until' or 'until_hours', not both.

Example:
    RESERVE foo.domain.tld
"""

    @staticmethod
    def get_urls() -> List[URLPattern]:
        return [
            re_path(
                r"^machine/(?P<id>[0-9]+)/reserve$",
                ReserveCommandPost.as_view(),
                name="reserve_post",
            ),
        ]

    def post(
        self, request: Request, id: int, *args: Any, **kwargs: Any
    ) -> JsonResponse:
        """Process reservation."""
        try:
            machine = Machine.objects.get(pk=id)
        except Machine.DoesNotExist:
            return ErrorMessage("Machine doesn't exist!").as_json

        try:
            data = json.loads(request.body.decode("utf-8"))["form"]

            permanently = data.get("permanently", False)
            # Also accept until=0 from superusers as a backward-compat alias for permanent.
            if (permanently or data.get("until") == 0) and request.user.is_superuser:  # type: ignore
                data["until"] = None
                data["permanently"] = True
            elif permanently and not request.user.is_superuser:  # type: ignore
                return ErrorMessage("Permanent reservation is not allowed.").as_json
            elif _is_set(data.get("until_hours")):
                if _is_set(data.get("until")):
                    return ErrorMessage(
                        "Specify either 'until' (days) or 'until_hours', not both."
                    ).as_json
                apply_until_hours(data, _parse_until_hours(data["until_hours"]))
            else:
                # set 'until' field (=offset) to concrete date for form validation
                data["until"] = add_offset_to_date(data["until"], as_string=True)

            form = ReserveMachineAPIForm(data, machine=machine)
        except (KeyError, OverflowError, TypeError, ValueError):
            return ErrorMessage("Data format is invalid!").as_json

        if form.is_valid():
            reason = form.cleaned_data["reason"]
            until = form.cleaned_data["until"]
            username = form.cleaned_data["username"]

            try:
                user = User.objects.get(username=username)
            except Exception:
                return ErrorMessage("User doesn't exist!").as_json

            try:
                machine.reserve(
                    reason,
                    until,
                    user=request.user,  # type: ignore
                    reserve_for_user=user,
                    next_server_v4=form.cleaned_data.get("next_server_v4"),
                    next_server_v6=form.cleaned_data.get("next_server_v6"),
                )
                return Message("OK.").as_json

            except Exception as e:
                return ErrorMessage(str(e)).as_json
        else:
            return ErrorMessage("\n{}".format(format_cli_form_errors(form))).as_json
