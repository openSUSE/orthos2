"""
Helpers to find out which machines use a BMC.
"""

from typing import TYPE_CHECKING, Dict, List

if TYPE_CHECKING:
    from orthos2.data.models.bmc import BMC
    from orthos2.data.models.machine import Machine


def bmc_users(bmc: "BMC") -> Dict[int, List["Machine"]]:
    """
    Return the machines that use a BMC, grouped by the ID of their Cobbler server.

    The users of an enclosure BMC are the active machines of the enclosure that have no BMC of their own and whose
    system allows BMCs. Machines whose domain has no Cobbler server are left out, because they can't be deployed.

    :param bmc: The BMC to look up the users for.
    :returns: Machines by Cobbler server ID.
    """
    from orthos2.data.models.machine import Machine

    users: Dict[int, List["Machine"]] = {}
    if bmc.machine_id is not None:
        machines = Machine.active_machines.filter(pk=bmc.machine_id)
    elif bmc.enclosure_id is not None:
        machines = Machine.active_machines.filter(
            enclosure_id=bmc.enclosure_id,
            system__allowBMC=True,
            bmcs__isnull=True,
        )
    else:
        return users
    for machine in machines.select_related("fqdn_domain").order_by("pk"):
        server_id = machine.fqdn_domain.cobbler_server_id
        if server_id is None:
            continue
        users.setdefault(server_id, []).append(machine)
    return users


def is_shared(bmc: "BMC", cobbler_server_id: int) -> bool:
    """
    Return whether a BMC is used by two or more machines of one Cobbler server.

    :param bmc: The BMC to check.
    :param cobbler_server_id: ID of the Cobbler server machine.
    """
    return len(bmc_users(bmc).get(cobbler_server_id, [])) >= 2
