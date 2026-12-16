"""The shipped pack_names.json and how the classifier merges it into labels.json."""

import json

from app.services.photo_models import PACK_NAMES, apply_pack_names, brand_of, load_pack_names

STATUSES = {"ok", "us-brand", "check", "unknown", "not-medicine"}


def test_shipped_file_covers_the_dataset():
    packs = json.loads(PACK_NAMES.read_text(encoding="utf-8"))["packs"]
    assert len(packs) == 150
    for label, entry in packs.items():
        assert entry["status"] in STATUSES, label
        assert entry["names"] and entry["names"][0].strip(), label
        assert len({n.lower() for n in entry["names"]}) == len(entry["names"]), label
        if entry["status"] == "ok" and entry["brand"].lower() not in {i.lower() for i in entry["ingredients"]}:
            assert entry["source"], label   # checked against a page
        if entry["status"] != "us-brand" and entry["ingredients"]:
            assert entry["names"][0] == entry["ingredients"][0], label   # ingredient first


def test_merge_by_label_then_by_brand(tmp_path):
    file = tmp_path / "pack_names.json"
    file.write_text(json.dumps({"packs": {
        "Brufen 30 tablets": {"brand": "Brufen", "names": ["Ibuprofen", "Brufen"]},
        "Fucidin 15 g cream": {"brand": "Fucidin", "names": ["Fusidic acid", "Fucidin"]},
        "Empty 1 tablet": {"names": []}}}))
    classes = [{"label": "Brufen 30 Tablets", "names": ["Brufen"]},        # same label, other case
               {"label": "Fucidin 30 g cream", "names": ["Fucidin"]},      # other size: by brand
               {"label": "Empty 1 tablet", "names": ["Empty"]},            # no names listed: kept
               {"label": "My own pack", "names": ["My own pack"]}]
    assert apply_pack_names(classes, *load_pack_names(file, tmp_path / "missing.json")) == 2
    assert [c["names"] for c in classes] == [["Ibuprofen", "Brufen"], ["Fusidic acid", "Fucidin"],
                                            ["Empty"], ["My own pack"]]


def test_broken_file_is_ignored(tmp_path):
    file = tmp_path / "pack_names.json"
    file.write_text("{ not json")
    assert load_pack_names(file) == ({}, {})


def test_brand_of():
    assert brand_of("Night & Day 10 tablets") == "Night & Day"
    assert brand_of("Reparil-Gel N 40 g gel") == "Reparil-Gel N"
    assert brand_of("Bronchicum Elixir 100 ml nan") == "Bronchicum"
