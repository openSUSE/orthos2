"""
Import of BMCs from the management interfaces of a NetBox device.
"""

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from orthos2.data.models.bmc import BMC
from orthos2.data.models.remotepowertype import RemotePowerType
from orthos2.utils.misc import ip_strip_subnet_size
from orthos2.utils.netbox import Netbox

if TYPE_CHECKING:
    from orthos2.data.models.enclosure import Enclosure
    from orthos2.data.models.machine import Machine

logger = logging.getLogger("models")


def _describe_owner(bmc: BMC) -> str:
    """
    Return a readable name of the owner of a BMC for log messages.
    """
    if bmc.enclosure_id is not None:
        return f"enclosure {bmc.enclosure_id}"
    return f"machine {bmc.machine_id}"


def _describe_requester(
    machine: Optional["Machine"], enclosure: Optional["Enclosure"]
) -> str:
    """
    Return a readable name of the owner an import runs for.
    """
    if machine is not None:
        return f"machine {machine.pk}"
    return f"enclosure {enclosure.pk}"  # type: ignore[union-attr]


def _usable_addresses(
    mgmt_interface: Dict[str, Any],
) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
    """
    Return the IPv4 and IPv6 addresses of a management interface, or None if it can't become a BMC.

    The reasons are a missing MAC address, more than one address per family, different DNS names of the
    addresses and a missing fence agent.
    """
    # Don't attempt to do things without a MAC address
    if mgmt_interface.get("primary_mac_address") is None:
        return None
    netbox_api = Netbox.get_instance()
    ipv4_addresses = netbox_api.check_ip_by_interface_family(
        mgmt_interface.get("id"), 4  # type: ignore
    )
    ipv6_addresses = netbox_api.check_ip_by_interface_family(
        mgmt_interface.get("id"), 6  # type: ignore
    )
    if len(ipv4_addresses) > 1 or len(ipv6_addresses) > 1:
        logger.warning(
            "Skipped updating BMC interface because it had more then one IPv4 or IPv6 address!"
        )
        return None
    if (
        ipv4_addresses
        and ipv6_addresses
        and ipv4_addresses[0].get("dns_name") != ipv6_addresses[0].get("dns_name")
    ):
        logger.warning(
            "Skipped updating BMC interface because IPv4 and IPv6 DNS name are different!"
        )
        return None
    fence_name = mgmt_interface.get("custom_fields", {}).get("fence_agent", "")
    if fence_name is None or fence_name == "":
        logger.warning("Skipped because BMC interface has no fence name set!")
        return None
    return ipv4_addresses, ipv6_addresses


def import_netbox_bmcs(
    mgmt_interfaces: List[Dict[str, Any]],
    *,
    machine: Optional["Machine"] = None,
    enclosure: Optional["Enclosure"] = None,
) -> List[BMC]:
    """
    Create or update the BMCs of exactly one owner from NetBox management interfaces.

    An interface needs a MAC address, at most one IPv4 and one IPv6 address with equal DNS names, the custom field
    "fence_agent" and a fence agent that is known to Orthos 2. BMCs are matched by MAC address. A BMC that has the
    same MAC address but belongs to another owner is never taken over.

    :param mgmt_interfaces: The management interfaces of the NetBox device of the owner.
    :param machine: The machine that owns the BMCs. Mutually exclusive with ``enclosure``.
    :param enclosure: The enclosure that owns the BMCs. Mutually exclusive with ``machine``.
    :returns: The BMCs that were created or updated.
    :raises ValueError: If not exactly one owner is given.
    """
    if (machine is None) == (enclosure is None):
        raise ValueError("Exactly one of machine and enclosure must be given.")
    imported: List[BMC] = []
    for mgmt_interface in mgmt_interfaces:
        addresses = _usable_addresses(mgmt_interface)
        if addresses is None:
            continue
        ipv4_addresses, ipv6_addresses = addresses
        fence_name = mgmt_interface["custom_fields"]["fence_agent"]
        primary_mac = mgmt_interface["primary_mac_address"]
        # An owner can have several BMCs, so they are matched by their MAC address.
        existing_bmc = BMC.objects.filter(
            mac__iexact=primary_mac.get("mac_address")
        ).first()
        if existing_bmc is None:
            bmc = BMC()
            if machine is not None:
                bmc.machine = machine
            else:
                bmc.enclosure = enclosure
        elif (machine is not None and existing_bmc.machine_id != machine.pk) or (
            enclosure is not None and existing_bmc.enclosure_id != enclosure.pk
        ):
            logger.warning(
                'BMC interface with MAC "%s" belongs to %s and is not imported for %s!',
                primary_mac.get("mac_address"),
                _describe_owner(existing_bmc),
                _describe_requester(machine, enclosure),
            )
            continue
        else:
            bmc = existing_bmc
        # If both families are available then they must be equal, if one is present, take either one.
        if ipv4_addresses:
            bmc.fqdn = ipv4_addresses[0].get("dns_name")  # type: ignore
        else:
            bmc.fqdn = ipv6_addresses[0].get("dns_name")  # type: ignore
        try:
            bmc.fence_agent = RemotePowerType.objects.get(name=fence_name)
        except RemotePowerType.DoesNotExist:
            logger.warning(
                'Skipped because fence agent "%s" is unknown to Orthos!',
                fence_name,
            )
            continue
        bmc.mac = primary_mac.get("mac_address")
        if ipv4_addresses:
            bmc.ip_address_v4 = ip_strip_subnet_size(
                ipv4_addresses[0].get("address", "")  # type: ignore
            )
        if ipv6_addresses:
            bmc.ip_address_v6 = ip_strip_subnet_size(
                ipv6_addresses[0].get("address", "")  # type: ignore
            )
        # Username & Password will be pulled from Hashicorp Vault in the future but for
        # now they have to be manually given.
        bmc.save()
        imported.append(bmc)
    return imported
