*******************
Serial Console Type
*******************

Concepts
########

Here you can set up the different ways to access a serial console. The best known ones like IPMI, ILO2, Telnet, libvirt
etc. are already predefined. The serial console type can then be converted into a machine object under: Machine >
SERIAL CONSOLE > Type can be set.

.. code-block::

    -----------     -----------------------
    | Machine |-----| Serial Console Type |
    -----------     -----------------------

In the following are the fields for the Serial Console Type with explanations.

Serial Console Type fields description
######################################

Name (required)
===============

Name of the Serial Console Type.

Command
=======

Command which is required to access the serial console. In Orthos you use variables/objects to create a serial console
type. These are written in double curly brackets ``{{ ... }}``.

Example: ``virsh -c lxc+ssh://root@{{ machine.hypervisor.fqdn }}/system console {{ machine.hostname }}``

The objects are taken from the machine object or the respective entries at the machine. Such as, for example.

- Hostname = machine.Hostname
- BMC FQDN = machine.bmc.fqdn
- Hypervisor FQDN = machine.hypervisor.fqdn
- Console Server FQDN = console_server.fqdn
- IPMI User = ipmi.user
- IPMI Password = ipmi.password

``ipmi.user`` and ``ipmi.password`` are the username and password of the machine's BMC. If the BMC has neither, the
server configuration keys ``serialconsole.ipmi.username`` and ``serialconsole.ipmi.password`` are used instead. A BMC
that only has a password (e.g. the IPMI of IBM Power ASMI) gets an empty user.

Orthos 2 quotes both values for screen where needed, so that ipmitool gets them exactly as stored, including spaces,
quotes, ``&``, ``$`` and backslashes. An empty user is written as ``''``, so ``-U {{ ipmi.user }}`` still passes an
empty argument. Don't put quotes around ``{{ ipmi.user }}`` or ``{{ ipmi.password }}`` in the command, and use these
two variables instead of ``bmc.username`` and ``bmc.password``, which are not quoted. Line breaks are not possible in
a screen command line, so a BMC username or password with a line break makes the cscreen configuration fail.

Has IPMI SOL
============

Set this for types that connect through IPMI Serial-over-LAN (``ipmitool ... sol activate``). Machines with such a
type get the "Queue SOL Deactivation" button on their machine page. It runs ``ipmitool -I lanplus -H <BMC> [-U <user>]
-E sol deactivate`` as the ``_cscreen`` user on the serial console server of the machine's domain. The BMC
credentials are resolved like ``ipmi.user`` and ``ipmi.password`` above; ``-U`` is left out for a BMC that only has a
password. If the command of the type contains ``-4`` or ``-6``, the same option is passed to the deactivation.

Comment
=======

Additional information to the Serial Console Type.

