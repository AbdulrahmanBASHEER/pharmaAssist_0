# PharmaAssist backend integration

The backend in [`backend/`](../backend/README.md) implements this contract: the routes suggested below, plus the assistant, accounts and staff review. This page describes the database side it relies on, for anyone building another client of the catalogue.

## Database access

`database/backend_roles.sql` creates two ready-made roles: `pharma_backend` for the API (the grants below, plus the `app` schema and three private columns it reads) and `pharma_backend_staff` for the staff routes (the review views and the workflow functions). Run it as the migration owner and grant the roles to your service logins, and run it again after new migrations so it covers new tables and functions. The manual grants below are the catalogue-only minimum.

Migration `006_curation.sql` adds the write path for curated data: `pharma.propose_curation` (an active pharmacist), `pharma.decide_curation` (a different active admin), `pharma.remove_curation`, `pharma.record_offer` and `pharma.remove_offer`, all `SECURITY DEFINER` with their own role checks. `pharma_api.market_offers` gains `offer_id` and `city`, and `pharma_api.name_aliases` exposes the Arabic and regional names from `007_name_aliases.sql`.

Use a dedicated PostgreSQL login for the backend's catalogue reads. Provision the login and password in your deployment environment. Run these grants as the migration owner. Replace `app_backend_login` with your service's existing login role. Keep the migration and import connection string in the migration environment.

```sql
CREATE ROLE pharma_catalog_reader NOLOGIN;
GRANT USAGE ON SCHEMA pharma_api TO pharma_catalog_reader;
GRANT SELECT ON pharma_api.medicines, pharma_api.alternatives, pharma_api.interactions,
    pharma_api.market_offers TO pharma_catalog_reader;
GRANT EXECUTE ON FUNCTION pharma_api.search_medicines(text, integer) TO pharma_catalog_reader;
GRANT pharma_catalog_reader TO app_backend_login;
```

The installer creates no PostgreSQL login roles. Only the owner and explicitly authorized connections can access the private schema. Use `pharma_api` for public search, details, and chatbot grounding.

## Search and details

Run these parameterized queries from the backend. `$1` and `$2` are bound PostgreSQL parameters. Translate the placeholders to your database client's syntax if needed.

```sql
SELECT * FROM pharma_api.search_medicines($1, $2);
SELECT * FROM pharma_api.medicines WHERE medicine_id = $1::uuid;
SELECT * FROM pharma_api.alternatives WHERE medicine_id = $1::uuid;
SELECT * FROM pharma_api.interactions
WHERE first_medicine_id = least($1::uuid, $2::uuid)
  AND second_medicine_id = greatest($1::uuid, $2::uuid);
SELECT * FROM pharma_api.market_offers WHERE medicine_id = $1::uuid
ORDER BY observed_at DESC;
```

`medicine_id` is the stable SPL set UUID. Use it for navigation, saved references, and details. `label_id` identifies the version consulted. Identical names or ingredients can identify several distinct products.

| Search field | Meaning |
| --- | --- |
| `display_name` | Preferred brand name with a generic name fallback |
| `matched_name` | Source value responsible for the match |
| `match_kind` | `exact_name`, `normalized_name`, `brand_variant`, `ingredient`, or `similar_name`, in ranking order |
| `score` | Name-match score used for search, with trigram similarity for approximate matches |

Search uses exact brand or generic names, normalized punctuation and spacing, complete words within longer brand names, exact ingredient names, then approximate matches. Approximate matching uses trigram similarity and single-character edits for names of four characters or more. Blank queries and queries over 120 characters return no rows. The limit defaults to 20 and is bounded to 1–50. Keep approximate matches visible as suggestions. For ambiguous results, ask the user to select the product before requesting a chatbot explanation.

Medicine details include `label_id`, `version`, `market`, `effective_date`, `published_at`, and `source_url`. `attributes` is a JSON object of ordered string arrays with keys `brand_name`, `generic_name`, `substance_name`, `manufacturer_name`, `route`, `product_type`, `product_ndc`, and `rxcui`. `sections` is a JSON object of ordered text arrays keyed by source section. Example keys are `indications_and_usage`, `purpose`, `boxed_warning`, `warnings_and_cautions`, `contraindications`, `adverse_reactions`, `dosage_forms_and_strengths`, and `drug_interactions`. Display missing sections or empty arrays as unavailable. Keep the source and effective date beside the label content.

The backend exposes `GET /api/medicines/search?q=…`, `GET /api/medicines/{medicineId}`, `GET /api/medicines/{medicineId}/alternatives`, `GET /api/medicines/{medicineId}/offers`, and `GET /api/interactions?first=…&second=…`. For a medicine ID absent from the approved view, return `404`. Return empty search results when the catalogue has no match. Display an unavailable state for absent interaction and inventory evidence. The `drug_interactions` section is source text from a single label. Pair-level results require evidence for the exact pair and label versions.

## Development preview

Use the private preview on a development database. This query selects the most recently fetched bundled reference batch and runs the same name ranking. Use its `medicine_id` and `label_id` to retrieve the matching row in `pharma.label_details`. Preview data is pending review at import.

```sql
SELECT results.*
FROM (
    SELECT batch_id FROM pharma.import_batches
    WHERE dataset_key = '01 - US Reference Catalogue - 400 Labels'
    ORDER BY fetched_at DESC, batch_id DESC LIMIT 1
) AS reference
CROSS JOIN LATERAL pharma.preview_search(reference.batch_id, 'ibuprofen', 10) AS results;
```

## Staff review and publication

`pharma.review_queue` lists batch members with their decision status. `pharma.label_details` provides the source text for review. As a trusted administrator, register the backend's existing staff identifiers in `pharma.staff_members` with the appropriate `pharmacist` or `admin` role. Each backend mutation must derive the actor ID from the authenticated session. Use separately authorized staff connections or services and grant execution on the specific functions needed for each workflow.

| Staff operation | Function and arguments |
| --- | --- |
| Review a label version | `pharma.review_label(label_id, pharmacist_id, decision, notes)` returns the review ID. Decisions are `accepted`, `needs_changes`, and `rejected`. |
| Publish an accepted version | `pharma.publish_label(label_id, review_id, admin_id, notes)` requires the latest accepted review for that version. It returns `false` for a repeat of the current publication. |
| Withdraw the current version | `pharma.withdraw_label(label_id, admin_id, notes)` removes that version from public results and records the action. |

The publication transaction retains one live version per set, rejects replacing a live version with an older one, and logs publication, supersession, and withdrawal. Keep direct writes to catalogue, review, and publication tables with the migration or administrative owner. `pharma.curated_alternatives`, `pharma.curated_interactions`, and `pharma.market_offers` are reserved for separately sourced and verified data. The public relationships resolve only when both reviewed label versions are live.
