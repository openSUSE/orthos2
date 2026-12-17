.. _machine-checks:

**************
Machine Checks
**************

Orthos 2 collects information about machines in three different ways. They run independently of each other, use
different data sources, and use different credentials. This page describes what runs, which machine fields it fills,
and what must be in place on the Orthos server and on the machines.

Overview
########

.. list-table::
   :header-rows: 1
   :widths: 18 30 28 24

   * - Check
     - Collects
     - Source
     - Connects as
   * - Status check
     - Ping (IPv4/IPv6), SSH port, SSH login
     - Prometheus, plus a local SSH login test
     - ``ssh.remote.user`` (default ``root``) through the ``ssh`` command
   * - Machine check (``status``, ``installations`` and ``all``)
     - Network addresses and interface status (``ip a``), installations
     - Commands and scripts run on the machine over SSH
     - ``ssh.remote.user`` (``ssh`` command and Paramiko)
   * - Ansible scan
     - Hardware: CPU, RAM, disks, BIOS, PCI/USB/SCSI lists, ``dmesg``, ``dmidecode``, ``hwinfo`` and more
     - Facts gathered by ``ansible-playbook``
     - ``ssh.remote.user``, optionally with privilege escalation (Ansible's own SSH)

All three are started in two ways:

- **Manually** from the machine page (the scan button), or with the ``rescan`` API command. The options are
  ``status``, ``installations`` and ``all``.
- **Nightly** by the ``DailyMachineChecks`` daily task. This task is disabled by default, see :ref:`daily-machine-checks`.

The scan option decides which checks run:

.. list-table::
   :header-rows: 1
   :widths: 20 20 20 40

   * - Option
     - Status check
     - Machine check
     - Ansible scan
   * - ``status``
     - yes
     - no
     - no
   * - ``installations``
     - no
     - installations only
     - no
   * - ``all``
     - yes
     - network status and installations
     - yes

Administrative machines only get the ``status`` option from the daily task. They are never scanned by Ansible there.

Status check
############

The status check sets the ping, SSH and login status shown on the machine page, and the ping status of the BMC.

- **IPv4 / IPv6 ping, SSH port:** Orthos does not probe these itself. It reads the results of Prometheus
  blackbox probes. The Prometheus server is set with the environment variable ``ORTHOS2_PROMETHEUS_URL`` and the job
  names with ``ORTHOS2_PROMETHEUS_ICMP_IPV4_JOB`` (default ``icmp-arch-ipv4``), ``ORTHOS2_PROMETHEUS_ICMP_IPV6_JOB``
  (default ``icmp-arch-ipv6``) and ``ORTHOS2_PROMETHEUS_SSH_JOB`` (default ``ssh-arch``). A machine is reported as
  reachable only if the probe for its FQDN succeeded.
- **Login:** Orthos runs ``ssh <user>@<fqdn> exit`` locally, with ``<user>`` being ``ssh.remote.user`` (see
  :ref:`machine-checks-ssh`). This is the only part of the status check that does not use Prometheus.

How far the status check goes depends on the machine's *Check connectivity* setting:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Setting
     - What is checked
   * - Disable
     - Nothing. All status fields are set to unreachable.
   * - Ping only
     - IPv4 and IPv6 ping.
   * - SSH
     - Ping and SSH port, but only if the machine answered a ping.
   * - Full
     - Ping, SSH port and SSH login, but only if the SSH port is open.

Machine check
#############

The machine check runs only if *Collect system information* is enabled for the machine and the status check found the
machine online, meaning that the SSH login worked. Otherwise these steps are skipped without an error.

- **Network status (``all`` only):** runs ``/sbin/ip a`` on the machine and updates the machine's network
  interfaces and their status.
- **Installations (``installations`` and ``all``):** copies and runs the script ``machine_get_installations.sh`` on the
  machine and replaces the machine's list of installations with the result. The script is copied from
  ``ssh.scripts.local.directory`` to ``ssh.scripts.remote.directory`` and removed afterwards.

*Collect system information* can only be enabled if *Check connectivity* is set to Full.

Ansible scan
############

The Ansible scan collects the hardware information. It runs for the option ``all`` and for the nightly
``DailyMachineChecks`` task. The scan is *not* skipped by the task when *Collect system information* is disabled (only the
web interface disables the buttons), and it does not wait for the status check: a machine that cannot be reached over
SSH ends up in the list of machines without a result.

Orthos starts one ``ansible-playbook`` run with the playbook ``/usr/lib/orthos2/ansible/site.yml`` and a dynamic
inventory plugin that reads the machine list from the task. The playbook gathers the standard Ansible facts and runs the
custom facts in ``facts.d`` (``cpuinfo``, ``dmesg``, ``dmidecode``, ``efi``, ``hwinfo``, ``ipmi``, ``last``,
``lsmod``, ``lspci``, ``lsscsi``, ``lsusb``, ``xen``). A callback plugin stores every host's facts as an *Ansible Result*
(see the user guide page *Ansible Results*) and applies them to the machine right away.

Machine fields filled by the scan:

- CPU: model, physical CPUs, cores, threads, speed (MHz), flags and ID
- RAM amount
- Kernel options of the running system
- Primary disk size and type (the first of ``sda``, ``nvme0n1`` and ``vda`` that exists)
- BIOS version and date, EFI, IPMI
- VM capability (whether the machine is a virtualization host)
- The virtualization role (``virtualization_role``), see below
- The system type of a machine that Ansible identifies as a Xen or KVM guest, if it is registered as a non-virtual one
- ``lspci``, ``lsmod``, ``lsusb``, ``lsscsi``, ``dmesg``, ``dmidecode``, ``hwinfo`` and the ``last`` logins

The virtualization role is recomputed on every scan, so a machine that is no longer a host or guest goes back to
*None*. It is derived in this order:

- *Xen dom0*: the ``xen`` fact reports a dom0.
- *Xen guest*: the ``xen`` fact reports a guest, or Ansible reports the role ``guest`` with the type ``xen``.
- *KVM host*: Ansible reports the role ``host`` with the type ``kvm``.
- *KVM guest*: Ansible reports the role ``guest`` with the type ``kvm``.
- *None*: in all other cases.

The ``virtualization_role`` field only labels the machine. It does not change the system type: a dom0 stays a
*BareMetal* machine.

Xen dom0 hardware
*****************

In a Xen dom0, the generic Ansible facts only describe the memory and the virtual CPUs of the dom0 itself, not the
hardware of the host. The ``xen`` fact marks a machine as dom0 if ``/proc/xen/capabilities`` contains ``control_d``
(``/proc/xen/privcmd`` also exists in guests, so it is not used). For a dom0, the fact runs ``xl info`` (or ``xm info``
if ``xl`` does not exist). Therefore ``xl`` or ``xm`` must be installed in the dom0 and runnable by the configured SSH
user.

If the output contains a CPU count, Orthos replaces these fields with the values from ``xl info`` instead of the
dom0's own share:

- RAM amount (``total_memory``)
- CPU threads (``nr_cpus``), cores and speed in MHz (``cpu_mhz``)
- CPU sockets, only if the output also contains ``threads_per_core`` and ``cores_per_socket``

The CPU model and flags still come from ``/proc/cpuinfo``, the CPU ID and the generic speed from ``dmidecode``. On a
dom0 the speed is the clock measured by Xen (``cpu_mhz``), not the SMBIOS maximum, so it can differ from an identical
bare-metal machine.

``xl info`` needs root and the Ansible scan uses no privilege escalation for it, so the SSH user (``ssh.remote.user``)
must be root for the override to work. With another user the role is still detected, but RAM and CPU keep the dom0's own
share. The same happens if ``xl``/``xm`` is missing, fails or reports no CPU count.

The scan ends with one of these outcomes, which are visible in the Orthos log and in the task result:

- All hosts answered: nothing to report.
- Some hosts failed or could not be reached (``ansible-playbook`` return codes 2, 4 and 6): the results of the other
  hosts are kept. One warning names the machines without a result and shows the error output of Ansible. Return code 4
  is also used when Ansible cannot read the playbook or the inventory, so check the error output in the warning if
  *all* machines are missing.
- Any other return code, or ``ansible-playbook`` missing: the task fails and no results are stored.

Prerequisites
=============

On the Orthos server:

- ``ansible-playbook`` must be installed and found in the ``PATH`` of the Orthos service user (the ``ansible-core``
  package). The playbook, the plugins and ``ansible.cfg`` are installed to ``/usr/lib/orthos2/ansible``.
- An SSH private key that is accepted by the configured user (``ssh.remote.user``, default ``root``) on the machines,
  either listed in ``ssh.keys.paths`` or available to the service user, see :ref:`machine-checks-ssh`.
- For the status check, a Prometheus server with the probes described above, and ``ORTHOS2_PROMETHEUS_URL`` set.

On the machines:

- ``sshd`` running and the public key of the Orthos server in the ``authorized_keys`` file of the configured user
  (``/root/.ssh/authorized_keys`` for the default).
- If ``ssh.remote.become`` is ``bool:true``, the configured user must be allowed to escalate privileges with
  ``ssh.remote.become.method`` (default ``sudo``) without a password prompt, for example with a ``NOPASSWD`` entry in
  ``sudoers``.
- ``python3`` for Ansible. Optional tools that fill the corresponding fields if they exist: ``dmidecode``, ``hwinfo``,
  ``lspci``, ``lsusb``, ``lsscsi``, ``lsmod``, ``dmesg`` and ``ipmitool``/IPMI device nodes.

.. _machine-checks-ssh:

SSH connections and keys
########################

Orthos uses three different ways to open an SSH connection. All of them log in as the user ``ssh.remote.user``
(default ``root``) on machines and honour ``ssh.keys.paths`` and ``ssh.use.systemuser``. The only exception is the
connection to a serial console server, which uses the user ``_cscreen`` (see the setup guide).

.. list-table::
   :header-rows: 1
   :widths: 22 28 25 25

   * - Used for
     - Implementation
     - Private key
     - ``ssh.keys.paths``, ``ssh.use.systemuser``
   * - Installations, MOTD, libvirt bridge setup, shutdown/reboot, serial console update and SOL deactivation
     - Paramiko library (``utils/ssh.py``)
     - Keys in ``ssh.keys.paths``, or the user's ``~/.ssh/config`` if ``ssh.use.systemuser`` is ``true``
     - Honoured
   * - SSH login test, network status (``ip a``)
     - ``ssh`` command of the Orthos service user (``utils/remote.py``)
     - ``-i <key>`` for every existing file in ``ssh.keys.paths``, or the default identity and ``~/.ssh/config`` if
       ``ssh.use.systemuser`` is ``true``
     - Honoured
   * - Ansible scan
     - ``ansible-playbook`` run by the Orthos service user
     - ``-i <key>`` for every existing file in ``ssh.keys.paths`` (added to ``ansible_ssh_extra_args``), or the default
       identity and ``~/.ssh/config`` if ``ssh.use.systemuser`` is ``true``
     - Honoured

When at least one listed key file exists, the ``ssh`` and ``scp`` commands and Ansible offer only those keys, plus keys
from an SSH agent and ``IdentityFile`` lines from the ``~/.ssh/config`` of the service user. The default
``~/.ssh/id_*`` files are then no longer tried. Paramiko uses only the configured keys. Without an existing key file
the commands behave as before. Using one key for all three paths is the simplest setup.

With ``ssh.use.systemuser`` set to ``true``, Paramiko takes the user name from a ``User`` line in ``~/.ssh/config`` if
there is one. This overrides ``ssh.remote.user`` and ``_cscreen``. The ``ssh`` and ``scp`` commands and Ansible always
use ``ssh.remote.user``.

.. warning::

   Before this was configurable, the ``ssh`` command and Ansible ignored ``ssh.keys.paths``. If your
   ``ssh.keys.paths`` points to a key that the machines do not accept, list a key that is accepted there or set
   ``ssh.use.systemuser`` to ``true`` before upgrading.

Privilege escalation (``ssh.remote.become``, ``ssh.remote.become.method``) is only used by the Ansible scan. The
Paramiko connections and the ``ssh`` and ``scp`` commands run their commands directly as the configured user. A user
other than ``root`` therefore cannot be used for anything that needs root through these paths, for example the MOTD
update and other writes over SFTP outside of the user's permissions.

All connections disable host key checking, because machines get reinstalled often.

.. _daily-machine-checks:

Nightly scan
############

The ``DailyMachineChecks`` daily task is seeded *disabled*, because it scans every machine. When it is enabled, it
runs at the time set in ``tasks.daily.executiontime`` and starts, for every machine, one machine check with the option
``all`` (``status`` for administrative machines) and one Ansible scan for all non-administrative machines together.
See *Daily Tasks* in the user guide.
