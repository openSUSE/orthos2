"""The virtualization role is shown on the machine page and in the machine list."""

from django.template.loader import render_to_string
from django.test import TestCase

from orthos2.data.models import Machine

GENERAL = "frontend/machines/detail/snippets/general.html"
SYSTEM = "frontend/machines/detail/snippets/system.html"


class VirtualizationRoleTemplateTest(TestCase):
    fixtures = [
        "orthos2/data/fixtures/systems.json",
        "orthos2/api/fixtures/serializers/machines.json",
    ]

    def _render(self, template: str, role: str) -> str:
        machine = Machine.objects.get(pk=1)
        machine.virtualization_role = role
        return render_to_string(template, {"machine": machine})

    def test_badge_shown_for_dom0(self) -> None:
        # Arrange / Act
        html = self._render(GENERAL, "xen_dom0")

        # Assert
        self.assertIn("Xen dom0", html)
        self.assertIn("badge", html)

    def test_badge_hidden_for_none(self) -> None:
        # Arrange / Act
        html = self._render(GENERAL, "none")

        # Assert
        self.assertNotIn("Xen dom0", html)
        self.assertNotIn("virtualization-role", html)

    def test_system_row_only_when_role_set(self) -> None:
        # Arrange / Act
        with_role = self._render(SYSTEM, "kvm_host")
        without_role = self._render(SYSTEM, "none")

        # Assert
        self.assertIn("Virtualization role", with_role)
        self.assertIn("KVM host", with_role)
        self.assertNotIn("Virtualization role", without_role)
