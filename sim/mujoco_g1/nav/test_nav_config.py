"""nav_config.merged: host base < host overlay < sim overlay; the overlay key is dropped."""
from nav_config import merged


def test_sim_layer_wins_and_host_tuning_survives(tmp_path):
    (tmp_path / "path_manager.yaml").write_text(
        "path_manager:\n  overlay: tune.yaml\n  planner: cf_dwa_move\n  a: 1\n  b: 1\n", encoding="utf-8")
    (tmp_path / "tune.yaml").write_text("path_manager:\n  b: 2\n  c: 2\n", encoding="utf-8")
    sim = tmp_path / "sim.yaml"
    sim.write_text("path_manager:\n  planner: astar\n", encoding="utf-8")
    assert merged(str(tmp_path), str(sim)) == {"planner": "astar", "a": 1, "b": 2, "c": 2}


def test_later_overlay_wins(tmp_path):
    (tmp_path / "path_manager.yaml").write_text("path_manager:\n  a: 1\n", encoding="utf-8")
    (tmp_path / "s.yaml").write_text("path_manager:\n  a: 2\n  b: 2\n", encoding="utf-8")
    (tmp_path / "o.yaml").write_text("path_manager:\n  a: 3\n", encoding="utf-8")
    assert merged(str(tmp_path), str(tmp_path / "s.yaml"), str(tmp_path / "o.yaml")) == {"a": 3, "b": 2}
