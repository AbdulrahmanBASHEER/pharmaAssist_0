# PharmaAssist report to database mapping

## Report references

The supplied `PharmaAssist_Final_Report.docx` and `PharmaAssist_Final_Report.pdf` contain the same data requirements and figures. The page numbers below refer to the 43-page PDF. The table of contents uses earlier page numbers for some sections.

| Report pages | Requirements used for this handoff |
| --- | --- |
| 8–9, 13–14 | Search medicines by name and ingredient, show source information and warnings, and support governed alternatives. |
| 17–19 | Use approved data in public results. Keep guest use temporary. Support employee review and administrator publishing. |
| 20–23 | Route the frontend through the backend. Query approved data before calling the chatbot. Ask for clarification when the match is weak. |
| 25–28 | Preserve catalogue identity, ingredient and label information, source provenance, update batches, review decisions, and publication history. |
| 29–30 | Try exact names, normalized names and brand mappings, then ingredients and similar names. Use only approved alternative relationships. The backend generates chatbot explanations after retrieving approved records. |
| 31–38 | The screenshots illustrate catalogue, interaction, alternative, scanning, and account interfaces. Displayed examples and counts are mockup content. |
| 39–42 | Keep saved interactions with signed-in accounts, allow optional search-linked feedback, and evaluate search behavior and content with pharmacists. Plan separate integrations for live pharmacy data and future features. |

## Catalogue and publication

| Report concept | PostgreSQL handoff |
| --- | --- |
| Drug record | Use the source label set as the stable identity in `pharma.label_sets` and retain label versions in `pharma.label_versions`. Brands and generic names can describe multiple distinct products. |
| Ingredients and identifiers | Store provided names and codes in `pharma.label_attributes`. Keep multiple ingredient names for combination labels. An identifier found in the label is source metadata. |
| Warnings, dosage, side effects, and general use | Preserve the supplied label text in `pharma.label_sections`. Render only the sections present for the selected approved version. Structured severity, numeric dosage, or age-specific rules need separate evidence and review. |
| Source, update batch, and cleaning | Track dataset and import provenance in `pharma.import_batches` and `pharma.batch_labels`. Keep the source labels traceable even when the same version occurs in multiple inputs. |
| Employee and administrator decisions | Record content review in `pharma.label_reviews` and release decisions in `pharma.label_publications`. Store the reviewer and publisher through managed identities. Technical import checks leave new content pending review. |
| Search and chatbot | Query the `pharma_api` read contract from the backend. The frontend calls the backend's HTTP API. Keep the `pharma` schema private to the import and review workflow. |

Figure 3.4.1 labels the approved database as MySQL. The team selected PostgreSQL for implementation. Figure 4.2 also labels the `User` primary key `chat_id`, repeats `old_value` on the cleaning log, and draws one ingredient per drug. Use an application-owned user identifier, track original and revised values distinctly where applicable, and preserve all ingredients attached to a label.

## Data coverage and team ownership

- The supplied US reference catalogue, openFDA pilot, and academic sample contain label records and their source metadata. Sections and identifiers vary by label. Display missing fields as unavailable.
- Curated therapeutic equivalents, drug-pair interaction rules, and verified severity ratings require additional reviewed records. Same-ingredient search matches can support discovery. Display a substitution or pair-level interaction result only with evidence for that relationship. For an unchecked pair, show that interaction information is unavailable.
- The report proposes DailyMed, RxNorm/RxNav, FDA Orange Book, and local pharmacy feeds. The supplied files do not contain a dedicated crosswalk, therapeutic-equivalence feed, or inventory and pricing feed. Keep local stock, local brand mappings, and price observations in separate sourced data owned by the future integration.
- The backend owns account identities and permissions, preferences, saved chats and searches, alerts, and feedback. Keep ordinary guest searches and chatbot sessions temporary. Link feedback to a saved search only when the account owns that search. Paid accounts, pharmacy reservations, barcode or image scanning, and personalized alerts depend on backend work or additional data and services.

## Integration checks

1. Import the same snapshots twice and verify stable label identities and source membership. Confirm that a pending label is absent from public queries.
2. Review and publish a label in a test environment. Check that drug details, warnings, and provenance all use the same published version. Reject a subsequent version and confirm that it remains private.
3. Exercise exact, normalized, ingredient, approximate, and no-result queries. Keep approximate results distinguishable and ask for confirmation before using an ambiguous match to ground a chatbot answer.
4. Test missing sections, missing interaction evidence, an empty alternatives list, and absent local stock or prices. Pass explicit unavailable states to the frontend.
