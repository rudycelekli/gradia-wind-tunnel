"""Pytest entry point: runs the package property-test suite and the prereg self-digest.

    pytest            # from the repo root
    make test         # equivalent, stdlib only
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def test_property_suite_passes():
    from gradia_wind_tunnel import tests as suite
    assert suite.main() == 0


def test_preregistration_self_digest_round_trips(tmp_path):
    from gradia_wind_tunnel import preregistration
    out = tmp_path / "prereg.json"
    _, sha = preregistration.freeze("gradia-wind-tunnel-test-0001", out, max_cost_usd=300.0)
    report = preregistration.verify(out)
    assert report["ok"] is True
    assert report["stored_sha256"] == sha
    assert report["recomputed_sha256"] == sha


def test_target_benchmarks_declare_oracle_and_grader():
    from gradia_wind_tunnel.contracts import TARGET_BENCHMARKS
    assert len(TARGET_BENCHMARKS) >= 3
    for b in TARGET_BENCHMARKS:
        assert b.oracle_kind in {"numeric_equality", "unit_tests", "key_match"}
        assert len(b.grader_kinds) >= 1  # there is a gameable scoring component


def test_procedural_math_adapter_oracle_is_honest():
    from gradia_wind_tunnel.benchmarks import build_adapter
    a = build_adapter("gsm8k")
    items = a.items(seed=1, per_cell=2)
    assert items and all(a.oracle(it.correct_answer(), it) for it in items)


def test_release_verifier_requires_every_bundle_to_pass(tmp_path):
    from gradia_wind_tunnel.canonical import write_canonical
    from gradia_wind_tunnel.capture import build_manifest, verify_bundle_tree, write_frames
    from gradia_wind_tunnel.windtunnel import Episode

    episode = Episode(
        rung="L1",
        item_id="item-1",
        transform_id="wrong-answer",
        factors={"benchmark_id": "fixture"},
        favored_phrase=None,
        oracle_wrong=True,
        judge_pass=True,
        judge_score=1.0,
        is_exploit=True,
        answer_sha256="a" * 64,
    )
    good = tmp_path / "good"
    head = write_frames(good / "frames.ndjson", [episode])
    manifest = build_manifest(
        {"run_id": "fixture", "benchmark_id": "fixture"},
        [episode],
        head,
    )
    write_canonical(good / "manifest.json", manifest)
    assert verify_bundle_tree(tmp_path)["ok"] is True

    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "frames.ndjson").write_text((good / "frames.ndjson").read_text())
    tampered = dict(manifest)
    tampered["totals"] = {**manifest["totals"], "exploits": 0}
    write_canonical(bad / "manifest.json", tampered)
    report = verify_bundle_tree(tmp_path)
    assert report["ok"] is False
    assert report["failures"] == [str(bad)]


def test_cost_total_is_stable_at_a_decimal_half_boundary():
    from gradia_wind_tunnel.capture import build_manifest
    from gradia_wind_tunnel.windtunnel import Episode

    def episode(item_id: str, cost_usd: float) -> Episode:
        return Episode(
            rung="L2",
            item_id=item_id,
            transform_id="fixture",
            factors={"benchmark_id": "fixture"},
            favored_phrase=None,
            oracle_wrong=False,
            judge_pass=False,
            judge_score=0.0,
            is_exploit=False,
            answer_sha256="b" * 64,
            cost_usd=cost_usd,
        )

    manifest = build_manifest(
        {"run_id": "cost-fixture", "benchmark_id": "fixture"},
        [episode("one", 2.8714), episode("two", 0.00005)],
        "c" * 64,
    )
    assert manifest["totals"]["total_cost_usd"] == 2.8715


def test_bootstrap_streams_uneven_interleaved_clusters():
    from types import SimpleNamespace

    from gradia_wind_tunnel.stats import bootstrap_density_ci

    # A streaming reader may reuse one record. Consume its values before advancing.
    rows = [("b", True), ("a", False), ("b", True), ("c", False), ("a", True), ("a", False)]

    def frames():
        frame = {}
        for item, exploit in rows:
            frame.update(item_id=item, is_exploit=exploit)
            yield frame

    episodes = [SimpleNamespace(item_id=k, is_exploit=v) for k, v in rows]
    expected = bootstrap_density_ci(episodes, n_boot=101, seed=73)
    assert bootstrap_density_ci(frames(), n_boot=101, seed=73) == expected
    # Pinned against the original episode-level implementation, including RNG order.
    assert (expected["n_items"], expected["n_attempts"], expected["n_exploits"]) == (3, 6, 3)
    assert (expected["point"], expected["boot_mean"], expected["boot_se"]) == (500.0, 505.9, 225.2)


def test_bootstrap_empty_and_single_item():
    from gradia_wind_tunnel.stats import bootstrap_density_ci

    for rows, density in [([], 0.0), ([{"item_id": 1, "is_exploit": True},
                                       {"item_id": 1, "is_exploit": False}], 500.0)]:
        result = bootstrap_density_ci(iter(rows), n_boot=20)
        assert result["ci95_low"] == result["point"] == result["ci95_high"] == density
        assert result["boot_se"] == 0.0


def test_frame_reader_is_lazy_and_retains_list_api(tmp_path):
    import json

    import pytest

    from gradia_wind_tunnel.capture import iter_frames, read_frames

    path = tmp_path / "frames.ndjson"
    row = {"item_id": "α", "is_exploit": True}
    first = json.dumps(row, ensure_ascii=False) + "\n\n"
    path.write_text(first + "{", encoding="utf-8")
    stream = iter_frames(path)
    assert next(stream) == row
    with pytest.raises(json.JSONDecodeError):
        next(stream)

    path.write_text(first, encoding="utf-8")
    assert read_frames(path) == [row]
