import logging
import re
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple, Union

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import models
from django.template import Context, Template
from django.utils.safestring import SafeString

from .serialconsoletype import SerialConsoleType
from .serverconfig import ServerConfig

if TYPE_CHECKING:
    from orthos2.data.models.bmc import BMC
    from orthos2.types import (
        MandatoryMachineOneToOneField,
        MandatorySerialConsoleTypeForeignKey,
    )

logger = logging.getLogger("models")


_SCREENRC_SAFE = re.compile(r"[A-Za-z0-9@%+=:,./_-]+")


def screenrc_quote(value: str) -> str:
    """
    Quote a value so that screen passes it as one literal argument from a screenrc command line.

    Inside single quotes, screen takes every character literally, so the value is single-quoted. An embedded single
    quote ends the quoting, is escaped with a backslash, and the quoting starts again. Values that consist only of
    safe characters stay unquoted.

    :raises ValueError: If the value contains a line break or a NUL byte, which a screenrc line can't hold.
    """
    if any(char in value for char in ("\n", "\r", "\x00")):
        raise ValueError("Value for the screenrc contains a line break or a NUL byte")
    if _SCREENRC_SAFE.fullmatch(value):
        return value
    return "'" + value.replace("'", "'\\''") + "'"


def resolve_ipmi_credentials(bmc: Optional["BMC"]) -> Tuple[str, str]:
    """
    Return the IPMI username and password for the serial console of a BMC.

    The credentials of the BMC are used as soon as it has a username or a password, so a BMC that only uses a password
    (e.g. the IPMI of IBM Power ASMI) gets an empty username. The ``serialconsole.ipmi.username`` and
    ``serialconsole.ipmi.password`` defaults are only used if the BMC has neither.
    """
    if bmc is not None and (bmc.username or bmc.password):
        return bmc.username or "", bmc.password or ""
    config = ServerConfig.get_server_config_manager()
    username = config.by_key("serialconsole.ipmi.username", "") or ""
    password = config.by_key("serialconsole.ipmi.password", "") or ""
    return username, password


class SerialConsole(models.Model):

    BAUD_RATE_CHOICES = (
        (2400, "2400"),
        (4800, "4800"),
        (9600, "9600"),
        (19200, "19200"),
        (38400, "38400"),
        (57600, "57600"),
        (115200, "115200"),
    )

    # Predefine some and add more if needed
    TTY_CHOICES = (
        ("ttyS", "ttyS"),
        ("ttyUSB", "ttyUSB"),
        ("ttyAMA", "ttyAMA"),
        ("hvc", "hvc"),
        ("None", "None"),
    )

    class Meta:  # type: ignore
        verbose_name = "Serial Console"

    machine: "MandatoryMachineOneToOneField" = models.OneToOneField(
        "data.Machine", on_delete=models.CASCADE, primary_key=True
    )

    console_server: "models.CharField[Optional[str], Optional[str]]" = models.CharField(
        max_length=1024,
        verbose_name="Dedicated console server",
        blank=True,
        null=True,
        help_text="DNS resolvable hostname (FQDN) to serial console server",
    )

    stype: "MandatorySerialConsoleTypeForeignKey" = models.ForeignKey(
        SerialConsoleType,
        verbose_name="Serial Console Type",
        on_delete=models.CASCADE,
        null=False,
        blank=False,
        help_text="Mechanism how to set up and retrieve serial console data",
    )

    port: "models.SmallIntegerField[Optional[int], Optional[int]]" = (
        models.SmallIntegerField(
            null=True,
            blank=True,
            help_text="On which physical port of the Dedicated Console Server is this machine connected?",
        )
    )

    command: "models.CharField[Optional[str], Optional[str]]" = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        help_text="Use this with the 'command' type. Template matching applies.",
    )

    rendered_command: "models.CharField[Optional[str], Optional[str]]" = (
        models.CharField(
            max_length=1024,
            null=True,
            blank=True,
            help_text="Final command which is constructed using above info and synced to cscreen server"
            " /etc/cscreenrc config",
        )
    )

    comment: "models.CharField[Optional[str], Optional[str]]" = models.CharField(
        max_length=200,
        null=True,
        blank=True,
    )

    baud_rate: "models.IntegerField[int, int]" = models.IntegerField(
        choices=BAUD_RATE_CHOICES,
        default=57600,
    )

    kernel_device: "models.CharField[str, str]" = models.CharField(
        choices=TTY_CHOICES,
        verbose_name="Kernel Device",
        max_length=64,
        null=False,
        default="ttyS",
        help_text="The kernel device string as passed via kernel command line, e.g. ttyS, ttyAMA, ttyUSB,..."
        ' "None" will remove console= kernel paramter',
    )

    kernel_device_num: "models.PositiveSmallIntegerField[int, int]" = (
        models.PositiveSmallIntegerField(
            null=False,
            validators=[MaxValueValidator(1024)],
            default=0,
            verbose_name="Kernel Device number",
            help_text="""The kernel device number is concatenated to the kernel device string (see above).
A value of 1 might end up in console=ttyS1 kernel command line paramter.""",
        )
    )

    def __str__(self) -> str:
        return self.stype.name

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.clean()
        self.rendered_command = self.get_command_record()
        if self.stype:
            super(SerialConsole, self).save(*args, **kwargs)
        else:
            raise ValidationError("No serial console type set!")

    def clean(self) -> None:
        errors: List[Union[ValidationError, str]] = []

        if not hasattr(self, "stype"):
            return

        if self.machine_id is None:  # type: ignore[attr-defined]
            return

        if (
            self.stype.has_ipmi_sol
            and self.machine.own_bmc is None
            and self.machine.has_bmc()
        ):
            errors.append(
                ValidationError(
                    "IPMI serial consoles need a BMC of the machine itself; "
                    "enclosure BMCs can't be used."
                )
            )

        if self.stype.name == "Device":
            if self.kernel_device == "None":
                errors.append(
                    ValidationError(
                        "Please provide a kernel device (e.g. '/dev/ttyS123')!"
                    )
                )

            if not self.baud_rate:
                errors.append(ValidationError("Please provide a baud rate!"))

            # requires: device, baud_rate
            self.command = ""
            self.console_server = None
            self.port = None

        elif self.stype.name == "Telnet":
            if not self.console_server:
                errors.append(
                    ValidationError("Please provide a dedicated console server!")
                )

            if not self.port:
                errors.append(ValidationError("Please provide a port!"))

            # requires: console_server, port
            self.command = ""

        elif self.stype.name == "Command":
            if not self.command:
                errors.append(ValidationError("Please provide a command!"))

        elif self.stype.name == "PowerPC HMC":
            self.kernel_device = "hvc"

        elif self.stype.name == "s390":
            if not self.console_server:
                errors.append(
                    ValidationError("Please provide a dedicated console server!")
                )

            # requires: console server
            self.command = ""
            self.device = ""
            self.port = None

        elif self.stype.name in {"IPMI"}:
            if not self.machine.has_bmc():
                errors.append(
                    ValidationError(
                        "Please add a BMC to the machine [%s]" % self.machine.fqdn
                    )
                )

            # requires: management interface
            self.command = ""
            self.console_server = None
            self.port = None

        elif self.stype.name in {"libvirt/qemu", "libvirt/lxc"}:
            if not self.machine.hypervisor:
                errors.append(
                    ValidationError("No hypervisor found [%s]" % self.machine.fqdn)
                )

            # requires: -
            self.command = ""
            self.console_server = None
            self.port = None

        if errors:
            raise ValidationError(errors)

    def get_command_record(self) -> SafeString:
        """Return cscreen record for serial console."""
        prefix = 'screen -t {{ machine.hostname|ljust:"20" }} -L '
        template = self.stype.command

        if template is None:
            raise ValueError("Template for serial console type not set!")

        bmc = self.machine.own_bmc
        # A BMC deleted after the console was saved must not make the template fall back to the enclosure BMC. A
        # comment keeps the cscreenrc of the other machines on the server intact.
        if self.stype.has_ipmi_sol and bmc is None:
            logger.warning(
                "No IPMI serial console for %s: the machine has no BMC of its own",
                self.machine.fqdn,
            )
            return SafeString(
                f"# {self.machine.hostname}: no IPMI serial console, "
                "the machine has no BMC of its own"
            )
        username, password = resolve_ipmi_credentials(bmc)
        # An empty username becomes '' and stays an argument, otherwise ipmitool takes the next option as the username.
        ipmi: Dict[str, str] = {
            "user": screenrc_quote(username),
            "password": screenrc_quote(password),
        }

        # The cscreenrc is no HTML file, so autoescaping would only corrupt the values.
        context = Context(
            {
                "machine": self.machine,
                "bmc": bmc,
                "ipmi": ipmi,
                "kernel_device": self.kernel_device,
                "kernel_device_num": self.kernel_device_num,
                "baud_rate": self.baud_rate,
                "command": self.command,
                "port": self.port,
                "console_server": self.console_server,
            },
            autoescape=False,
        )
        # The command field may contain template variables itself. Render it on its own instead of rendering the whole
        # result a second time, which would also interpret template syntax in values such as the BMC password.
        if self.command:
            context["command"] = Template(self.command).render(context)
        return Template(prefix + template).render(context)

    def get_comment_record(self) -> SafeString:
        """Return cscreen comment for serial console."""
        comment = 'defhstatus "{{ comment }}"'
        context = Context(
            {
                "comment": self.comment if self.comment else self.stype.comment,
            }
        )
        return Template(comment).render(context)
