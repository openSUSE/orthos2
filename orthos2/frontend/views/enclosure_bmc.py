"""
All views that manage the BMCs of an enclosure, i.e. "/enclosure/<id>/bmc".

They reuse the machine BMC views and only change how the owner is looked up.
"""

from typing import Any, Dict, Union

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404

from orthos2.data.models import BMC, Enclosure, Machine
from orthos2.frontend.views.machine import (
    BMCDetailedEdit,
    DeleteBMC,
    MakeBMCPrimary,
    NewBMC,
)


class EnclosureBMCQuerysetMixin:
    """
    Restrict the BMC lookup to the BMCs of the enclosure in the URL.
    """

    kwargs: Dict[str, Any]
    pk_url_kwarg = "bmc_id"

    def get_queryset(self) -> "QuerySet[BMC]":
        """
        Return the BMCs of the enclosure, so that a BMC of another owner results in a 404.
        """
        enclosure = get_object_or_404(Enclosure, pk=self.kwargs["id"])
        return BMC.objects.filter(enclosure=enclosure)


class NewEnclosureBMC(NewBMC):
    def get_owner(self) -> Union[Machine, Enclosure]:
        """
        Return the enclosure that owns the new BMC.
        """
        return get_object_or_404(Enclosure, pk=self.kwargs["id"])


class EnclosureBMCDetailedEdit(EnclosureBMCQuerysetMixin, BMCDetailedEdit):
    pass


class EnclosureBMCDelete(EnclosureBMCQuerysetMixin, DeleteBMC):  # type: ignore[misc]
    pass


class EnclosureBMCMakePrimary(EnclosureBMCQuerysetMixin, MakeBMCPrimary):
    pass
