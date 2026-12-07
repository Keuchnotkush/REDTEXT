"""Structural validation of the packaged Sigma detection rules (issue #7).

Full Sigma-to-backend conversion is issue #8 (pySigma in CI). These tests pin
the things that must hold regardless of backend: the rules parse, carry the
SigmaHQ-convention metadata, map to ATT&CK, and the DGA correlation references
its base rule by name.
"""

import pathlib

import pytest

import redtext_generator

yaml = pytest.importorskip("yaml")

DETECTIONS_DIR = pathlib.Path(redtext_generator.__file__).parent / "detections"


def _docs(path):
    """Return the Sigma documents in a (possibly multi-document) rule file."""
    with open(path, encoding="utf-8") as fh:
        return [d for d in yaml.safe_load_all(fh) if d]


def _all_rule_files():
    return sorted(DETECTIONS_DIR.glob("*.yml"))


def test_detections_dir_has_rules():
    assert _all_rule_files(), "no Sigma rules found in the detections package"


def test_every_document_is_a_rule_or_correlation():
    for path in _all_rule_files():
        for doc in _docs(path):
            assert "title" in doc, f"{path.name}: a document has no title"
            is_detection = "logsource" in doc and "detection" in doc
            is_correlation = "correlation" in doc
            assert is_detection or is_correlation, (
                f"{path.name}: '{doc['title']}' is neither a detection nor a "
                "correlation rule"
            )


def test_convention_metadata_present():
    """falsepositives, level, status, tags — required by SigmaHQ conventions."""
    for path in _all_rule_files():
        for doc in _docs(path):
            for field in ("status", "tags", "falsepositives", "level"):
                assert field in doc, f"{path.name}: '{doc['title']}' missing {field}"
            assert doc["tags"], f"{path.name}: '{doc['title']}' has empty tags"


def test_tags_reference_attack_techniques():
    for path in _all_rule_files():
        for doc in _docs(path):
            assert any(t.startswith("attack.t") for t in doc["tags"]), (
                f"{path.name}: '{doc['title']}' has no attack.tXXXX technique tag"
            )


# ── The DGA rule specifically ──────────────────────────────────

DGA_FILE = DETECTIONS_DIR / "dns_dga_nxdomain_burst.yml"


def test_dga_base_rule_matches_nxdomain():
    base = _docs(DGA_FILE)[0]
    assert base["name"] == "dns_nxdomain_single_failure"
    assert base["logsource"]["category"] == "dns_query"
    assert base["detection"]["selection"]["QueryStatus"] == 9003


def test_dga_correlation_references_base_and_counts():
    docs = _docs(DGA_FILE)
    base_names = {d.get("name") for d in docs}
    corr = next(d for d in docs if "correlation" in d)
    c = corr["correlation"]
    assert c["type"] == "event_count"
    assert set(c["rules"]).issubset(base_names)  # references a base rule present here
    assert "Image" in c["group-by"]
    assert c["condition"]["gte"] >= 1
    assert c["timespan"]


def test_dga_rules_tagged_t1568_002():
    for doc in _docs(DGA_FILE):
        assert "attack.t1568.002" in doc["tags"]
