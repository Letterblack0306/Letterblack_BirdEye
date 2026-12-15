from lbe_guard_inspector.project_profiler import ProjectProfiler
from lbe_guard_inspector.guard_catalog import select_guard_catalog


def test_profiles_only_allowlisted_signals(tmp_path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "CSXS").mkdir(); (tmp_path / "CSXS" / "manifest.xml").write_text("<ExtensionManifest/>", encoding="utf-8")
    profile = ProjectProfiler().profile(tmp_path)
    assert profile["outcome"] == "profiled"
    assert profile["workspace_id"].startswith("workspace_")
    assert profile["target_project_root"] == str(tmp_path.resolve())
    assert profile["guard_packs"] == ["generic", "cep"]
    assert all(item["sha256"] for item in profile["signals"])


def test_unknown_workspace_is_insufficient_evidence(tmp_path):
    profile = ProjectProfiler().profile(tmp_path)
    assert profile["outcome"] == "insufficient_evidence"
    assert profile["guard_packs"] == []


def test_profiles_cep_manifest_under_src_and_selects_cep_guards(tmp_path):
    manifest = tmp_path / "src" / "CSXS" / "manifest.xml"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("<ExtensionManifest/>", encoding="utf-8")

    profile = ProjectProfiler().profile(tmp_path)
    catalog = select_guard_catalog(profile)

    assert profile["outcome"] == "profiled"
    assert [item["path"] for item in profile["signals"]] == ["src/CSXS/manifest.xml"]
    assert "cep" in profile["guard_packs"]
    assert "cep.manifest_exists" in catalog["optional_guard_ids"]


def test_profile_reads_signals_through_injected_reader(tmp_path):
    signal = tmp_path / "pyproject.toml"
    signal.write_text("[project]", encoding="utf-8")
    read_paths = []

    profile = ProjectProfiler().profile(
        tmp_path,
        file_reader=lambda path: read_paths.append(path) or b"[project]",
    )

    assert read_paths == [signal]
    assert profile["signals"][0]["sha256"]


def test_snapshot_changes_only_when_approved_signal_changes(tmp_path):
    path = tmp_path / "pyproject.toml"; path.write_text("[project]", encoding="utf-8")
    profiler = ProjectProfiler(); first = profiler.snapshot(profiler.profile(tmp_path))
    path.write_text("[project]\nname='x'", encoding="utf-8")
    assert profiler.snapshot(profiler.profile(tmp_path))["profile_hash"] != first["profile_hash"]
