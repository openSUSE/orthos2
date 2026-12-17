from typing import Any, Dict

from rest_framework import serializers

from orthos2.data.models import BMC


class BMCSerializer(serializers.ModelSerializer[BMC]):
    class Meta:  # type: ignore
        model = BMC
        exclude = ["machine", "enclosure"]


class BMCListingField(BMCSerializer):
    """
    Serialize a BMC as ``{key: {"label": ..., "value": ...}}`` including its owner.

    Machine and enclosure serializers share this, so both list BMCs with the same keys.
    """

    mask_password = False

    def to_representation(self, instance: "BMC") -> Dict[str, Dict[str, Any]]:
        result: Dict[str, Dict[str, Any]] = {}

        for name, field in self.fields.items():  # type: ignore
            value = getattr(instance, str(name))
            if name == "fence_agent":
                result[name] = {"label": field.label, "value": value.name}
                continue
            if name == "password" and self.mask_password:
                value = "***" if value else "-"
            result[name] = {"label": field.label, "value": value}
        result["owner"] = {
            "label": "Owner",
            "value": "enclosure" if instance.owner_is_enclosure else "machine",
        }
        return result


class MaskedBMCListingField(BMCListingField):
    """
    Like ``BMCListingField``, but the password is replaced by a placeholder.
    """

    mask_password = True
