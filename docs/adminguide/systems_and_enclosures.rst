**********************
Systems and Enclosures
**********************

Systems
#######

Systems are assigned to the machines accordingly, here the type of machine is determined. Most known systems are already stored in Orthos.

.. code-block::

    -------------
    | Enclosure |
    -------------
          |
          |
    -------------     ------------
    |  Machine  |-----|  System  |
    -------------     ------------

System fields description:

Name (required)
===============

Exact name of the system.

Example: BMC, Desktop, LPAR PowerPC etc.

Virtual
=======

Use this if the system a virtual system (VM Gast).

Allow BMC
=========

Whether a network interface can be assigned to a machine of this system to serve as its BMC.

Machines of this system that have no BMC of their own use the BMCs of their enclosure. Enable it, for example, on the
"LPAR PowerPC" system so that IBM Power LPARs use the service processors of their frame. Without it, machines of the
system never use enclosure BMCs; enclosures are created automatically from host names, so virtual machines often share
an enclosure as well. Changing "Allow BMC" doesn't update Cobbler by itself, so run a Cobbler regeneration
afterwards.

Allow Hypervisor
================

Whether machines of this system may be marked as a dedicated VM host and serve virtual machines.

Administrative
==============

Machines that are declared as administrative are machines that belong to the Orthos system and network management. These machines cannot be reserved by the user.

Example: RemotePower

Enclosures
##########

Under Enclosures the case (unit) is defined. A parent name for a unit with several devices can be defined. Several machines can then be assigned to the enclosure. If you create a machine object and you do not specify an enclosure, the name of the enclosure is formed from the FQDN of the machine.

.. code-block::

    -------------
    | DeviceType |
    -------------
          |
          |
    -------------     -----------
    | Enclosure |-----| Machine |
    -------------     -----------

System fields description:

Name (required)
===============

Name of the Enclosure.

Device Type
===========

Here the machine device type is specified, this usually comes via the manufacturer.

Description
===========

Since Enclosure is the generic term of a complete system, this should be as precise as possible.

Is Virtual
==========

Whether the enclosure is a Virtual Machine or a Device in NetBox. Determines whether NetBox comparisons/fetches
treat it as a VM or a physical device.

NetBox ID
=========

The ID that NetBox gives to the object. This is used for location synchronization and to import the BMCs of the
enclosure, see :ref:`netbox-bmc-import`.

BMCs
====

An enclosure can own BMCs, for example the service processors (FSPs) of an IBM Power frame. The machines of the
enclosure use them if they have no BMC of their own and their system has "Allow BMC" set. A BMC of a machine always
takes precedence over the BMCs of its enclosure; there is no fallback at runtime.

An enclosure BMC that two or more active machines of one Cobbler server use is shared and written to Cobbler as a
dedicated system instead of a network interface of a machine, see :ref:`shared-bmcs`. An enclosure BMC is never used
for remote power or the IPMI serial console of a machine, because it would switch or open the whole frame.

s390x machines have no BMC in Orthos 2 (power goes through hypervisor fence agents such as ``fence_zvm_suse``, the
console through the "s390" serial console type), so enclosure BMCs don't apply to them.

.. _netbox-bmc-import:

BMCs from NetBox
================

The NetBox import creates and updates BMCs from the management interfaces (the interfaces that are marked as
"management only") of a NetBox device:

- The import of a machine reads the management interfaces of the NetBox device of the machine and creates BMCs of the
  machine. It only does so for systems that have "Allow BMC" set.
- The import of an enclosure reads the management interfaces of the NetBox device of the enclosure and creates BMCs of
  the enclosure. Virtual enclosures are skipped.

A management interface is only imported if it has a MAC address, at most one IPv4 and one IPv6 address with the same
DNS name, a value in the custom field ``fence_agent`` and if that fence agent is known to Orthos 2. BMCs are matched by
their MAC address. A BMC with that MAC address that belongs to the other kind of owner, or to another machine or
enclosure, is never taken over; the import logs a warning and skips the interface. Remove the BMC from its current
owner first if it should move.

A single server is only one device in NetBox, so enclosure and machine have the same NetBox ID. In this case the
enclosure import skips the management interfaces, because the import of the machine owns them. They become BMCs of the
machine and not of the enclosure.

The comparison with NetBox of an enclosure also compares the BMCs of the enclosure. The results are shown below the
enclosure data on the NetBox comparison tab of the enclosure.
