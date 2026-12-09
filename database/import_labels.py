"""Validate the openFDA snapshots and load them into PostgreSQL atomically."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit
from uuid import UUID


DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "openfda"
FILES = ("raw.json", "labels.json", "quality.json")
ENDPOINT = "https://api.fda.gov/drug/label.json"
ANNOTATION_FIELDS = (
    "brand_name", "generic_name", "substance_name", "manufacturer_name",
    "route", "product_type", "product_ndc", "rxcui",
)
WARNING_FIELDS = (
    "boxed_warning", "warnings", "warnings_and_cautions", "contraindications",
    "do_not_use", "ask_doctor", "ask_doctor_or_pharmacist", "when_using",
    "stop_use", "pregnancy_or_breast_feeding", "keep_out_of_reach_of_children",
)
USE_FIELDS = ("indications_and_usage", "purpose")
SECTION_FIELDS = USE_FIELDS + WARNING_FIELDS + (
    "active_ingredient", "dosage_forms_and_strengths", "adverse_reactions",
    "drug_interactions",
)


class ValidationError(ValueError):
    """A snapshot file is missing or disagrees with its own provenance."""


@dataclass(frozen=True)
class Snapshot:
    key: str
    digests: tuple
    payloads: tuple

    @property
    def quality(self):
        return self.payloads[2]


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def object_from_pairs(pairs):
    document = dict(pairs)
    require(len(document) == len(pairs), "duplicate JSON object key")
    return document


def reject_constant(_value):
    raise ValidationError("non-finite JSON number")


def read_document(path):
    try:
        contents = path.read_bytes()
        document = json.loads(
            contents, object_pairs_hook=object_from_pairs, parse_constant=reject_constant
        )
        require(isinstance(document, dict), "expected a JSON object")
    except (OSError, ValueError) as error:
        raise ValidationError(f"{path.name}: {error}") from error
    return hashlib.sha256(contents).hexdigest(), document


def is_text(value):
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def normalized_strings(values, *, ignore_case=False):
    require(isinstance(values, list), "expected an array in a raw label")
    require(all(isinstance(value, str) and "\0" not in value for value in values),
            "expected text values in a raw label array")
    cleaned = {}
    for value in values:
        value = value.strip()
        if value:
            cleaned.setdefault(value.casefold() if ignore_case else value, value)
    return list(cleaned.values())


def validate_label(label, original, terms):
    label_id = label["label_id"]
    set_id = label["set_id"]
    require(str(UUID(label_id)) == label_id and str(UUID(set_id)) == set_id,
            "expected canonical label and set UUIDs")
    effective_date = date.fromisoformat(label["effective_date"])
    require(type(label["version"]) is int and 0 < label["version"] <= 2_147_483_647,
            "version must fit a positive PostgreSQL integer")
    require((set_id, str(label["version"]), effective_date.strftime("%Y%m%d")) ==
            (original["set_id"], str(original["version"]), original["effective_time"]),
            "normalized identity does not match raw label")
    url = urlsplit(label["source_url"])
    require(url._replace(query="").geturl() == ENDPOINT and
            parse_qs(url.query) == {"search": [f'id:"{label_id}"']},
            "source_url does not identify the original openFDA record")
    require(isinstance(label["sample_terms"], list) and
            len(label["sample_terms"]) == len(terms) and set(label["sample_terms"]) == terms,
            "normalized sample terms do not match raw queries")
    require(label["review_status"] == "pending_review", "expected pending_review status")

    annotations = {
        field: normalized_strings(original["openfda"].get(field, []), ignore_case=True)
        for field in ANNOTATION_FIELDS
    }
    require(label["annotations"] == annotations, "annotations do not match normalized raw values")
    sections = {}
    for field in SECTION_FIELDS:
        values = normalized_strings(original.get(field, []))
        if values:
            sections[field] = values
    require(label["sections"] == sections, "sections do not match normalized raw values")


def validate_documents(raw_hash, raw, normalized, quality):
    require(raw["endpoint"] == ENDPOINT, "unexpected raw endpoint")
    fetched_at = datetime.fromisoformat(raw["fetched_at_utc"].replace("Z", "+00:00"))
    require(fetched_at.tzinfo is not None and fetched_at.utcoffset().total_seconds() == 0,
            "fetched_at_utc must be a UTC timestamp")
    for field in ("source", "market", "fetched_at_utc", "raw_sha256"):
        require(is_text(normalized[field]) and normalized[field] == quality[field],
                f"labels.json and quality.json disagree on {field}")
    market = normalized["market"]
    require(len(market) == 2 and all("A" <= letter <= "Z" for letter in market),
            "market must be a two-letter country code")
    require(raw["fetched_at_utc"] == normalized["fetched_at_utc"],
            "raw and normalized fetch timestamps disagree")
    require(raw_hash == normalized["raw_sha256"], "raw.json SHA-256 mismatch")

    raw_by_id = {}
    sample_terms = defaultdict(set)
    downloaded_by_query = Counter()
    dataset_dates = set()
    require(isinstance(raw["batches"], list) and raw["batches"], "expected raw batch array")
    for batch in raw["batches"]:
        term = batch["term"]
        require(is_text(term), "expected a nonempty raw query term")
        request_url = urlsplit(batch["url"])
        require(request_url._replace(query="").geturl() == ENDPOINT,
                "unexpected raw batch URL")
        response = batch["response"]
        results = response["results"]
        require(isinstance(results, list), "expected raw results array")
        downloaded_by_query[term] += len(results)
        dataset_dates.add(date.fromisoformat(response["meta"]["last_updated"]).isoformat())
        for original in results:
            label_id = original["id"]
            require(is_text(label_id), "expected a raw label ID")
            require(raw_by_id.setdefault(label_id, original) == original,
                    f"conflicting raw records for ID {label_id}")
            sample_terms[label_id].add(term)

    labels = normalized["labels"]
    require(isinstance(labels, list) and labels, "expected normalized labels array")
    label_ids = set()
    coverage = Counter()
    multiple_substances = 0
    for label in labels:
        label_id = label["label_id"]
        require(is_text(label_id) and label_id in raw_by_id and label_id not in label_ids,
                "duplicate normalized label ID or ID absent from raw results")
        try:
            validate_label(label, raw_by_id[label_id], sample_terms[label_id])
        except ValidationError as error:
            raise ValidationError(f"label {label_id}: {error}") from error
        label_ids.add(label_id)
        annotations = label["annotations"]
        sections = label["sections"]
        coverage.update(field for field, values in (annotations | sections).items() if values)
        coverage["any_warning_section"] += any(field in sections for field in WARNING_FIELDS)
        coverage["any_use_section"] += any(field in sections for field in USE_FIELDS)
        multiple_substances += len(annotations["substance_name"]) > 1

    downloaded = sum(downloaded_by_query.values())
    require(label_ids == raw_by_id.keys(), "raw label IDs absent from the normalized snapshot")
    expected_quality = {
        "downloaded_by_query": dict(downloaded_by_query),
        "source_dataset_dates": sorted(dataset_dates),
        "downloaded": downloaded,
        "duplicate_labels_removed": downloaded - len(raw_by_id),
        "older_or_conflicting_versions_removed": 0,
        "conflicts": [],
        "quarantined_label_sets": [],
        "rejected": [],
        "normalized_pending_review": len(labels),
        "records_with_multiple_substances": multiple_substances,
        "field_coverage": {
            field: coverage[field]
            for field in ANNOTATION_FIELDS + SECTION_FIELDS + (
                "any_warning_section", "any_use_section",
            )
        },
    }
    for field, expected in expected_quality.items():
        require(quality[field] == expected, f"quality.json mismatch for {field}")


def read_snapshot(path):
    try:
        documents = [read_document(path / filename) for filename in FILES]
        digests, payloads = zip(*documents)
        validate_documents(digests[0], *payloads)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValidationError(f"{path.name}: {error}") from error
    return Snapshot(path.name, digests, payloads)


def snapshot_paths(data_dir):
    if any((data_dir / filename).exists() for filename in FILES):
        return [data_dir]
    return sorted(path for path in data_dir.iterdir() if path.is_dir() and not path.name.startswith("."))


def import_snapshots(snapshots, database_url):
    try:
        import psycopg
        from psycopg.types.json import Jsonb
    except ImportError as error:
        raise ValueError("Install the PostgreSQL dependency from database/requirements.txt.") from error

    context = "PostgreSQL connection"
    batch_ids = []
    try:
        with psycopg.connect(database_url) as connection:
            with connection.cursor() as cursor:
                for snapshot in snapshots:
                    context = f"PostgreSQL import of {snapshot.key}"
                    cursor.execute(
                        "SELECT pharma.import_label_batch(%s, %s, %s, %s, %s, %s, %s)",
                        (snapshot.key, *snapshot.digests, *(Jsonb(doc) for doc in snapshot.payloads)),
                    )
                    batch_ids.append(cursor.fetchone()[0])
                context = "PostgreSQL transaction commit"
    except psycopg.Error as error:
        code = f" (SQLSTATE {error.sqlstate})" if error.sqlstate else ""
        raise ValueError(f"{context} failed{code}.") from error
    return batch_ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR,
                        help="snapshot folder or parent directory (default: data/openfda)")
    parser.add_argument("--check-only", action="store_true", help="validate without connecting to PostgreSQL")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"),
                        help="PostgreSQL connection URL (defaults to DATABASE_URL)")
    args = parser.parse_args()
    if not args.check_only and not args.database_url:
        parser.error("provide --database-url or set DATABASE_URL, or use --check-only")

    try:
        paths = snapshot_paths(args.data_dir.resolve())
        require(paths, "no snapshot folders found")
        snapshots = [read_snapshot(path) for path in paths]
        if args.check_only:
            batch_ids = [None] * len(snapshots)
        else:
            batch_ids = import_snapshots(snapshots, args.database_url)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    for snapshot, batch_id in zip(snapshots, batch_ids):
        metadata = snapshot.quality
        result = "validated" if batch_id is None else f"imported as batch {batch_id}"
        print(f"{snapshot.key}: {result}, {metadata['normalized_pending_review']} labels "
              f"from {metadata['downloaded']} raw results.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
