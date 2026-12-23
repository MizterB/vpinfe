"""Protects: (a) a source with nothing to give never fills the whole library."""

from __future__ import annotations

import time
import unittest
from unittest.mock import MagicMock, patch

from starlette.testclient import TestClient

import httpapi
from common.games import media_fill
from common.online import sources
from common.online.sources import Offer
from common.runtime import jobs
from tests.support.vpinmediadb import SOURCE as VPINMEDIADB


def _gap(source: str) -> media_fill._Gap:
    offer = Offer(source=source, url="https://example.invalid/a.png", name="a.png", kind="wheel")
    return media_fill._Gap("vps1", 1, "Fathom", offer)


class FillFromASourceTests(unittest.TestCase):
    def setUp(self) -> None:
        jobs.reset_for_tests()
        self.addCleanup(jobs.reset_for_tests)
        sources.register(VPINMEDIADB)
        self.addCleanup(sources.unregister, VPINMEDIADB.id)
        self.client = TestClient(httpapi.create_api_app(), raise_server_exceptions=False)
        self.game = MagicMock(full_path_game="/library/Fathom (Bally 1981)")
        for patcher in (
                patch("common.games.game_repository.catalog", return_value={"g1": self.game}),
                patch("common.games.media_fill.kept_kinds", return_value={"wheel", "backglass"}),
                patch("common.games.media_fill._reachable", return_value=("vpxmedia",))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_slots_are_counted_for_the_source_whose_file_they_would_take(self) -> None:
        offered = {"wheel": {"g1": _gap("vpxmedia"), "g2": _gap("other")},
                   "backglass": {"g1": _gap("vpxmedia")}}
        with patch("common.games.media_fill._offered", return_value=offered):
            by = media_fill.offered_by_source()

        self.assertEqual(by["vpxmedia"], [("g1", "wheel"), ("g1", "backglass")])
        self.assertEqual(by["other"], [("g2", "wheel")])

    def test_the_plan_counts_exactly_the_slots_the_fill_would_take(self) -> None:
        offered = {"wheel": {"g1": _gap("vpxmedia"), "g2": _gap("vpxmedia")},
                   "backglass": {"g1": _gap("vpxmedia")}}
        with patch("common.games.media_fill._offered", return_value=offered), \
                patch("common.games.media_fill._locked", return_value={}), \
                patch("common.games.media_fill._fill_games") as filled:
            plan = self.client.get("/media-sources/vpxmedia/fill")
            nothing = self.client.get("/media-sources/other/fill")

        self.assertEqual(plan.json(), {"games": 2, "files": 3, "kinds": [
            {"kind": "backglass", "games": 1}, {"kind": "wheel", "games": 2}]})
        self.assertEqual(nothing.json(), {"games": 0, "files": 0, "kinds": []})
        filled.assert_not_called()

    def test_a_game_the_fill_would_skip_is_not_counted(self) -> None:
        offered = {"wheel": {"g1": _gap("vpxmedia"), "g2": _gap("vpxmedia")}}
        with patch("common.games.media_fill._offered", return_value=offered), \
                patch("common.games.media_fill._locked",
                      return_value={id(self.game): "read-only"}):
            plan = self.client.get("/media-sources/vpxmedia/fill")

        self.assertEqual(plan.json()["games"], 1)

    def test_a_source_with_nothing_to_give_is_refused_rather_than_filling_everything(self) -> None:
        with patch("common.games.media_fill._offered", return_value={}), \
                patch("common.games.media_fill._fill_games") as filled:
            response = self.client.post("/media-sources/vpxmedia/fill")

        self.assertEqual(response.status_code, 404)
        filled.assert_not_called()

    def test_a_source_that_has_media_fills_exactly_those_slots_as_one_job(self) -> None:
        offered = {"wheel": {"g1": _gap("vpxmedia")}}
        with patch("common.games.media_fill._offered", return_value=offered), \
                patch("common.games.media_fill._fill_games", return_value={}) as filled:
            response = self.client.post("/media-sources/vpxmedia/fill")
            job = jobs.get(response.json()["id"])
            while job is not None and job.state == jobs.RUNNING:
                time.sleep(0.01)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["kind"], jobs.KIND_MEDIA_FILL)
        self.assertEqual(filled.call_args.args[0], [("g1", self.game, {"wheel"})])

    def test_the_list_says_how_many_games_a_source_could_fill(self) -> None:
        offered = {"wheel": {"g1": _gap("vpinmediadb")}, "backglass": {"g1": _gap("vpinmediadb")}}
        with patch("common.games.media_fill._offered", return_value=offered):
            asked = self.client.get("/media-sources?fillable=true").json()["sources"]
            plain = self.client.get("/media-sources").json()["sources"]

        counts = {one["id"]: one["fillable_games"] for one in asked}
        self.assertEqual(counts.get("vpinmediadb", 0), 1)
        self.assertTrue(all(count == 0 for key, count in counts.items() if key != "vpinmediadb"))
        self.assertTrue(all(one["fillable_games"] == 0 for one in plain),
                        "counting reads the library, so only a request for it does")

    def test_a_slot_the_games_own_backglass_file_fills_is_not_counted(self) -> None:
        offered = {"backglass": {"g1": _gap("vpxmedia")}, "wheel": {"g1": _gap("vpxmedia")}}
        has_file = {"backglass": (lambda _game: True, media_fill._file_draws)}
        with patch("common.games.media_fill._offered", return_value=offered), \
                patch.dict(media_fill._LOCAL, has_file):
            by = media_fill.offered_by_source()

        self.assertEqual(by["vpxmedia"], [("g1", "wheel")])

    def test_a_job_names_only_the_sources_that_fill(self) -> None:
        def offers(who: dict, kind: str) -> list[Offer]:
            return []

        searching = sources.Source(
            id="search_only", name="Search Only", url="https://example.invalid/",
            kinds=frozenset({"wheel"}), hosts=frozenset({"example.invalid"}), offers=offers,
            roles=frozenset({sources.SEARCH}))
        sources.register(searching)
        self.addCleanup(sources.unregister, searching.id)
        job = MagicMock()

        media_fill.from_sources(job)

        self.assertEqual("VPinMediaDB", job.source["name"])


if __name__ == "__main__":
    unittest.main()
