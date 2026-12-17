"""
Module which contains functionality related to the custom Serializer that is responsible for the "Enclosure" model.
"""

from typing import Any, Dict, List

from rest_framework import serializers

from orthos2.api.serializers.bmc import MaskedBMCListingField
from orthos2.data.models.enclosure import Enclosure


class EnclosureSerializer(serializers.ModelSerializer[Enclosure]):
    bmcs = serializers.SerializerMethodField()

    class Meta:  # type: ignore
        model = Enclosure
        fields = (
            "name",
            "id",
            "description",
            "netbox_id",
            "device_type",
            "netbox_last_fetch_attempt",
            "location_site",
            "location_room",
            "location_rack",
            "location_rack_position",
            "bmcs",
        )

    def get_bmcs(self, obj: Enclosure) -> List[Dict[str, Dict[str, Any]]]:
        """
        List the BMCs of the enclosure, the primary BMC first. Passwords are masked.
        """
        bmcs = obj.bmcs.order_by("-primary", "pk")
        return MaskedBMCListingField(bmcs, many=True).data  # type: ignore

    @property
    def data_info(self) -> Dict[str, Dict[str, str]]:
        return self.data  # type: ignore
