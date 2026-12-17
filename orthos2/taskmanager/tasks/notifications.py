import logging
from typing import Any, Dict

from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.formats import date_format

from orthos2.data.exceptions import ReleaseException
from orthos2.data.models import Domain, DomainAdmin, Machine
from orthos2.taskmanager.models import Task
from orthos2.taskmanager.tasks.reservations import release_machine_if_expired
from orthos2.utils.misc import get_domain, send_email

logger = logging.getLogger("tasks")


class SendRestoredPassword(Task):
    """Generate the email with the restored password for a user and sends it."""

    def __init__(self, user_id: int, new_password: str) -> None:
        self.user_id = user_id
        self.new_password = new_password

    def execute(self) -> None:
        """Execute the task."""
        try:
            user = User.objects.get(pk=self.user_id)

            subject = "Orthos password restored"
            message = """Hi {username},

Your Orthos password has been restored.

  Login:    {username}
  Password: {password}


Regards,
Orthos""".format(
                username=user.username, password=self.new_password
            )  # type: ignore

            send_email(user.email, subject, message)  # type: ignore

        except User.DoesNotExist:
            logger.error("User not found: id=%s", self.user_id)
        except Exception as e:
            logger.exception(e)


class SendReservationInformation(Task):
    """Generate reservation information email for user and sends it."""

    def __init__(self, user_id: int, fqdn: str) -> None:
        self.user_id = user_id
        self.fqdn = fqdn

    def execute(self) -> None:
        """Execute the task."""
        try:
            user = User.objects.get(pk=self.user_id)
            machine = Machine.objects.get(fqdn=self.fqdn)

            subject = "Reservation of {}".format(machine.fqdn)
            message = """Hi {username},

The machine {fqdn} was just reserved for you.

To login, just SSH to {fqdn} or {ip}.

If you have any problems, contact <{support_contact}>.""".format(
                username=user.username,  # type: ignore
                fqdn=machine.fqdn,
                ip=machine.ip_address_v4,
                support_contact=machine.get_support_contact(),
            )

            if machine.has_remotepower():
                message += """

To reset the machine if the kernel has crashed, you can use the remote power
switch capability. Just use the Orthos web interface at:

  {url}

Or use the following commandline interface command:

  (orthos) POWER {fqdn} REBOOT""".format(
                    url=settings.BASE_URL + "/machine/" + str(machine.pk),
                    fqdn=machine.fqdn,
                )

            if machine.has_serialconsole():
                message += """

For a serial console, establish a SSH login on {serialconsole_fqdn} and
follow the instructions on the screen.""".format(
                    serialconsole_fqdn=machine.fqdn_domain.cscreen_server.fqdn  # type: ignore
                )

            reserved_until = machine.reserved_until
            if reserved_until is None:
                message += "\n\nThe machine reservation is permanent."
            else:
                message += (
                    "\n\nRemember that the machine reservation ends at {}.".format(
                        date_format(
                            timezone.localtime(reserved_until), "SHORT_DATETIME_FORMAT"
                        )
                    )
                )
                # Reminders are sent by the daily check, so none follows for short reservations.
                if (
                    timezone.localdate(reserved_until) - timezone.localdate()
                ).days >= 2:
                    message += (
                        " You'll get another email as reminder one day before the"
                        " machine gets released automatically."
                    )
            message += """
Information about Orthos can be found here: {orthos2_instance}


Regards,
Orthos""".format(
                orthos2_instance=settings.BASE_URL,
            )

            send_email(user.email, subject, message)  # type: ignore

        except User.DoesNotExist:
            logger.error("User not found: id=%s", self.user_id)
        except Machine.DoesNotExist:
            logger.error("Machine does not exist: fqdn=%s", self.fqdn)
        except Exception as e:
            logger.exception(e)


class CheckReservationExpiration(Task):
    """
    Task that checks for a expiring reservation for one machine.

    Once the end time of the reservation has passed, the machine is released. Before that, reminder
    emails get sent five, two and one day(s) before the end plus on the day of expiration. No email
    is sent for a machine that was released.
    """

    def __init__(self, fqdn: str) -> None:
        self.fqdn = fqdn

    def execute(self) -> None:
        """Execute the task."""
        try:
            machine = Machine.objects.get(fqdn=self.fqdn)

            if not machine.reserved_by or machine.reserved_permanently:
                return

            user = machine.reserved_by
            reserved_until = machine.reserved_until
            if reserved_until is None:
                logger.warning(
                    "Reservation of %s has no end date but is not permanent",
                    machine.fqdn,
                )
                return

            if reserved_until <= timezone.now():
                try:
                    release_machine_if_expired(machine.pk)
                except ReleaseException:
                    logger.info(
                        "Machine %s was already released, nothing to do", machine.fqdn
                    )
                return

            days = (timezone.localdate(reserved_until) - timezone.localdate()).days

            if days > 5 or days in {4, 3}:
                logger.debug(
                    "%sd left for %s@%s", days, user.username, machine.fqdn  # type: ignore
                )
                return

            reserved_until_text = date_format(
                timezone.localtime(reserved_until), "SHORT_DATETIME_FORMAT"
            )
            if days == 1:
                subject = "Reservation of {} expires tomorrow".format(machine.fqdn)
            elif days == 0:
                subject = "Reservation of {} expires today".format(machine.fqdn)
            else:
                subject = "Reservation of {} expires in {} days".format(
                    machine.fqdn, days
                )

            # Build base message
            message = """Hi {username},

The machine reservation for {fqdn} expires at {reserved_until}.

If you need the machine longer, you can just extend the reservation. Just use
the Orthos web interface at:

  {url}

Or use the following commandline interface command:

  (orthos) RESERVE {fqdn}

Please note, that the machine will be setup after reservation expired!
"""

            # Add boot order warning if autoreinstall is enabled and default profile is risky
            from orthos2.utils.distribution import (
                is_manual_installation,
                is_risky_sles_version,
                needs_boot_order_warning,
            )

            boot_warning = ""
            if machine.autoreinstall and machine.architecture.default_profile:
                default_profile = machine.architecture.default_profile
                if needs_boot_order_warning(default_profile):
                    boot_warning = """
BOOT ORDER WARNING
After automatic reinstallation, this machine may not boot properly.
"""

                    if is_risky_sles_version(default_profile):
                        boot_warning += (
                            "  - The default profile uses SLES < 15 SP3, which may have boot order "
                            "issues.\n"
                        )

                    if is_manual_installation(default_profile):
                        boot_warning += (
                            "- The default profile uses manual installation, requiring boot order "
                            "configuration.\n"
                        )

                    boot_warning += """
You may need to manually configure the BIOS/UEFI boot order after reinstallation.
Consider extending your reservation or disabling autoreinstall for this machine.
"""

            message += boot_warning

            message += """
If you have any problems, contact <{support_contact}>.


Regards,
Orthos"""

            message = message.format(
                username=user.username,  # type: ignore
                fqdn=machine.fqdn,
                reserved_until=reserved_until_text,
                url=settings.BASE_URL + "/machine/" + str(machine.pk),
                support_contact=machine.get_support_contact(),
            )

            send_email(user.email, subject, message)  # type: ignore

        except User.DoesNotExist:
            logger.error("User not found for reservation of %s", self.fqdn)
        except Machine.DoesNotExist:
            logger.error("Machine does not exist: fqdn=%s", self.fqdn)
        except Exception as e:
            logger.exception(e)


class CheckMultipleAccounts(Task):
    """
    Inform a user that there are multiple accounts sharing the same email address (local part).

    Example:
        orthos@bar.foo
        orthos@bar.baz
    """

    def __init__(self, user_id: int) -> None:
        self.user_id = user_id

    def execute(self) -> None:
        """Execute the task."""
        try:
            user = User.objects.get(pk=self.user_id)

            prefix = user.email.split("@")[0] + "@"  # type: ignore
            usernames = list(
                User.objects.filter(email__startswith=prefix).values(
                    "username", "email"
                )
            )

            if len(usernames) <= 1:
                return

            subject = "Multiple Accounts found!"
            message = """Hi {username},

We found multiple accounts related to your email address (local part):

{usernames}

Please send a short email to <{contact}> and tell which accounts are in use at
the moment.

This information is needed in order to make Orthos great again!


Regards,
Orthos""".format(
                username=user.username,  # type: ignore
                usernames="\n".join(
                    [
                        "  {} ({})".format(user_["username"], user_["email"])
                        for user_ in usernames
                    ]
                ),
                contact=settings.CONTACT,
            )

            send_email(user.email, subject, message)  # type: ignore

        except User.DoesNotExist:
            logger.error("User not found: id=%s", self.user_id)
        except Exception as e:
            logger.exception(e)


class CheckForPrimaryNetwork(Task):
    """
    Check if a machine has a primary network interface.

    If not, a mail is sent to the administrator.
    """

    def __init__(self, fqdn: str) -> None:
        self.fqdn = fqdn

    def send_warning_mail(self, machine: Machine) -> None:
        domain: Domain = Domain.objects.get(name=get_domain(self.fqdn))
        subject = "{fqdn} has no primary MAC".format(fqdn=self.fqdn)
        domain_admin: DomainAdmin = DomainAdmin.objects.get(
            domain=domain, arch=machine.architecture
        )
        admin_mail = domain_admin.contact_email

        message = """"Hi, {admin}
the machine {fqdn} does not have a primary Networkinterface assigned.
This happens when the MAC address of the primary interface is omitted during machine creation.
Omitting the MAC is only intended as a temporary solution if the MAC is unknown prior to the first boot.
Please enter a valid MAC address as soon as possible.

Regards,
Orthos
""".format(
            fqdn=self.fqdn, admin=admin_mail.split("@")[0]
        )
        send_email(admin_mail, subject, message)

    def execute(self) -> None:
        try:
            machine = Machine.objects.get(fqdn=self.fqdn)
            if not machine.get_primary_networkinterface():
                logger.debug(
                    "%s has no Primary Networkinterface, sending mail", self.fqdn
                )
                self.send_warning_mail(machine)

        except Machine.DoesNotExist:
            logger.error("Machine %s does not exist", self.fqdn)


class SendMachineStatusChange(Task):
    """
    Inform the user who reserved a machine that it went down or came up again.

    Queued by `MachineCheck` when the reachability of a reserved machine changed between two checks. `old` and
    `new` are JSON-serialisable status snapshots with the keys `up`, `ipv4`, `ipv6`, `ssh` and `login`, and
    `checked_at` is the ISO 8601 time of the check that noticed the change.
    """

    def __init__(
        self, fqdn: str, old: Dict[str, Any], new: Dict[str, Any], checked_at: str
    ) -> None:
        self.fqdn = fqdn
        self.old = old
        self.new = new
        self.checked_at = checked_at

    @staticmethod
    def _yes_no(value: Any) -> str:
        return "yes" if value else "no"

    def _format_checked_at(self) -> str:
        checked_at = parse_datetime(self.checked_at)
        if checked_at is None:
            return self.checked_at
        return timezone.localtime(checked_at).strftime("%Y-%m-%d %H:%M %Z")

    def execute(self) -> None:
        try:
            machine = Machine.objects.get(fqdn=self.fqdn)
        except Machine.DoesNotExist:
            logger.error("Machine does not exist: fqdn=%s", self.fqdn)
            return

        user = machine.reserved_by
        if user is None:
            logger.debug("%s is no longer reserved, skip status mail", self.fqdn)
            return
        if not user.email:
            logger.warning(
                "User %s has no email address, skip status mail for %s",
                user.username,
                self.fqdn,
            )
            return

        if self.new.get("up"):
            subject = "{} is up again".format(machine.fqdn)
            change = "is up again"
        else:
            subject = "{} is down".format(machine.fqdn)
            change = "is down (it no longer answers to ping)"

        message = """Hi {username},

The machine {fqdn}, which is reserved by you, {change}.

Status (previous check -> check at {checked_at}):

  Ping (IPv4): {ipv4_old} -> {ipv4_new}
  Ping (IPv6): {ipv6_old} -> {ipv6_new}
  SSH:         {ssh_old} -> {ssh_new}
  Login:       {login_old} -> {login_new}

Orthos checks the status once a day and on every rescan, so the change happened
at some point after the previous check. Details of the machine:

  {url}


Regards,
Orthos""".format(
            username=user.username,
            fqdn=machine.fqdn,
            change=change,
            checked_at=self._format_checked_at(),
            ipv4_old=self.old.get("ipv4"),
            ipv4_new=self.new.get("ipv4"),
            ipv6_old=self.old.get("ipv6"),
            ipv6_new=self.new.get("ipv6"),
            ssh_old=self._yes_no(self.old.get("ssh")),
            ssh_new=self._yes_no(self.new.get("ssh")),
            login_old=self._yes_no(self.old.get("login")),
            login_new=self._yes_no(self.new.get("login")),
            url=settings.BASE_URL + "/machine/" + str(machine.pk),
        )

        send_email(user.email, subject, message)
