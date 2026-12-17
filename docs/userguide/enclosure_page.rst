**************
Enclosure Page
**************

The concept of an Enclosure was create so that multi-node machines can be handled accordingly in Orthos 2. This means
that a single physical chassis has one or more exchangable bays that can accomodate physical servers. An example of such
a system would Fujitsu Primergy Blade Servers where one chassis can take a dozen (or more) blades.

List View
#########

.. image:: ../img/userguide/14_enclosure_view_list.png
  :alt: Orthos2 Enclosure List View

This page will show a list of all enclosures and allow you to delete individual enclosures if desired (deleting an
enclosure also deletes its linked machines). The quick filter allows you to search by name or display only
enclosures of a specific Device Type. The green plus button on the top right can be used to navigate to the add
view.

Add View
########

.. image:: ../img/userguide/15_enclosure_add.png
  :alt: Orthos2 Add Enclosure

The add view is reused to edit enclosures as well and takes the name, NetBox ID, "Is Virtual" flag and optionally a
Device Type and Description. "Is Virtual" tells Orthos 2 whether to fetch this enclosure from NetBox as a Virtual
Machine or as a physical Device. In case the NetBox ID is different to zero, Orthos 2 will try to fetch the location and description from
a NetBox "Device" object. In case the containing Orthos 2 Machines are NetBox "Virtual Machines", please use the ID of
the NetBox "Device" which hosts the cluster. If a NetBox Virtual Machine Cluster consists of multiple host nodes, this
mapping will not make sense anymore and it is better to leave the NetBox ID at its default of zero.

Details View
############

Overview
========

.. image:: ../img/userguide/16_enclosure_overview.png
  :alt: Orthos2 Enclosure Overview Details

Here the name, Device Type, description and location can be seen. On the bottom of the tab the link for the HTTP API
can be seen.

BMCs
----

Below the overview the BMCs of the enclosure are listed, for example the service processors (FSPs) of an IBM Power
frame. Administrators can add BMCs with the green plus button and edit, delete or promote them with the buttons of the
list. The first BMC becomes the primary one, "Make primary" promotes another BMC and demotes the previous one.

The machines of the enclosure use these BMCs if they have no BMC of their own and the system of the machine has
"Allow BMC" set. On the "Network Interfaces" tab of such a machine the BMCs are marked as "Enclosure" and link back to
this page; they can only be changed here. See :ref:`shared-bmcs` for what happens when several machines use the same
BMC.

Actions
=======

.. image:: ../img/userguide/17_enclosures_overview_actions.png
  :alt: Orthos2 Enclosure Overview Actions

These are the actions that can be performed with an Enclosure. They are as follows at the moment:

- Edit: Edit the currently visible Enclosure with the help of the add view.
- Fetch NetBox: Fetch all data from NetBox and overwrite data that is currently present in NetBox.
- Delete Enclosure: Delete the currently visible enclosure from the system. This means that linked machines and their
  sub-items are deleted as well.

Machines
========

.. image:: ../img/userguide/18_enclosures_overview_machines.png
  :alt: Orthos2 Enclosure Overview Machines

This page lists all machines along with their currently installed distribution, reservation user, CPU cores and RAM.
The name of the machine is a hyperlink to the detail page.

NetBox Comparison
=================

.. image:: ../img/userguide/19_enclosures_overview_netbox_comparison.png
  :alt: Orthos2 Enclosure Overview NetBox Comparison

This page shows the latest attempt at comparing the data of Orthos 2 and NetBox. To display if the data in the Orthos 2
column is the current one, the last fetch attempt is displayed.
