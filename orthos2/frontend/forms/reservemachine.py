"""
This module contains all logic to reserve a machine for a user.
"""

import datetime
from typing import Any, Optional

from django import forms
from django.conf import settings
from django.utils import timezone
from django.utils.formats import date_format

from orthos2.data.exceptions import ReserveException
from orthos2.data.models.machine import Machine, validate_reserved_next_server


class ReserveMachineForm(forms.Form):
    """
    Form to reserve a machine for a user.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        reason = kwargs.pop("reason", None)
        until = kwargs.pop("until", None)
        username = kwargs.pop("username", None)
        permanently = kwargs.pop("permanently", False)
        machine: Optional[Machine] = kwargs.pop("machine", None)
        super(ReserveMachineForm, self).__init__(*args, **kwargs)
        self.domain = machine.fqdn_domain if machine is not None else None
        if machine is not None:
            self.fields["next_server_v4"].initial = machine.reserved_next_server_v4
            self.fields["next_server_v6"].initial = machine.reserved_next_server_v6
        # Single-family networks only allow the next server of the enabled family.
        if self.domain is not None:
            for version, enabled in (
                (4, self.domain.enable_v4),
                (6, self.domain.enable_v6),
            ):
                if not enabled:
                    field = self.fields["next_server_v{}".format(version)]
                    field.widget.attrs["disabled"] = "disabled"
                    field.help_text = "IPv{} is not enabled in this network.".format(
                        version
                    )
        self.fields["reason"].initial = reason
        if until is not None:
            self.fields["until"].initial = date_format(
                until, format=settings.SHORT_DATE_FORMAT
            )
        self.fields["username"].initial = username
        self.fields["permanently"].initial = permanently

    reason = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control"}),
        help_text="Please provide a reason why you reserve this machine.",
    )

    until = forms.DateField(
        required=False,
        widget=forms.TextInput(
            attrs={"id": "datepicker", "size": "10", "class": "form-control"}
        ),
        help_text="Format: YYYY-MM-DD (TZ: "
        + timezone.get_default_timezone_name()
        + "). Max 90 days. Leave empty when reserving permanently.",
    )

    permanently = forms.BooleanField(
        required=False,
        label="Reserve permanently (superusers only)",
        widget=forms.CheckboxInput(
            attrs={"class": "form-check-input", "id": "permanently"}
        ),
    )

    next_server_v4 = forms.GenericIPAddressField(
        label="Next server (IPv4)",
        protocol="IPv4",
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
        help_text="Optional. Overrides the DHCP next server (IPv4) while the machine is reserved."
        " Leave empty for the default. Reset when the machine is released.",
    )

    next_server_v6 = forms.GenericIPAddressField(
        label="Next server (IPv6)",
        protocol="IPv6",
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
        help_text="Optional. Overrides the DHCP next server (IPv6) while the machine is reserved."
        " Leave empty for the default. Reset when the machine is released.",
    )

    username = forms.CharField(widget=forms.HiddenInput(), required=False)

    def clean(self) -> None:
        cleaned_data = super(ReserveMachineForm, self).clean()
        if cleaned_data is None:
            cleaned_data = self.cleaned_data
        permanently = cleaned_data.get("permanently", False)
        until = cleaned_data.get("until")

        if permanently:
            cleaned_data["until"] = None
        elif not until:
            self.add_error(
                "until",
                "Please provide a reservation date or check 'Reserve permanently'.",
            )
        elif until <= datetime.datetime.now().date():
            self.add_error(
                "until", "Reservation date must be in the future (min. 1 day)."
            )
        elif until > (datetime.datetime.now().date() + datetime.timedelta(days=90)):
            self.add_error("until", "Reservation period is limited (max. 90 days).")

        for version in (4, 6):
            name = "next_server_v{}".format(version)
            if name not in cleaned_data:
                continue  # already invalid
            try:
                cleaned_data[name] = validate_reserved_next_server(
                    cleaned_data[name], version, self.domain
                )
            except ReserveException as e:
                self.add_error(name, str(e))


class ReserveMachineForUserForm(ReserveMachineForm):
    """
    Form for superusers to reserve a machine on behalf of another user.
    """

    field_order = ["machine", "reason", "until", "permanently"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # The machine (and therefore its network) is only known after submitting.
        del self.fields["next_server_v4"]
        del self.fields["next_server_v6"]

    machine = forms.CharField(
        widget=forms.TextInput(attrs={"class": "form-control"}),
        help_text="Enter the fully qualified domain name (FQDN) of the machine to reserve.",
        label="Machine FQDN",
    )
