"""LIST_PAGE_SIZE: one optional setting (default 10) for how many items a list shows before "Show more" and the size
above which it gets a filter box. The backend's paged lists, the graph's children page and /api/health all follow it;
the UI reads it from /api/health.

Run: python -m unittest tests.test_list_page_size
"""
import os
import unittest
from unittest import mock

from pydantic import ValidationError

from app.config import Settings, settings
from app.hierarchy import service as hierarchy_service
from app.results import paging
from app.routers.health import health


def _settings(**values) -> Settings:
    # `_env_file=None`: this machine's backend/.env must not decide what these tests see.
    return Settings(_env_file=None, db_name="x", runs_dir="C:/elsewhere", **values)


class ListPageSizeSetting(unittest.TestCase):
    def test_it_is_optional_and_ten_by_default(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("LIST_PAGE_SIZE", None)
            self.assertEqual(_settings().list_page_size, 10)

    def test_it_is_read_from_the_environment(self):
        with mock.patch.dict(os.environ, {"LIST_PAGE_SIZE": "25"}):
            self.assertEqual(_settings().list_page_size, 25)

    def test_the_limits_are_accepted(self):
        self.assertEqual(_settings(list_page_size=1).list_page_size, 1)
        self.assertEqual(_settings(list_page_size=500).list_page_size, 500)

    def test_a_value_that_is_not_a_whole_number_from_1_to_500_is_refused(self):
        for bad in (0, -1, 501, 10.5, "abc", ""):
            with self.subTest(value=bad), mock.patch.dict(os.environ):
                os.environ.pop("LIST_PAGE_SIZE", None)
                with self.assertRaises(ValidationError):
                    _settings(list_page_size=bad)


class ListPageSizeIsUsed(unittest.TestCase):
    def test_a_server_paged_list_pages_by_it(self):
        self.assertEqual(paging.PAGE, settings.list_page_size)
        # One request may never ask for fewer than a page can hold.
        self.assertLessEqual(paging.PAGE, paging.MOST)

    def test_the_graphs_children_page_follows_it_but_the_find_box_cap_does_not(self):
        self.assertEqual(hierarchy_service.PAGE, settings.list_page_size)
        self.assertEqual(hierarchy_service.SEARCH_MATCHES, 20)

    def test_the_health_answer_tells_the_ui_the_size(self):
        self.assertEqual(health().list_page_size, settings.list_page_size)


if __name__ == "__main__":
    unittest.main()
