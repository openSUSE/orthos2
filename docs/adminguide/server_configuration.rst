********************
Server Configuration
********************

settings.py
###########

The list of settings below can be modified at runtime on the host that hosts the application.
For the settings to take effect, a restart of both Orthos 2 and the Orthos 2 Taskmanager is required.

All defaults are set inside the ``settings.py`` file which is contained in the Python package.
To override them please use the file ``/etc/orthos2/settings``. The settings files follow the Python 3 syntax.

In the Docker-based deployment (``compose.yaml``/``compose.testing.yaml``), ``/etc/orthos2/settings``
is bind-mounted from ``docker/orthos/settings`` into the ``orthos2`` and ``orthos2_taskmanager``
containers. Edit that host file and restart the containers to apply overrides - no image rebuild is
required. Note that the production image disables the file logging handler by default (logs go to
stdout only, for the container runtime to collect); this differs from RPM/bare-metal installs, which
still log to ``/var/log/orthos2/default.log`` by default.

NETBOX_URL
==========

URL in the format of ``<protocol>://<fqdn>:<port>``. Specifies the NetBox instance used to retrieve data from.

Environment Variable: ``ORTHOS2_NETBOX_URL``

Default: ``""`` (empty string)

Example: ``https://netbox.orthos2.test``

NETBOX_TOKEN
============

NetBox API Token to retrieve data from the instance specified at ``NETBOX_URL``.

Environment Variable: ``ORTHOS2_NETBOX_TOKEN``

Default: ``""`` (emtpy string)

Example: ``1111111111aaaaaaaa22222222bbbbbbbb333333``

NETBOX_AUTH_SCHEME
==================

The HTTP authentication scheme used for the ``Authorization`` header sent with the ``NETBOX_TOKEN``.

Environment Variable: ``ORTHOS2_NETBOX_AUTH_SCHEME``

Default: ``Bearer``

ServerConfig
############

The list of settings below can be modified at runtime via the Server Configuration page in the web frontend
(Administration → Server Configuration).

``cobbler.prune.enabled``
=========================

Whether to prune orphaned Cobbler records (systems no longer known to Orthos) during Cobbler regeneration.

Default: ``false``

``cobbler.prune.dryrun``
========================

Whether Cobbler pruning only logs what would be removed instead of actually removing it. Only relevant if
``cobbler.prune.enabled`` is ``true``.

Default: ``true``

``cobbler.bmc.placeholder.image``
=================================

Name of the Cobbler image that the dedicated Cobbler systems of shared BMCs reference. Cobbler requires a profile or
an image on every system; such a system is never booted, so the image only has to exist on every Cobbler server that
serves machines with shared BMCs. Orthos 2 never creates the image, see :ref:`shared-bmcs` for a Terraform example.

If the value is empty or the image doesn't exist on a Cobbler server, shared BMCs aren't written to that Cobbler
server at all and an error is logged. They are never written as a network interface of one of the machines that use
them.

Default: empty

Example: ``orthos2-bmc-placeholder``

``domain.validendings``
=======================

List of valid network domain endings. All FQDN's must match at least one of these.
Multiple endings can be separated by a comma.

Leave empty if all domains should be accepted.

Default: ``orthos2.test, sub.orthos2.test``

Example: ``orthos2.test, sub.orthos2.test, other.orthos2.test``

``mail.from.address``
=====================

Sender field of the emails sent by Orthos.

Default: ``orthos-noreply@domain.de``

``mail.notify.statuschange``
============================

Whether the user who reserved a machine gets an email when the machine goes down (no longer answers to ping) or
comes up again. The status is compared during the machine status check (the daily ``DailyMachineChecks`` task and
manual rescans), so a change is reported at the next check after it happened.

No email is sent for machines that are not reserved, for administrative machines, for machines with connectivity
checks disabled, or for machines that have never been checked before. Sending requires
``orthos.debug.mail.send`` to be ``true`` as well.

Default: ``false``

``mail.smtprelay.fqdn``
=======================

The SMTP server that is used to send mails. That should be a company-internal server.

Default: ``relay.mail-server.de``

``mail.subject.prefix``
=======================

Subject prefix of the emails sent by Orthos. Each mail gets the prefix before the subject itself (e.g.:
``[ORTHOS] Orthos password restored``).

A whitespace after the prefix is recommended.

Default: ``[ORTHOS]<whitespace>``

``mail.validdomains``
=====================

List of valid domains for new users' email addresses on self-registration. Multiple domains can be separated by a
comma.

No default; if this key is not configured, new-account email validation fails for every address.

Example: ``orthos2.test, sub.orthos2.test``

``orthos.api.welcomemessage``
=============================

Orthos can show you a welcome message, this can be set here.

Default: blank

``orthos.bugreport.url``
========================

The path to the online repo is set here. If errors occur in the Orthos code, they can be reported there.

Default: https://github.com/openSUSE/orthos2/issues

``orthos.configuration.inline.begin``
=====================================

It marks the beginning of a code inserted from Orthos configuration into a configuration files.

Example: = — BEGIN ORTHOS SECTION --

``orthos.configuration.inline.end``
===================================

It marks the ending of a code inserted from Orthos configuration into a configuration files.

Example: = — END ORTHOS SECTION --

``orthos.debug.dhcp.write``
===========================

Here the writing of the DHCP configuration can be activated or deactivated.

``orthos.debug.mail.send``
==========================

Here you can activate or deactivate the writing of Orthos Info E-Mails.

``orthos.debug.motd.write``
===========================

Here you can activate or deactivate that Orthos the motto of the day when installing a machine.

``orthos.debug.serialconsole.write``
====================================

Here the writing of a cscsreen configuration file on the screen server can be activated or deactivated via Orthos.

``orthos.debug.setup.execute``
==============================

Here you can activate or deactivate the writing of the machine installation files via Orthos.

``orthos.documentation.url``
============================

The path to the Orthos documentation.

Default: https://github.com/openSUSE/orthos2/tree/master/docs

``orthos.web.welcomemessage``
=============================

Here you can enter the Orthos welcome message.

Default: blank

``remotepower.default.password``
================================

Default password for remote power access.

``remotepower.default.username``
================================

Default user for remote power access.

``remotepower.ipmi.command``
============================

Path and command to power cycle over baseboard management controller (ipmitool).

Default: ``/usr/bin/ipmitool -I lanplus -H {{ machine.bmc.fqdn }} -U {{ ipmi.user }} -P {{ ipmi.password }} power {{ action }}``

``serialconsole.ipmi.password``
===============================

Password for serial over LAN(SOL) over the baseboard management controller. Only used if the BMC of the machine has
neither a username nor a password.

Default: xxxxxxx

``serialconsole.ipmi.username``
===============================

User for serial over LAN(SOL) over the baseboard management controller. Only used if the BMC of the machine has
neither a username nor a password, so a BMC that only has a password logs in without a username.

Default: oroot

``serialization.execute``
=========================

Whether a copy of a machine object is stored as a file before it is deleted, see :doc:`machine` ("Delete a
machine").

Default: ``false`` (if unset, no backup is written)

``serialization.output.directory``
==================================

Local directory where the machine object copies are stored after deleting a machine
(see :ref:`machines` for more information).

Default: ``/tmp``

Example: ``/usr/share/grave``

``serialization.output.format``
===============================

Data format for the machine object copies after deleting a machine. Valid formats
are ``json`` and ``yaml`` (see :ref:`machines` for more information).

Default: ``json``

Example: ``yaml``

``setup.execute.command``
=========================

Here you can store a script that executes Orthos during installation.

Example: /srv/tftpboot/grub2/scripts/setup.py --mac {{ machine.mac_address }} --fqdn {{ machine.fqdn }} --arch {{ machine.architecture.name }} --default {{ choice }} --kernel-options "{{ machine.kernel_options }}" {% if machine.serialconsole %}--serial-console true --serial-baud {{ machine.serialconsole.baud_rate }} --serial-line {{ machine.serialconsole.kernel_device }}{% else %}--serial-console false{% endif %}

``ssh.keys.paths``
==================

File path(s) to private SSH keys. Multiple paths can be separated by a comma.
In production mode (running e.g on Apache webserver), absolute paths should be used.
Each SSH connection tries all keys until one of them matches.

Used by the connections that Orthos opens itself with the Paramiko library, by the ``ssh`` and ``scp`` commands and by
the Ansible scan (passed as ``-i <key>`` for every path that is an existing file). The ``ssh``, ``scp`` and Ansible
connections ignore this setting if ``ssh.use.systemuser`` is ``true``. Always use absolute paths: relative paths are
resolved against the working directory of the respective process (the task manager runs from ``/``, Ansible from
``/usr/lib/orthos2/ansible``). Configured files that do not exist are skipped by the ``ssh`` and ``scp`` commands and
Ansible and logged at debug level. If the machines do not accept the listed keys, see the upgrade note in
:ref:`machine-checks-ssh`.

Default: ``./keys/orthos2-master-test``

Example: ``/root/.ssh/id_rsa_cobbler_server, /root/.ssh/id_rsa_sconsole``

``ssh.remote.become``
=====================

Whether Ansible escalates privileges after logging in as ``ssh.remote.user``. Only the Ansible scan uses it. The
Paramiko connections and the ``ssh`` and ``scp`` commands never escalate privileges.

Default: ``bool:false``

``ssh.remote.become.method``
============================

The privilege escalation method Ansible uses if ``ssh.remote.become`` is ``bool:true``. Must consist of lowercase
letters, digits and underscores and start with a letter, otherwise a warning is logged and the default is used.

Default: ``sudo``

``ssh.remote.user``
===================

The user Orthos logs in as on the machines, for the Paramiko connections, the ``ssh`` and ``scp`` commands and Ansible.
Serial console servers always use their own user ``_cscreen``. The name must match
``^[A-Za-z_][A-Za-z0-9_.-]*\$?$``. An empty or missing value silently uses the default; an invalid value logs a warning
and the default is used.

Default: ``root``

``ssh.scripts.local.directory``
===============================

Local directory holding scripts determined for remote execution (e.g. for machine checks).

Default: ``./scripts``

``ssh.scripts.remote.directory``
================================

Remote directory where scripts get copied before they get run on the remote system.

Default: ``/tmp/orthos-scripts``

``ssh.timeout.seconds``
=======================

Set the SSH connecting timeout (in seconds).

Default: ``10``

``ssh.use.systemuser``
=======================

Whether the SSH connections that Orthos opens with the Paramiko library, the ``ssh`` and ``scp`` commands and Ansible
use the local system user's own SSH configuration (``~/.ssh/config``, including its ``IdentityFile`` entries) instead of
the key files configured in ``ssh.keys.paths``. If set to ``true``, Paramiko takes the user name from a ``User`` line in
``~/.ssh/config`` if there is one, which overrides ``ssh.remote.user`` and ``_cscreen``. The ``ssh`` and ``scp``
commands and Ansible always use ``ssh.remote.user``. See :ref:`machine-checks-ssh`.

Default: ``false``

``tasks.daily.executiontime``
=============================

Time at which the daily tasks are started. Must be in 24h format.

Default: ``00:00``

``tasks.reservations.release.interval.seconds``
===============================================

Seconds between two runs of the task that releases expired reservations. The value is read when the Taskmanager
starts, so changing it requires a restart. Values that are not a positive integer are ignored.

Default: ``300``

``tasks.results.retention.hours``
=================================

Number of hours the results of tracked background tasks (e.g. power actions) are kept. Older results are deleted by
the daily task ``DailyTaskResultCleanup``, so a result stays available for up to this time plus one day.

Default: ``24``

``virtualization.libvirt.bridge``
==================================

The network bridge on the libvirt host that new virtual machines are attached to.

No default; VM creation fails with an error if this key is not configured.

Example: ``br0``

``virtualization.libvirt.images.directory``
===========================================

Here stores Orthos the images for the virtual machines.

Default: /mounts/users-space/archteam/orthos-vm-images

``virtualization.libvirt.ovmf.path``
====================================

Here is the path for the KVM Support UEFI Binary defined.

Default: usr/share/qemu/ovmf-x86_64-opensuse.bin
