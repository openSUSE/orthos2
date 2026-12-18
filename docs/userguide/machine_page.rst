************
Machine Page
************

Each machine (machine object) has its own page here you have the possibility to get more detailed information about the
machine, to request the status of a machine, to have machines scanned, to install the machine with a new OS, to open
error tickets and to read the journal of the machines.

.. image:: ../img/userguide/05_machine_page_user.png
  :alt: Orthos2 Machine Overview Page (regular user)

Administrators see additional tabs and actions, such as editing the machine, power control, and NetBox/Cobbler
maintenance actions:

.. image:: ../img/userguide/05_machine_page_admin.png
  :alt: Orthos2 Machine Overview Page (administrator)

Tabs
####

.. image:: ../img/userguide/06_machine_infos_admin.png
  :alt: Orthos2 Machine Details Tabs (administrator)

- Overview: The most important information about a machine, information about the status, possibility to scan the
  machine, to reinstall, to report errors and to read the journal.
- CPU, Network, Serial Console, Remote Power, Installations, PCI, USB, SCSI, Miscellaneous and Reservation History:
  Detailed information on the respective subitem.
- Virtualization: Shown for dedicated VM hosts with a virtualization API configured; lists the host's VM guests.
- Cobbler Cleanup: Shown for machines serving as a Cobbler server; lets you clean up stale Cobbler records.
- Ansible Results: Results of the Ansible checks run against the machine. (Only visible with Admin Permissions.)
- NetBox Comparison: This page compares the data between Orthos 2 and NetBox. (Only visible with Admin Permissions.)

The "Network" tab also lists the management interfaces (BMCs) that manage the machine: its own BMCs, or if it has
none and its system has "Allow BMC" set, the BMCs of its enclosure. BMCs of the enclosure are marked as "Enclosure"
and link to the page of the enclosure. They have no edit, delete or "Make primary" buttons here because they are
managed on the enclosure page, see :doc:`enclosure_page`.

Status
######

.. image:: ../img/userguide/07_machine_status.png
  :alt: Orthos2 Machine Overview - Crop on Network Status

- IPv4 / IPv6: Ping status of a machine IPv4 and IPv6.
- SSH: Orthos tries if it would be possible to establish an SSH connection.
- Login: If a connection with SSH is possible, Orthos tries if a login is also possible.

The status is checked nightly if the daily machine checks are enabled, and whenever you start a scan of the machine.
The ping and SSH port results come from the monitoring system, the login test is done by Orthos. How much is checked
is defined by an administrator in the machine's *Check connectivity* setting. If it is set to *Disable*, all status
fields show the machine as unreachable.

Scanning a Machine
##################

The actions *Rescan Status*, *Rescan Installations* and *Rescan All* start a check of the machine:

- Rescan Status: ping, SSH and login status only.
- Rescan Installations: the installations found on the machine.
- Rescan All: status, network status, installations and the hardware scan with Ansible.

*Rescan Installations* and *Rescan All* are only available if *Collect system information* is enabled for the machine
(an administrator can change that). The hardware information (CPU, RAM, disks, BIOS and the PCI, USB and SCSI lists)
comes from the Ansible scan, which only runs for *Rescan All*. The scan runs in the background, so the page shows the
new values after it has finished. Details are in the administrator guide, :ref:`machine-checks`.

If an administrator has enabled status-change mails (ServerConfig ``mail.notify.statuschange``), you get an email
when a machine reserved by you goes down (it no longer answers to ping) or comes up again. The status is checked once
a day and on every "Rescan Status", so the mail arrives at the next check after the change.

If the Ansible scan finds that the machine is a virtualization host or guest, the *Overview* tab shows a badge with the
virtualization role next to *General Information* and a row *Virtualization role* in the system information. Possible
values are *KVM host*, *Xen dom0*, *Xen guest* and *KVM guest*; nothing is shown for other machines. In the machine
list, a server icon marks *Xen dom0* and *KVM host* machines. A Xen dom0 shows the real hardware (RAM, CPU threads, cores
and speed) of the host after the next *Rescan All*, not only the share of the dom0 itself.

Journal
#######

.. image:: ../img/userguide/08_machine_annotations.jpg
  :alt: Orthos2 Machine Overview - Crop on Journal

The journal shows the NetBox journal entries of the machine (upgrades, hardware configuration changes, etc.). It is
read-only in Orthos 2: add entries in NetBox, they are synchronized once per day. Machines that are not linked to
NetBox (no NetBox ID) cannot show a journal.

Machine Actions
###############

Before reserving a machine, a regular user only sees the Reserve Machine and Report Problem actions:

.. image:: ../img/userguide/09_machine_actions_user.png
  :alt: Orthos2 Machine Overview - Crop on Actions (regular user, unreserved)

- Reserve Machine: Here it is possible to reserve a machine under your name. In general, make sure that machines are
  only reserved for as long as you actually need them. A maximum of 90 days is planned. Please remember that other users
  may also need the machine. If you need a machine for a longer period of time, only an Orthos administrator can make
  reservations under your name for longer time periods, up to infinite for constant machine assignment.
  Besides the end date you can optionally pick an end hour (full hours only, in the time zone of the Orthos
  server). The reservation then ends at that hour on the chosen date. If you leave the hour at "End of day", the
  reservation ends at the end of the chosen date. The end has to be at least one hour in the future.
- Report Problem: If you unexpectedly encounter a problem with the machine, you can create a support ticket here.

Once you have reserved the machine yourself, several more actions become available:

.. image:: ../img/userguide/09_machine_actions_user_reserved.png
  :alt: Orthos2 Machine Overview - Crop on Actions (regular user, reserved by you)

- Extend Reservation: Extend your existing reservation.
- Release Machine: Release the machine again so other users may reserve it.
- Rescan Status: Rescan the status information of a machine.
- Rescan All: Rescan all information of a machine.
- Rescan Installations: Rescan the installation status of a machine.
- Power On, Power Off, Reboot, Check Power Status: Control and query the machine's remote power state.
- Queue SOL Deactivation: Only shown if the serial console type of the machine uses IPMI Serial-over-LAN. A BMC
  allows only one SOL session at a time, so a session that was left open (for example by an ``ipmitool sol activate``
  on your workstation) blocks the serial console in Orthos 2. This button ends that session. The deactivation runs
  in the background on the serial console server of the machine's domain. The button reports an error right away if
  the machine has no BMC or its domain has no serial console server.
- Fetch NetBox, Setup Machine: Available to you too while the machine is reserved under your name; each is enabled
  based on the machine's own state (whether it has a NetBox ID, and whether it supports the "Setup Machine"
  workflow) rather than on your permissions.

Administrators see all actions enabled, plus a few administrator-only ones, regardless of who has the machine
reserved:

.. image:: ../img/userguide/09_machine_actions_admin.png
  :alt: Orthos2 Machine Overview - Crop on Actions (administrator)

- Edit Machine: Edit the machine's fields directly.
- Fetch NetBox: Fetch all data from NetBox and overwrite machine data in Orthos 2.
- Setup Machine: Here you can install your machine according to your needs. You have the possibility to install SLES,
  SLED, openSUSE Leap and openSUSE Tumbleweed. During the installation you have several options: install, install ssh
  install ssh auto, install auto etc.
- Regenerate MOTD: Regenerate the machine's message of the day.
- Regenerate Cobbler Record: Regenerate the machine's Cobbler configuration.
