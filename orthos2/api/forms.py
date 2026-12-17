import logging
from typing import Any, Dict, List, Optional, Tuple

from django import forms
from django.forms import Field, inlineformset_factory  # type: ignore
from django.forms.fields import (
    BooleanField,
    CharField,
    ChoiceField,
    DateField,
    DecimalField,
    IntegerField,
)
from django.forms.models import ModelChoiceIteratorValue
from django.template.defaultfilters import slugify

from orthos2.data.models import (
    BMC,
    Architecture,
    DeviceType,
    Domain,
    DomainAdmin,
    Enclosure,
    Machine,
    Manufacturer,
    NetworkInterface,
    RemotePower,
    RemotePowerDevice,
    RemotePowerType,
    SerialConsole,
    SerialConsoleType,
    ServerConfig,
    System,
)
from orthos2.data.models.domain import validate_domain_ending
from orthos2.data.validators import validate_mac_address
from orthos2.frontend.forms.reservemachine import ReserveMachineForm
from orthos2.frontend.forms.task import DailyTaskForm, SingleTaskForm
from orthos2.frontend.forms.virtualmachine import VirtualMachineForm
from orthos2.taskmanager.models import DailyTask, SingleTask
from orthos2.utils.misc import get_domain, is_unique_mac_address

logger = logging.getLogger("api")


class BaseAPIForm:
    def form_field_to_dict(
        self,
        form_field: Field,
        name: str,
        prompt: Optional[Any] = None,
        initial: Optional[str] = None,
        required: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Generate and returns a corresponding dictionary for django form fields.

        Available form fields:

            CharField
            DateField
            BooleanField
            DecimalField
            ChoiceField
        """
        if not prompt:
            prompt = form_field.label if form_field.label else name.capitalize()

        if not initial:
            if form_field.initial is not None:
                if isinstance(form_field, BooleanField):
                    initial = "y" if form_field.initial else "n"
                else:
                    initial = str(form_field.initial)
            else:
                initial = None

        if not required:
            required = form_field.required

        field: Dict[str, Any] = {
            "prompt": prompt,
            "initial": initial,
            "required": required,
        }

        if isinstance(form_field, CharField):
            field["type"] = "STRING"

        elif isinstance(form_field, DateField):
            field["type"] = "DATE"

        elif isinstance(form_field, BooleanField):
            field["type"] = "BOOLEAN"

        elif isinstance(form_field, (DecimalField, IntegerField)):
            field["type"] = "INTEGER"
            field["max"] = form_field.max_value
            field["min"] = form_field.min_value

        elif isinstance(form_field, ChoiceField):
            field["type"] = "SELECTION"
            field["items"] = []

            for choice in form_field.choices:  # type: ignore
                if isinstance(choice[0], ModelChoiceIteratorValue):
                    field["items"].append(  # type: ignore
                        {
                            slugify(choice[0].value): {  # type: ignore
                                "label": choice[1],
                                "value": choice[0].value,  # type: ignore
                            }
                        }
                    )
                else:
                    field["items"].append(  # type: ignore
                        {
                            slugify(choice[0]): {  # type: ignore
                                "label": choice[1],
                                "value": choice[0],
                            }
                        }
                    )

        return field

    def as_dict(self) -> Dict[str, Any]:
        """Generate and return form as dictionary."""
        result: Dict[str, Any] = {}

        for name, field in self.fields.items():  # type: ignore
            result[name] = self.form_field_to_dict(field, name)  # type: ignore

        return result


class ReserveMachineAPIForm(ReserveMachineForm, BaseAPIForm):
    def _next_server_fields(self) -> List[str]:
        """Return the next server fields available for the machine's network."""
        return [
            name
            for name in ("next_server_v4", "next_server_v6")
            if name in self.fields and "disabled" not in self.fields[name].widget.attrs
        ]

    def as_dict(self) -> Dict[str, Any]:
        """Generate and return form as dictionary."""
        result: Dict[str, Any] = {}

        for name, field in self.fields.items():
            result[name] = self.form_field_to_dict(field, name)

        # The end hour is not part of the API dictionary.
        result.pop("until_hour", None)

        for name in ("next_server_v4", "next_server_v6"):
            if name not in self._next_server_fields():
                result.pop(name, None)

        result["until"]["prompt"] = "Duration (days)"
        result["until"]["type"] = "INTEGER"

        result["until_hours"] = {
            "type": "INTEGER",
            "prompt": "Duration (hours, instead of days)",
            "required": False,
        }

        result["username"] = {
            "type": "STRING",
            "prompt": "User for which you want to reserve",
            "initial": self.fields["username"].initial,
            "required": True,
        }

        result["permanently"] = {
            "type": "BOOLEAN",
            "prompt": "Reserve permanently (superusers only)",
            "initial": False,
            "required": False,
        }

        return result

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "username",
            "reason",
            "until",
            "until_hours",
            *self._next_server_fields(),
            "permanently",
        ]


class VirtualMachineAPIForm(VirtualMachineForm, BaseAPIForm):
    def as_dict(self, host: Optional[Machine]) -> Dict[str, Any]:  # type: ignore
        """Generate and return form as dictionary."""
        result: Dict[str, Any] = {}

        for name, field in self.fields.items():
            result[name] = self.form_field_to_dict(field, name)

        result["host"] = {
            "type": "STRING",
            "prompt": "Host FQDN",
            "initial": host.fqdn,  # type: ignore
            "required": True,
        }

        return result

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "host",
            "system",
            "architecture",
            "ram_amount",
            "image",
            "disk_size",
            "networkinterfaces",
            "uefi_boot",
            "vnc",
            "parameters",
        ]


def get_architectures() -> List[Tuple[int, str]]:
    """Return architectures choice tuple."""
    architectures: List[Tuple[int, str]] = []
    for architecture in (
        Architecture.objects.all().values("id", "name").order_by("name")
    ):
        architectures.append((architecture["id"], architecture["name"]))
    return architectures


def get_systems() -> List[Tuple[int, str]]:
    """Return systems choice tuple."""
    systems: List[Tuple[int, str]] = []
    for system in System.objects.all().values("id", "name").order_by("name"):
        systems.append((system["id"], system["name"]))
    return systems


class MachineAPIForm(forms.Form, BaseAPIForm):
    def clean_fqdn(self) -> str:
        """Check whether `fqdn` already exists."""
        fqdn = self.cleaned_data["fqdn"]
        if Machine.objects.filter(fqdn__iexact=fqdn).count() != 0:
            self.add_error("fqdn", "FQDN is already in use!")
        return fqdn

    def clean_mac_address(self) -> str:
        """Check whether `mac_address` already exists."""
        mac_address = self.cleaned_data["mac_address"]
        if not is_unique_mac_address(mac_address):
            self.add_error(
                "mac_address",
                "MAC address '{}' is already used by '{}'!".format(
                    mac_address,
                    NetworkInterface.objects.get(
                        mac_address=mac_address
                    ).machine.fqdn,  # type: ignore
                ),
            )
        return mac_address

    def clean_enclosure(self) -> str:
        """Set the proper `enclosure` value."""
        enclosure = self.cleaned_data["enclosure"]
        if not enclosure:
            enclosure = None
        return enclosure  # type: ignore

    def clean(self) -> Dict[str, Any]:
        """
        Get or create the enclosure.

        Only allow collect system information if connectivity is set to `Full`.
        """
        cleaned_data = super(MachineAPIForm, self).clean()

        enclosure = cleaned_data["enclosure"]  # type: ignore
        if enclosure:
            try:
                enclosure, _created = Enclosure.objects.get_or_create(name=enclosure)
            except Exception as e:
                logger.exception(e)
                self.add_error("enclosure", "Something went wrong!")
        cleaned_data["enclosure"] = enclosure  # type: ignore

        # If no connectivity check is given, assume none should be checked
        check_connectivity = int(cleaned_data.get("check_connectivity", 0))  # type: ignore
        collect_system_information = cleaned_data["collect_system_information"]  # type: ignore

        if (
            collect_system_information
            and check_connectivity != Machine.Connectivity.ALL
        ):
            self.add_error(
                "collect_system_information", "Needs full connectivity check!"
            )

        return cleaned_data  # type: ignore

    fqdn = forms.CharField(
        label="FQDN",
        max_length=200,
        validators=[validate_domain_ending],
    )

    enclosure = forms.CharField(
        max_length=200,
        required=False,
    )

    mac_address = forms.CharField(
        label="MAC address", validators=[validate_mac_address], required=False
    )

    architecture_id = forms.ChoiceField(
        label="Architecture",
        choices=get_architectures,
    )

    system_id = forms.ChoiceField(
        label="System",
        choices=get_systems,
    )

    nda = forms.BooleanField(
        label="NDA hardware",
        required=False,
        initial=False,
    )

    administrative = forms.BooleanField(
        label="Administrative machine",
        required=False,
        initial=False,
    )

    check_connectivity = forms.ChoiceField(
        label="Check connectivity",
        choices=Machine.CONNECTIVITY_CHOICE,
        initial=Machine.Connectivity.ALL,
    )

    collect_system_information = forms.BooleanField(
        label="Collect system information",
        required=False,
        initial=True,
    )

    hypervisor_fqdn = forms.CharField(
        label="Hypervisor",
        max_length=256,
        required=False,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "fqdn",
            "enclosure",
            "mac_address",
            "architecture_id",
            "system_id",
            "hypervisor_fqdn",
            "nda",
            "administrative",
            "check_connectivity",
            "collect_system_information",
        ]


class EditMachineAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = Machine
        fields = [
            "fqdn",
            "enclosure",
            "architecture",
            "system",
            "serial_number",
            "product_code",
            "comment",
            "device_type",
            "contact_email",
            "kernel_options",
            "netbox_id",
            "administrative",
            "nda",
            "autoreinstall",
            "active",
            "vm_dedicated_host",
            "vm_auto_delete",
            "vm_max",
            "virt_api_int",
            "hypervisor",
            "check_connectivity",
            "collect_system_information",
            "tftp_server",
            "dhcp_filename",
        ]

    def get_order(self) -> List[str]:
        """Return input order."""
        return self.Meta.fields


class DeleteMachineAPIForm(forms.Form, BaseAPIForm):
    def clean_fqdn(self) -> str:
        """Check whether `fqdn` already exists."""
        fqdn = self.cleaned_data["fqdn"]
        if Machine.objects.filter(fqdn__iexact=fqdn).count() == 0:
            self.add_error("fqdn", "FQDN does not exist!")
        return fqdn

    fqdn = forms.CharField(
        label="FQDN",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "fqdn",
        ]


class SerialConsoleAPIForm(forms.Form, BaseAPIForm):
    @staticmethod
    def get_serial_type_choices() -> List[Tuple[int, str]]:
        """Return serial console type  choice tuple."""
        serial_types: List[Tuple[int, str]] = []
        for serial_type in (
            SerialConsoleType.objects.all().values("id", "name").order_by("name")
        ):
            serial_types.append((serial_type["id"], serial_type["name"]))
        return serial_types

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        machine = kwargs.pop("machine", None)
        self.machine = machine

        super(SerialConsoleAPIForm, self).__init__(*args, **kwargs)

        self._query_fields = (
            "stype",
            "baud_rate",
            "kernel_device",
            "kernel_device_num",
            "console_server",
            "port",
            "command",
            "comment",
        )

        SerialConsoleFormSet = inlineformset_factory(  # type: ignore
            Machine, SerialConsole, fields=self._query_fields, fk_name="machine"
        )
        formset = SerialConsoleFormSet(instance=machine)  # type: ignore

        self.fields = formset.form().fields  # type: ignore
        self.fields["stype"].empty_label = None  # type: ignore
        self.fields["stype"].choices = self.get_serial_type_choices  # type: ignore
        self.fields["baud_rate"].initial = 5
        self.fields["kernel_device"].initial = 0
        self.fields["kernel_device_num"].min_value = 0  # type: ignore
        self.fields["kernel_device_num"].max_value = 1024  # type: ignore
        self.fields["console_server"].empty_label = "None"  # type: ignore

    def clean(self) -> Dict[str, Any]:
        """Add the machine to cleaned data for further processing."""
        cleaned_data = super(SerialConsoleAPIForm, self).clean()
        cleaned_data["machine"] = self.machine  # type: ignore
        serialconsole = SerialConsole(**cleaned_data)  # type: ignore
        serialconsole.clean()
        return cleaned_data  # type: ignore

    def get_order(self) -> Tuple[str, str, str, str, str, str, str, str]:
        """Return input order."""
        return self._query_fields


class DeleteSerialConsoleAPIForm(forms.Form, BaseAPIForm):
    def clean_fqdn(self) -> str:
        """Check whether `fqdn` already exists."""
        fqdn = self.cleaned_data["fqdn"]
        if Machine.objects.filter(fqdn__iexact=fqdn).count() == 0:
            self.add_error("fqdn", "FQDN does not exist!")
        return fqdn

    fqdn = forms.CharField(
        label="FQDN",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "fqdn",
        ]


class BMCAPIForm(forms.Form, BaseAPIForm):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        machine = kwargs.pop("machine", None)
        enclosure = kwargs.pop("enclosure", None)
        if machine is not None and enclosure is not None:
            raise ValueError("A BMC belongs to either a machine or an enclosure.")
        self.machine = machine
        self.enclosure = enclosure

        super().__init__(*args, **kwargs)
        self._query_fields = (
            "fqdn",
            "mac",
            "username",
            "password",
            "fence_agent",
            "ip_address_v4",
            "ip_address_v6",
            "primary",
        )

    username = forms.CharField(
        label="BMC Username (optional)",
        max_length=256,
        required=False,
        help_text="Leave empty for BMCs that only use a password.",
    )
    password = forms.CharField(
        label="Password",
        max_length=256,
        required=False,
        widget=forms.PasswordInput(render_value=True),
    )
    fqdn = forms.CharField(
        label="FQDN",
        max_length=256,
    )
    mac = forms.CharField(
        label="MAC Address",
        max_length=256,
    )
    fence_agent = forms.ModelChoiceField(
        queryset=RemotePowerType.objects.filter(device="bmc"),
        label="Fence Agent",
    )
    ip_address_v4 = forms.GenericIPAddressField(
        label="IPv4 address", protocol="IPv4", required=False
    )
    ip_address_v6 = forms.GenericIPAddressField(
        label="IPv6 address", protocol="IPv6", required=False
    )
    primary = forms.BooleanField(
        label="Primary BMC (demotes the current primary BMC)",
        required=False,
        initial=False,
    )

    def clean(self) -> Optional[Dict[str, Any]]:
        """Validate the resulting BMC against the model's business rules."""
        cleaned_data = super().clean()
        if cleaned_data is None:
            return None
        bmc = BMC(machine=self.machine, enclosure=self.enclosure, **cleaned_data)
        bmc.clean_content()
        # A BMC saves directly, bypassing Machine.save()'s own "{system} systems
        # cannot use a BMC" check - without this, a disallowed BMC could be
        # attached here and then permanently block every future save() of the
        # machine it's attached to. Only enforced when attaching a BMC to a
        # machine that doesn't have one yet - editing fields on an
        # already-attached BMC shouldn't be blocked by this.
        if (
            self.machine is not None
            and not self.machine.has_bmc()
            and not self.machine.bmc_allowed()
        ):
            raise forms.ValidationError(
                "{} systems cannot use a BMC".format(self.machine.system.name)
            )
        return cleaned_data

    def get_order(self) -> Tuple[str, str, str, str, str, str, str, str]:
        """Return input order."""
        return self._query_fields


class DeleteBMCAPIForm(forms.Form, BaseAPIForm):
    def clean_fqdn(self) -> str:
        """Check whether `fqdn` already exists."""
        fqdn = self.cleaned_data["fqdn"]
        if BMC.objects.filter(fqdn__iexact=fqdn).count() == 0:
            self.add_error("fqdn", "No BMC with this FQDN")
        return fqdn

    fqdn = forms.CharField(
        label="FQDN",
        max_length=256,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["fqdn"]


class RemotePowerAPIForm(forms.Form, BaseAPIForm):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        machine = kwargs.pop("machine", None)
        self.machine = machine

        super(RemotePowerAPIForm, self).__init__(*args, **kwargs)

        self._query_fields = (
            "fence_agent",
            "remote_power_device",
            "port",
            "comment",
            "options",
        )

        RemotePowerFormSet = inlineformset_factory(  # type: ignore
            Machine, RemotePower, fields=self._query_fields, fk_name="machine"
        )
        formset = RemotePowerFormSet(instance=machine)  # type: ignore

        self.fields = formset.form().fields  # type: ignore
        self.fields["remote_power_device"].empty_label = "None"  # type: ignore
        self.fields["fence_agent"].required = False

    def clean(self) -> Optional[Dict[str, Any]]:
        """Add the machine to cleaned data for further processing."""
        cleaned_data = super(RemotePowerAPIForm, self).clean()
        if cleaned_data is None:
            return None
        cleaned_data["machine"] = self.machine
        remotepower = RemotePower(**cleaned_data)
        remotepower.clean()
        return cleaned_data

    def get_order(self) -> Tuple[str, str, str, str, str]:
        """Return input order."""
        return self._query_fields


class RemotePowerDeviceAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = RemotePowerDevice
        fields = [
            "fqdn",
            "mac",
            "username",
            "password",
            "fence_agent",
            "url",
            "architecture",
        ]

    password = forms.CharField(
        label="Password",
        max_length=256,
        required=True,
        widget=forms.PasswordInput(render_value=True),
    )

    # architecture has no DB default and isn't derivable from any other field
    # here (the frontend's NetBox-backed flow fills it from a NetBox custom
    # field instead) - without this, form.save() left it unset and every
    # API-driven RemotePowerDevice creation failed with an IntegrityError.
    architecture = forms.ModelChoiceField(
        queryset=Architecture.objects.all(),
        label="Architecture",
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Editing doesn't require resubmitting architecture (it's not part of
        # EditRemotePowerDeviceCommand.ARGUMENTS) - only Add needs it.
        if self.instance.pk:
            self.fields["architecture"].required = False

    def clean_architecture(self) -> Architecture:
        architecture = self.cleaned_data.get("architecture")
        if architecture is None:
            # Only reachable when editing (required=False above) - Add
            # still enforces the field before this method is even called.
            return self.instance.architecture  # type: ignore[no-any-return]
        return architecture

    def save(self, commit: bool = True) -> RemotePowerDevice:
        # domain is required but not user-supplied - resolve it from fqdn,
        # same as the frontend's RemotePowerDevice creation view does.
        self.instance.domain = Domain.objects.get(name=get_domain(self.instance.fqdn))
        return super().save(commit=commit)  # type: ignore

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "fqdn",
            "mac",
            "username",
            "password",
            "fence_agent",
            "url",
            "architecture",
        ]


class DeleteRemotePowerAPIForm(forms.Form, BaseAPIForm):
    def clean_fqdn(self) -> str:
        """Check whether `fqdn` already exists."""
        fqdn = self.cleaned_data["fqdn"]
        if Machine.objects.filter(fqdn__iexact=fqdn).count() == 0:
            self.add_error("fqdn", "FQDN does not exist!")
        return fqdn

    fqdn = forms.CharField(
        label="FQDN",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "fqdn",
        ]


class DeleteRemotePowerDeviceAPIForm(forms.Form, BaseAPIForm):
    def clean_fqdn(self) -> str:
        """Check whether `fqdn` already exists."""
        fqdn = self.cleaned_data["fqdn"]
        if RemotePowerDevice.objects.filter(fqdn__iexact=fqdn).count() == 0:  # type: ignore
            self.add_error("fqdn", "No remotepowerdevice with this FQDN")
        return fqdn

    fqdn = forms.CharField(
        label="FQDN",
        max_length=255,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "fqdn",
        ]


class ManufacturerAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = Manufacturer
        fields = ["name"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["name"]


class DeleteManufacturerAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether a manufacturer with `name` exists."""
        name = self.cleaned_data["name"]
        if Manufacturer.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No manufacturer with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=100,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class DeviceTypeAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = DeviceType
        fields = ["name", "manufacturer", "is_cartridge", "description"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["name", "manufacturer", "is_cartridge", "description"]


class DeleteDeviceTypeAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether a device type with `name` exists."""
        name = self.cleaned_data["name"]
        if DeviceType.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No device type with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class SerialConsoleTypeAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = SerialConsoleType
        fields = ["name", "command", "comment", "has_ipmi_sol"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["name", "command", "comment", "has_ipmi_sol"]


class DeleteSerialConsoleTypeAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether a serial console type with `name` exists."""
        name = self.cleaned_data["name"]
        if SerialConsoleType.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No serial console type with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=100,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class SystemAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = System
        fields = ["name", "virtual", "allowBMC", "allowHypervisor", "administrative"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["name", "virtual", "allowBMC", "allowHypervisor", "administrative"]


class DeleteSystemAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether a system with `name` exists."""
        name = self.cleaned_data["name"]
        if System.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No system with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class ArchitectureAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = Architecture
        fields = ["name", "dhcp_filename", "contact_email", "default_profile"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["name", "dhcp_filename", "contact_email", "default_profile"]


class DeleteArchitectureAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether an architecture with `name` exists."""
        name = self.cleaned_data["name"]
        if Architecture.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No architecture with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class RemotePowerTypeAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = RemotePowerType
        fields = [
            "name",
            "device",
            "username",
            "password",
            "identity_file",
            "architectures",
            "systems",
            "use_port",
            "use_hostname_as_port",
        ]

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
            "device",
            "username",
            "password",
            "identity_file",
            "architectures",
            "systems",
            "use_port",
            "use_hostname_as_port",
        ]


class DeleteRemotePowerTypeAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether a remote power type with `name` exists."""
        name = self.cleaned_data["name"]
        if RemotePowerType.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No remote power type with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=255,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class ServerConfigAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = ServerConfig
        fields = ["key", "value"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["key", "value"]


class DeleteServerConfigAPIForm(forms.Form, BaseAPIForm):
    def clean_key(self) -> str:
        """Check whether a server configuration entry with `key` exists."""
        key = self.cleaned_data["key"]
        if ServerConfig.objects.filter(key__iexact=key).count() == 0:
            self.add_error("key", "No server configuration entry with this key")
        return key

    key = forms.CharField(
        label="Key",
        max_length=100,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "key",
        ]


class SingleTaskAPIForm(SingleTaskForm, BaseAPIForm):
    def get_order(self) -> List[str]:
        """Return input order."""
        return ["task", "arguments", "priority"]


class DeleteSingleTaskAPIForm(forms.Form, BaseAPIForm):
    def clean_id(self) -> int:
        """Check whether a single task with `id` exists."""
        task_id = self.cleaned_data["id"]
        if not SingleTask.objects.filter(pk=task_id).exists():
            self.add_error("id", "No single task with this id")
        return task_id

    id = forms.IntegerField(label="ID")

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "id",
        ]


class DailyTaskAPIForm(DailyTaskForm, BaseAPIForm):
    def get_order(self) -> List[str]:
        """Return input order."""
        return ["task", "arguments", "priority", "enabled"]


class DeleteDailyTaskAPIForm(forms.Form, BaseAPIForm):
    def clean_id(self) -> int:
        """Check whether a daily task with `id` exists."""
        task_id = self.cleaned_data["id"]
        if not DailyTask.objects.filter(pk=task_id).exists():
            self.add_error("id", "No daily task with this id")
        return task_id

    id = forms.IntegerField(label="ID")

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "id",
        ]


class EnclosureAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = Enclosure
        fields = ["name", "device_type", "netbox_id", "description", "is_virtual"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["name", "device_type", "netbox_id", "description", "is_virtual"]


class DeleteEnclosureAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether an enclosure with `name` exists."""
        name = self.cleaned_data["name"]
        if Enclosure.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No enclosure with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class DomainArchitectureAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = DomainAdmin
        fields = ["domain", "arch", "contact_email"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["domain", "arch", "contact_email"]


class DeleteDomainArchitectureAPIForm(forms.Form, BaseAPIForm):
    def clean(self) -> Optional[Dict[str, Any]]:
        """Check whether a domain architecture entry for `domain`/`arch` exists."""
        cleaned_data = super().clean()
        if cleaned_data is None:
            return None
        domain = cleaned_data.get("domain")
        arch = cleaned_data.get("arch")
        if domain and arch:
            if not DomainAdmin.objects.filter(
                domain__name__iexact=domain, arch__name__iexact=arch
            ).exists():
                self.add_error(
                    None, "No supported architecture entry for this domain/arch"
                )
        return cleaned_data

    domain = forms.CharField(
        label="Domain",
        max_length=200,
    )

    arch = forms.CharField(
        label="Architecture",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "domain",
            "arch",
        ]


class DomainAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = Domain
        fields = [
            "name",
            "cobbler_server",
            "cobbler_server_username",
            "cobbler_server_password",
            "tftp_server",
            "cscreen_server",
            "ip_v4",
            "ip_v6",
            "subnet_mask_v4",
            "subnet_mask_v6",
            "enable_v4",
            "enable_v6",
            "dynamic_range_v4_start",
            "dynamic_range_v4_end",
            "dynamic_range_v6_start",
            "dynamic_range_v6_end",
        ]

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
            "cobbler_server",
            "cobbler_server_username",
            "cobbler_server_password",
            "tftp_server",
            "cscreen_server",
            "ip_v4",
            "ip_v6",
            "subnet_mask_v4",
            "subnet_mask_v6",
            "enable_v4",
            "enable_v6",
            "dynamic_range_v4_start",
            "dynamic_range_v4_end",
            "dynamic_range_v6_start",
            "dynamic_range_v6_end",
        ]


class DeleteDomainAPIForm(forms.Form, BaseAPIForm):
    def clean_name(self) -> str:
        """Check whether a domain with `name` exists."""
        name = self.cleaned_data["name"]
        if Domain.objects.filter(name__iexact=name).count() == 0:
            self.add_error("name", "No domain with this name")
        return name

    name = forms.CharField(
        label="Name",
        max_length=200,
    )

    def get_order(self) -> List[str]:
        """Return input order."""
        return [
            "name",
        ]


class NetworkInterfaceAPIForm(forms.ModelForm, BaseAPIForm):  # type: ignore
    class Meta:  # type: ignore
        model = NetworkInterface
        fields = ["primary", "mac_address", "ip_address_v4", "ip_address_v6"]

    def get_order(self) -> List[str]:
        """Return input order."""
        return ["primary", "mac_address", "ip_address_v4", "ip_address_v6"]
