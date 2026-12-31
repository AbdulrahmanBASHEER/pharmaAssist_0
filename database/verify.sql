\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;

DO $$
DECLARE
    reference_key constant text := '01 - US Reference Catalogue - 400 Labels';
    pilot_key constant text := '02 - openFDA Pilot - 52 Labels';
    academic_key constant text := '03 - Academic Review Sample - 6 Labels';
    palestine_key constant text := '04 - Medicines Used in Palestine';
    more_key constant text := '05 - More Medicines Used in Palestine, Part 1';
    rest_key constant text := '06 - More Medicines Used in Palestine, Part 2';
    israel_key constant text := '07 - Medicines on the Israeli Price List';
    shared_set constant uuid := '05b9b595-05d9-469f-82a3-c2bc94c50be2';
    expected record;
    actual record;
BEGIN
    IF (SELECT count(*) FROM pharma.import_batches) <> 7
       OR (SELECT count(*) FROM pharma.batch_labels) <> 1321
       OR (SELECT count(DISTINCT label_id) FROM pharma.batch_labels) <> 1314
       OR (SELECT count(*) FROM pharma.label_versions) <> 1314
       OR (SELECT count(*) FROM pharma.label_sets) <> 1313 THEN
        RAISE EXCEPTION 'Expected 7 bundled batches, 1321 memberships, 1314 label versions, and 1313 sets';
    END IF;

    FOR expected IN
        SELECT *
        FROM (VALUES
            (reference_key, 400, 408, '2026-12-03T06:54:29+00:00'::timestamptz,
             'fd5f7d85121b90df094c694aed81ba5935a7e1b9a7a42d8f81a77d469ebf26f0',
             'a704de9e33a2807bd6bc1228a6575851ff494622af21cea4f382c8226aa39928',
             'fdcb2d3b91dedf1c377cf69eb7332d5b082a39cc3a3c4e475674698fd5d1bb03'),
            (pilot_key, 52, 56, '2026-11-09T17:02:55+00:00'::timestamptz,
             '9ea34fa6b0f7015ab44146af569e056ec6aff3448b26060160976df46102c4c5',
             'e2ef1c48a9d456751f545d94f103feba884ecba662038a85ac31e2d144261aea',
             '864f677348f96a14f89365da6cafa2e7bf2754e023bac29436c38a2c8be0d260'),
            (academic_key, 6, 6, '2026-11-18T19:01:43+00:00'::timestamptz,
             'c50c8e5310384aa575cd2588d86134e0ea773c0872670c23133944a3c4e9c3aa',
             '487c22278062e6c37d7e9398b4fe4219f9a6e16b05dfc6f0600e25e7cf90f79c',
             '190a09176da706bbda2c913b251cdb8b5098041b4ad173a9f6a70d6139aebc51'),
            (palestine_key, 142, 142, '2026-12-28T22:55:28+00:00'::timestamptz,
             'ea442cc2abff7d895d57a02a4f51fc071ed6041aaccfd77e38eed450bc3dcd17',
             '905470e3d2019f007ae9c5ece75b8bb74689e29ce4b52ad246858ec80831d4b8',
             '7234010a031ea68aa286ce7684ba3e34f02eb8c7098bfd15e88b3467b895b521'),
            (more_key, 234, 234, '2026-12-29T00:07:19+00:00'::timestamptz,
             '3b9da21a64fd517017d65a6104b75b99e36e3377d1a7fa228a1824d010be5940',
             'bec085934221ba428f0a7183a0aaf1a6fb06756a773214700c7b74b586563f9c',
             'ab2cb3e3d3b02f1479a82e760d9340a264d55c600c80f7b6c9f0d2cd716cf541'),
            (rest_key, 245, 245, '2026-12-29T00:07:19+00:00'::timestamptz,
             '16a1ddd43dac493ada7051e62ca649bc492aa0e6b3e94434e48acf9bcca223c2',
             'cb79663fc4d927cd1d2374bd90ffe72ae1b6215c9773d4333b8adb4ec1576854',
             '18343c2542f5443ddb0a1aa5fb8868aaf5d875d2fff80467eb7d36a674230703'),
            (israel_key, 242, 242, '2026-12-31T13:32:24+00:00'::timestamptz,
             '5302c203cad160e0e5b0ed491ed095bac881ed250abcd9e610d6e32c2c382df5',
             '71ca56c5199a00c20bb46ce8eaf1679aaafc4291661d1a8f3fa2248ff81b89ca',
             'e5df7471beb996eab820578c649b37f10d85f53e9990bc9714e70dee26c5102a')
        ) AS snapshot(dataset_key, label_count, raw_count, fetched_at, raw_sha256, labels_sha256, quality_sha256)
    LOOP
        SELECT count(*) AS labels, max(m.source_order) AS final_position
        INTO actual
        FROM pharma.import_batches AS b
        JOIN pharma.batch_labels AS m USING (batch_id)
        WHERE b.dataset_key = expected.dataset_key AND b.fetched_at = expected.fetched_at
          AND b.market = 'US' AND b.source_endpoint = 'https://api.fda.gov/drug/label.json'
          AND b.raw_sha256 = expected.raw_sha256
          AND b.labels_sha256 = expected.labels_sha256
          AND b.quality_sha256 = expected.quality_sha256
          AND b.raw_payload->>'endpoint' = b.source_endpoint
          AND (b.raw_payload->>'fetched_at_utc')::timestamptz = expected.fetched_at
          AND b.quality_report->>'raw_sha256' = b.raw_sha256
          AND (b.quality_report->>'normalized_pending_review')::integer = expected.label_count
          AND (b.quality_report->>'downloaded')::integer = expected.raw_count;
        IF actual.labels <> expected.label_count OR actual.final_position IS DISTINCT FROM expected.label_count THEN
            RAISE EXCEPTION 'Missing provenance or incorrect membership for %', expected.dataset_key;
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT m.label_id
        FROM pharma.batch_labels AS m JOIN pharma.import_batches AS b USING (batch_id)
        WHERE b.dataset_key = academic_key
        EXCEPT
        SELECT m.label_id
        FROM pharma.batch_labels AS m JOIN pharma.import_batches AS b USING (batch_id)
        WHERE b.dataset_key = pilot_key
    ) THEN
        RAISE EXCEPTION 'Academic sample must reuse the six matching pilot label IDs';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM (VALUES
            ('2cf156b1-81d6-05eb-e063-6394a90aa475'::uuid, 13, pilot_key),
            ('601c1976-455f-62dc-e063-6394a90a5599'::uuid, 14, reference_key)
        ) AS expected_version(label_id, version, dataset_key)
        WHERE NOT EXISTS (
            SELECT 1
            FROM pharma.label_versions AS v
            JOIN pharma.batch_labels AS m USING (label_id)
            JOIN pharma.import_batches AS b USING (batch_id)
            WHERE v.set_id = shared_set AND v.label_id = expected_version.label_id
              AND v.version = expected_version.version AND b.dataset_key = expected_version.dataset_key
        )
    ) THEN
        RAISE EXCEPTION 'Expected the pilot v13 and reference v14 from the same source set';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pharma_api.medicines AS medicine
        LEFT JOIN pharma.label_publications AS publication USING (label_id)
        LEFT JOIN LATERAL (
            SELECT review_id, decision
            FROM pharma.label_reviews
            WHERE label_id = medicine.label_id
            ORDER BY review_id DESC LIMIT 1
        ) AS latest ON true
        WHERE latest.review_id IS NULL OR publication.review_id IS DISTINCT FROM latest.review_id
           OR latest.decision IS DISTINCT FROM 'accepted'
    ) THEN
        RAISE EXCEPTION 'Public catalogue contains a label without its latest accepted review';
    END IF;
END;
$$;

SELECT (SELECT count(*) FROM pharma.import_batches) AS import_batches,
       (SELECT count(*) FROM pharma.batch_labels) AS label_memberships,
       (SELECT count(*) FROM pharma.label_versions) AS label_versions,
       (SELECT count(*) FROM pharma.label_sets) AS label_sets,
       (SELECT count(*) FROM pharma_api.medicines) AS public_medicines;
COMMIT;
