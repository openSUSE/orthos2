.. _`machines`:

********
Machines
********

Concepts
########

Machines are the elementary objects in Orthos. They are entities like Servers, Desktop PCs, Virtual Machines (VM),
Baseboard Management Controller (BMC), Remote Power devices etc. Machines can be administrative in order to serve as
serial console, DHCP server etc. Administrative machines typically are productive and must not be touched. Users are
able to reserve machine objects. The following figure shows the machine object organization in general:

.. code-block::

    -------------
    | DeviceType |
    -------------
          |
    -------------    -----------------
    | Enclosure |    |  RemotePower  |
    -------------    -----------------
          |         /
    -------------  / -----------------
    |  Machine  |----| SerialConsole |
    -------------    -----------------




.. _`reservation-expiry`:

Expiry of reservations
######################

Reservations with an end time are released automatically. A machine is released within about five minutes after the
end time of its reservation. Permanent reservations and administrative machines are never released automatically.

.. warning::

   **Upgrade note:** The automatic release is enforced from the first start of the Taskmanager after the upgrade. This
   also applies to all reservations that have **already expired** before the upgrade: they are released within seconds
   after the first start. Machines with *autoreinstall* enabled are reinstalled with their default profile when they are
   released, and VM guests whose VM host has *Delete automatically* enabled are deleted. Review expired reservations
   before upgrading and extend those that are still needed.

See also :doc:`../userguide/daily_tasks` for the daily reminder emails.

Machine fields description
##########################

FQDN (required)
===============

The fully qualified domain name must be DNS resolvable by the Orthos server. The domain must be valid according to the valid domain endings configured in Server Configurations (key domain.validendings).

Example: bach.arch.suse.de


Architecture (required)
=======================

The architecture of the machine. The architecture should be equal to uname -m output of the Linux system running in the machine-to-be.

Example: x86_64

System (required)
=================

The type of system of the machine.

Example: VM, BMC, BareMetal, LPAR, Desktop, RemotePower etc.

Serial number/Product code/Device Type
=======================================

Specified by the manufacturer. Mostly there is a sticker with the serial number and the product code on the machine's chassis, which has to be entered here.

Example: Serial number: GPKLDV6120104 / Product code: MAKL1K1PFB / Device Type: Knights Landing

Kernel option
=============

Kernel options are passed via boot loader to the kernel. New values can be set here, or appended with a plus (+). You can find explanations of the kernel options in the GRUB 2 documentation.

Administrative machine
======================

Important and productive administration servers inside the orthos network environment like DHCP, remote power switches, etc. "Do not touch"!

Example: RemotePower, SerialConsole, DHCP Server etc.

NDA Hardware
============

It marks machines from the Non-disclosure Agreement (NDA) program. Do not publish any details of these machines! If you exchange info like lspci or whatever
hardware specifics, make sure that the bug you post this info in is marked private and people are aware of the sensitivity of the data you post/send.

Active
======

Machine is active and can be used from everybody. If deactivated (adminstrator rights needed), the machine is hidden for ordinary users.

Dedicated VM host
=================

It marks whether the machine can be used as VM host in Orthos. VM guests can then be created on the machine and again managed by Orthos.

Delete automatically
====================

Determine whether the VM Guest is deleted after the end of the reservation.

Max VMs
=======

Maximum number of possible guest systems on the VM host. The number of VM guests depends on the hardware properties of the host.

Virtualization API
==================

The solution that provides virtualization on the host system.

Example: libvirt etc.

Check connectivity
==================

Determined whether and how Orthos checks the accessibility of the machine.

Example: Ping, SSH or SSH with login

See :ref:`machine-checks` for what is checked and how.

Collect system information
==========================

Orthos can scan the machines and make them available to the system for information.

Example: dmesg, dmicode etc.

See :ref:`machine-checks` for which checks collect which data.

TFTP server
===========

Override TFTP server used for network boot (corresponds to the ``next_server`` ISC ``dhcpd.conf`` variable)

DHCP filename
=============

Here you can store a machine-specific boot file for PXE and UEFI. See also the GRUB2 documentation.

NETWORK INTERFACE description
#############################

Primary
=======

A single of the many interfaces of a machine can be the primary one. This interface is supposed to receive a static IP
that will have the primary DNS name of the machine.

MAC Address
===========

The physical address of the network interface. This is the main point for synchronizing network interfaces between
NetBox and Orthos2.

IPv4 Address
============

The IPv4 address of the interface. No more then a single one is supported at the moment.

IPv6 Address
============

The IPv6 address of the interface. No more then a single one is supported at the moment.

Name
====

The human readable name of the interface. Does not have to match the interface naming on the host.

Ethernet Type
=============

The auto-detected type of the interface.

Driver Module
=============

The auto-detected linux kernel driver of the interface.

NetBox Last Fetched At
======================

The datestampt when the interface was last fetched from NetBox.

BMC description
###############

A machine can have several Baseboard Management Controllers (BMCs), e.g. PowerPC machines with two service processors.
BMCs are listed in the "Management Interfaces" section of the "Network Interfaces" tab of a machine. Superusers can add
further BMCs with the "+" button there.

Adding, editing and deleting BMCs, in the web frontend as well as with the ``ADD bmc``/``EDIT bmc``/``DELETE bmc`` API
commands, is restricted to superusers, because a BMC determines where power actions and their credentials are sent to.

``ADD bmc <fqdn>`` adds a BMC to a machine. ``ADD enclosurebmc <name>`` adds a BMC to the enclosure of that name in the
same way, with the same form and the same superuser restriction. ``EDIT bmc <id>`` and ``DELETE bmc <fqdn>`` work for
the BMCs of machines and of enclosures; the owner of an existing BMC can't be changed. ``INFO enclosure <name>`` lists
the BMCs of an enclosure, the primary BMC first, with masked passwords.

Machine and enclosure BMCs
==========================

A BMC belongs either to a machine or to an enclosure (see :doc:`systems_and_enclosures`). Enclosure BMCs are meant for
hardware where one management controller serves several machines, for example the service processors (FSPs) of an IBM
Power frame whose LPARs are the machines.

The effective BMCs of a machine are its own BMCs if it has at least one. Only a machine without own BMC uses the BMCs
of its enclosure, and only if its system has "Allow BMC" set (for IBM Power LPARs enable it on the "LPAR PowerPC"
system). There is no fallback at runtime: an unreachable own BMC doesn't make the enclosure BMC take over.

Remote power and the IPMI serial console (including the deactivation of SOL sessions) only use the own primary BMC of
the machine. An enclosure BMC would switch the power of the whole frame or open the console of the frame, so a BMC
fence agent or an IPMI serial console type is rejected for a machine that only has enclosure BMCs.

s390x machines have no BMC in Orthos 2: power goes through hypervisor fence agents (for example ``fence_zvm_suse`` or
the LPAR fence agent) and the console uses the "s390" serial console type, so shared BMCs don't apply to them.

Primary
=======

Exactly one BMC of a machine is the primary one, and the same applies to the BMCs of an enclosure. The first BMC of a
machine or enclosure becomes the primary BMC automatically. Use the "Make primary" button (or the ``primary`` flag of
the ``ADD bmc``/``ADD enclosurebmc``/``EDIT bmc`` API commands) to promote another BMC; the previous primary BMC is
demoted. When the primary BMC is deleted, the oldest remaining BMC becomes primary.

Remote power and the IPMI serial console only use the own primary BMC of the machine. In serial console types it is
available as the template variable ``bmc``.

``machine.bmc`` and the ``bmc``/``bmc_*`` fields of the API return the primary effective BMC: the own primary BMC of
the machine or, for a machine without own BMC, the primary BMC of its enclosure. All effective BMCs are listed in the
``bmcs`` field of the API.

Adding, editing or deleting a BMC of a machine and making it primary, in the web frontend, with the API or by a NetBox
import, update the Cobbler system and the serial console configuration of the machine automatically.

Cobbler
=======

A BMC that only one machine uses is added to the Cobbler system of that machine as an own network interface of type
``bmc``. The primary effective BMC is named ``<fqdn>-bmc``, additional BMCs ``<fqdn>-bmc-<id>``. BMC interfaces in
Cobbler that don't belong to an effective BMC of the machine anymore are removed on the next Cobbler update of the
machine.

.. _shared-bmcs:

Shared BMCs
===========

An enclosure BMC is shared while two or more active machines of the same Cobbler server use it (counted over all
domains that the Cobbler server serves). Cobbler rejects the same MAC address, IP address or host name on several
systems, so a shared BMC is written as a dedicated Cobbler system of its own:

* name: the FQDN of the BMC
* comment: ``Shared BMC managed by Orthos 2``
* netboot disabled
* image: the image named by the server configuration ``cobbler.bmc.placeholder.image``
* one network interface ``<bmc-fqdn>-bmc`` of type ``bmc`` with the MAC address, DNS name and IP addresses of the BMC

The dedicated system gets a DHCP entry like every other BMC interface, but it never netboots. ``cobbler-http-sd``
discovers it like any other BMC.

Orthos 2 converts between both representations whenever the number of machines that use a BMC changes: a BMC is added,
changed, moved or deleted; a machine is added to or removed from the enclosure, activated or deactivated, or moved to
another system or domain; a machine gets or loses its own BMC. The dedicated system is removed before the BMC becomes
an interface of its single remaining user again, and the interfaces are removed before the dedicated system is created.
Inactive machines don't use enclosure BMCs, so their Cobbler systems lose the enclosure BMC interface. Dedicated systems
of BMCs that aren't shared anymore (only systems with exactly the comment above) are removed on every Cobbler server,
also when the enclosure or all its machines were deleted. A Cobbler regeneration does the same, and Cobbler pruning
keeps the dedicated systems of shared BMCs.

If ``cobbler.bmc.placeholder.image`` is empty or the image doesn't exist on the Cobbler server, shared BMCs aren't
written to that Cobbler server at all and an error is logged.

The placeholder image is managed like all other Orthos 2 profiles and images, for example with the Terraform provider
for Cobbler:

.. code-block:: terraform

    resource "cobbler_image" "orthos2_bmc_placeholder" {
      name       = "orthos2-bmc-placeholder"
      file       = "/dev/null" # never booted; Cobbler only checks the path format
      image_type = "direct"
      comment    = "Placeholder for shared BMCs managed by Orthos 2"
    }

Then set the server configuration ``cobbler.bmc.placeholder.image`` to ``orthos2-bmc-placeholder``.

FQDN (required)
===============

The fully qualified domain name of the Baseboard Management Controller (BMC).

MAC Address (required)
======================

The physical address of the network interface of the BMC. BMCs are matched by their MAC address when they are fetched
from NetBox.

Username (optional)
===================

The username to log in to the BMC. Leave it empty for BMCs that only use a password, for example the IPMI of the
IBM Power ASMI. A username always needs a password.

If both username and password are empty, the server configuration keys ``remotepower.default.username`` and
``remotepower.default.password`` are used. If only the password is set, Orthos sends no username to Cobbler and does
not use ``remotepower.default.username``.

Password
========

The password to log in to the BMC.

Fence Agent (required)
======================

The Remote Power Type (fence agent) used to control power through the BMC, see :doc:`remote_power_type`.

IPv4 Address / IPv6 Address
===========================

The IP addresses of the BMC. They must be part of the network of the domain of the BMC.

SERIAL CONSOLE description
##########################

Type
====

Access type to the serial console of the machine.

Example: Telnet, IPMI, free command etc

Baud rate
=========

Serial console transfer rate.

Example: 115200, 57600, 9600

Kernel device
=============

Kernel device on which the kernel outputs the serial signal.

Example: ttyS, ttyAMA, ttyUSB etc.

Kernel device number
====================

Kernel device number that is appended to the kernel device.

Example: 0, 1 etc.

Dedicated console server
========================

A dedicated console server is an embedded device which is only for merging multiple consoles and then deploying. Access
is via telnet. Access to the console runs via the CScreen srever.

Example: sconsole3.arch.suse.de

Port
====

Network port for accessing the serial console.

Command
=======

A free command can be entered here.

Example: telnet sconsole3.arch.suse.de 2008

Comment
=======

Free-text comment for this serial console configuration.

REMOTE POWER description
########################

Fence Agent
===========

The Remote Power Type (fence agent) used to control power for this machine. Available choices depend on whether the
machine is a BMC, a Hypervisor, or has a Remote Power Device assigned, see :doc:`remote_power_type`.

Remote power device
===================

Here a RemotePower device can be selected, it must be created similar to a machine.

Example: rpower1.arch.suse.de

Port
====

Network port for accessing the RemotePower.

Comment
=======

Free-text comment for this remote power configuration.

Options
=======

The option to append to the fence agents call. See individual fence agent for available parameters.

Delete a machine
################

There is no "Delete" button for a machine in the web frontend; a machine can currently only be deleted via the API
(``DELETE`` command). All related sub-objects (network interfaces, BMC, serial console, remote power, journal entries,
etc.) are deleted together with the machine. If the ``serialization.execute`` key is enabled (the default), a copy of
each deleted machine object is stored in the form of a file beforehand. The format (JSON, Yaml) as well as the target
directory can be set via the server configuration.

Further configuration information can be found in the :ref:`admin-guide` (``serialization.*``).

.. note::

    When running in production mode, make sure the target directory (``serialization.output.directory``) can be written
    by the webserver user.


Journal
=======

Journal entries are a read-only copy of the NetBox journal of a machine. The daily NetBox fetch (``DailyNetboxFetch``)
mirrors them into Orthos 2: entries are created, updated and removed to match NetBox. Only machines with a NetBox ID
are synchronized. Local entries without a NetBox ID (legacy annotations) are left untouched until migrated.

To upload the legacy annotations to NetBox, run once with a NetBox token that has write permission:

.. code-block:: shell

    export ORTHOS2_NETBOX_WRITE_TOKEN=<token>
    python3 manage.py migrate_journal_to_netbox --dry-run
    python3 manage.py migrate_journal_to_netbox

Machines without a NetBox ID are skipped and listed. Add them to NetBox, set their NetBox ID in Orthos 2 and run the
command again; it only uploads entries that are not in NetBox yet.
