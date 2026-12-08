"""The journal is read-only: the former annotation write endpoints must be gone."""

from typing import Any, Dict, List, Tuple

from django.test import SimpleTestCase
from django.urls import NoReverseMatch, reverse


class JournalReadOnlyTest(SimpleTestCase):
    def test_write_urls_are_removed(self) -> None:
        cases: List[Tuple[str, Dict[str, Any]]] = [
            ("frontend:delete_annotation", {"pk": 1}),
            ("frontend:ajax_annotation", {"machine_id": 1}),
            ("api:annotation_delete", {"id": 1}),
            ("api:annotation_add_post", {"fqdn": "a.b"}),
        ]
        for name, kwargs in cases:
            with self.subTest(name=name):
                with self.assertRaises(NoReverseMatch):
                    reverse(name, kwargs=kwargs)
