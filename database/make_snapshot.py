"""Turn saved openFDA responses into a snapshot folder that `import_labels.py` accepts.

    python database/make_snapshot.py responses.json "data/openfda/04 - Medicines Used in Palestine"

`responses.json` is {"at": ISO time, "batches": [[term, request URL, response text], ...]}. The responses
are kept as they came in `raw.json`; nothing is reworded."""

from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import quote

from import_labels import (ANNOTATION_FIELDS, ENDPOINT, SECTION_FIELDS, USE_FIELDS, WARNING_FIELDS, normalized_strings,
                           read_snapshot)

SOURCE = "U.S. Food and Drug Administration (openFDA Drug Labeling)"


def write(path, document):
    text = json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n"
    path.write_bytes(text.encode("utf-8"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main(source, folder):
    saved = json.loads(Path(source).read_text(encoding="utf-8"))
    fetched = datetime.fromisoformat(saved["at"].replace("Z", "+00:00")).replace(microsecond=0).isoformat()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    batches = [{"term": term, "url": url, "response": json.loads(text)} for term, url, text in saved["batches"]]
    raw_hash = write(folder / "raw.json", {"endpoint": ENDPOINT, "fetched_at_utc": fetched, "batches": batches})

    found, terms = {}, {}
    for batch in batches:
        for record in batch["response"]["results"]:
            found.setdefault(record["id"], record)
            terms.setdefault(record["id"], []).append(batch["term"])
    labels = []
    for label_id, record in found.items():
        day = record["effective_time"]
        labels.append({
            "label_id": label_id, "set_id": record["set_id"], "version": int(record["version"]),
            "effective_date": f"{day[:4]}-{day[4:6]}-{day[6:]}",
            "source_url": f"{ENDPOINT}?search=" + quote(f'id:"{label_id}"', safe=""),
            "sample_terms": sorted(set(terms[label_id])), "review_status": "pending_review",
            "annotations": {f: normalized_strings(record["openfda"].get(f, []), ignore_case=True) for f in ANNOTATION_FIELDS},
            "sections": {f: v for f in SECTION_FIELDS if (v := normalized_strings(record.get(f, [])))},
        })
    head = {"source": SOURCE, "market": "US", "fetched_at_utc": fetched, "raw_sha256": raw_hash}
    write(folder / "labels.json", {**head, "labels": labels})
    coverage = Counter()
    for label in labels:
        coverage.update(f for f, v in (label["annotations"] | label["sections"]).items() if v)
        coverage["any_warning_section"] += any(f in label["sections"] for f in WARNING_FIELDS)
        coverage["any_use_section"] += any(f in label["sections"] for f in USE_FIELDS)
    downloaded = {b["term"]: len(b["response"]["results"]) for b in batches}
    write(folder / "quality.json", {
        **head, "downloaded_by_query": downloaded,
        "source_dataset_dates": sorted({b["response"]["meta"]["last_updated"] for b in batches}),
        "downloaded": sum(downloaded.values()), "duplicate_labels_removed": sum(downloaded.values()) - len(labels),
        "older_or_conflicting_versions_removed": 0, "conflicts": [], "quarantined_label_sets": [], "rejected": [],
        "normalized_pending_review": len(labels),
        "records_with_multiple_substances": sum(len(x["annotations"]["substance_name"]) > 1 for x in labels),
        "field_coverage": {f: coverage[f] for f in ANNOTATION_FIELDS + SECTION_FIELDS + ("any_warning_section", "any_use_section")},
    })
    read_snapshot(folder)
    print(f"{folder.name}: {len(labels)} labels for {len(batches)} searches, checked.")


if __name__ == "__main__":
    main(*sys.argv[1:3])
