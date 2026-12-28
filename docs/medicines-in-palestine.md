# Medicines in Palestine

The database has a part of its own, the schema `palestine`, for what Palestinian sources publish about medicines. Every fact keeps its source. No price and no dose is stored.

| Table | Rows | What it holds | From |
| --- | ---: | --- | --- |
| `ingredients` | 360 | Medicines with their English and Arabic names, whether they are on the essential list, and whether Birzeit University's manual covers them | National formulary |
| `formulary_entries` | 386 | One row for each entry in the formulary: chapter, page, pregnancy letter, breastfeeding, storage | National formulary |
| `formulary_facts` | 8,695 | Uses, who should not take it, cautions, side effects and interactions | National formulary |
| `formulary_forms` | 504 | Pack forms on the formulary's list | National formulary |
| `products` | 4,574 | Trade names with active ingredient, maker, country, form and pack; 1,611 are made in Palestine | Ministry of Health |
| `essential_medicines` | 720 | The essential medicines list | Ministry of Health |
| `brands` | 159 | Brands with Arabic spellings and their source | University studies |
| `study_findings` | 20 | What Palestinian studies found, in one sentence each | University studies |
| `sources`, `terms` | 20, 374 | Every source with its address, and every term in English and Arabic | |

The view `palestine.medicine_information` joins the facts into readable rows:

```sql
SELECT kind, information, information_ar, formulary_page
FROM palestine.medicine_information WHERE medicine = 'warfarin';
```

The files are in `data/palestine`, and the tables are made by `database/migrations/008_palestine.sql`. The app loads the files when it starts if they changed. By hand: `python -m app.cli load-palestine`.

## The national formulary

*Palestinian National Formulary* (دليل الأدوية الوطني الفلسطيني), Ministry of Health with An-Najah National University, 2013, 738 pages: [PDF on the ministry's site](https://pharmacy.moh.ps/Content/PDF/VInzIA6ItPgYKz9i2BjRtvLv_sC4Tn7Bxg572BtRfmmOJm7lC.pdf). Its preface says it builds on US and British references, so its text is not copied here and the PDF is not in this repository.

`database/palestine/extract_formulary.py` reads the book and compares each sentence with a list of terms (`data/palestine/terms.csv`). It keeps the term, the section and the page. So the database says "Side effects of warfarin: bleeding, hair loss (page 342)" and a pharmacist can open that page to check. Sentences about overdose are left out of the side effects, and sentences such as "not recommended for" out of the uses.

The results were checked by eye: all the uses, samples of the other sections, and every case where a warning seemed to contradict the medicine's own use. What was wrong was fixed in the terms or listed in `database/palestine/corrections.csv`. That is not a pharmacist's review. The script can still miss a fact or read one too broadly.

## The Ministry of Health lists

All come from the public pages of the General Administration of Pharmacy, read on 29 December 2026:

- [Registered medicines](https://pharmacy.moh.ps/index/RegisteredProducts/Language/ar): 2,492 human medicines, with maker, country and form.
- [Medicines on the market](https://pharmacy.moh.ps/index/PriceList/Language/ar): 2,745 products, with trade name, scientific name, pack and company. The page is a price list; the prices are left out. For imported products the company is often the agent, not the maker.
- [Essential medicines](https://pharmacy.moh.ps/index/EDL/Language/ar): 720 items.

`database/palestine/merge_products.py` joins the first two by name; 663 register rows matched, and the rest stay separate, so a product can appear twice. `linked_by` says how a product's active ingredient is known: `list` when the ministry names it, `brand` when the other packs of the same brand have it, `name` when the product is named after it. 667 products have none and are found by name only. No terms of reuse were seen on the site, so ask the ministry before using the lists beyond this project.

## Birzeit University's manual

*The Most Commonly Used Drugs at the Primary Health Care Level in Palestine* (Khatib and Daoud, editors, Institute of Community and Public Health, 2003, © Birzeit University): [PDF](https://fada.birzeit.edu/bitstream/20.500.11889/797/1/2003-%20Most%20commony%20used%20drugs.pdf). The book is protected, so the database only records which medicines it covers (`birzeit_manual`).

## Brand names

`company` is filled only when a source names it: 96 of the 159 have one, 40 of them from the ministry's list. `catalogue_term` is what the brand is searched by. The app checks whether the catalogue has a US label with that ingredient. If not, it shows what the formulary says, or names the ingredient and its general group (`GROUPS` in `arabic_terms.py`), and sends the person to a pharmacist. `origin` is `local`, `imported`, or empty when no source says.

## US labels

`data/openfda/04 - Medicines Used in Palestine` has 142 US labels for 49 ingredients that are common here. They are shown for a brand with the same ingredient, and are not the brand's own leaflet.

## Studies and other sources

| Source | Used for | Licence |
| --- | --- | --- |
| Koni et al., SAGE Open 2023, [doi:10.1177/21582440231179762](https://doi.org/10.1177/21582440231179762) | Over-the-counter brands and their companies | CC BY 4.0 |
| Eshtayeh, Draghmeh, Zyoud, BMC Public Health 2019, [doi:10.1186/s12889-019-7379-8](https://doi.org/10.1186/s12889-019-7379-8) | Diabetes brands | CC BY 4.0 |
| Qatmosh et al., BMC Public Health 2017, [doi:10.1186/s12889-017-4782-x](https://doi.org/10.1186/s12889-017-4782-x) | Blood pressure and heart brands | CC BY 4.0 |
| Comparative Analysis of Patient Package Inserts of Local and Imported Anti-Infective Agents in Palestine, [PMC3074310](https://pmc.ncbi.nlm.nih.gov/articles/PMC3074310/) | Anti-infective brands | CC BY-NC 3.0 |
| Zaid, Abu Ghoush, Al-Ramahi, Are'r, PDA J Pharm Sci Technol 2012, 66(1), [PDF](https://staff-old.najah.edu/sites/default/files/PDA%20Jan-Feb%202012%20-%20Zaid%20Paper.pdf) | Brands with their companies | Names cited only |
| Radwany, An-Najah thesis 2021, [repository](https://repository.najah.edu/server/api/core/bitstreams/fa5ef9eb-cd66-48d4-8a68-bad54219bd39/content) | Rosuvastatin brands | Names cited only |
| Anabousi, An-Najah thesis 2013, [PDF](https://staff-old.najah.edu/sites/default/files/Problems_Associated_with_Reconstitution_Administration_and_Storage_of_Antibiotic_Suspensions_for_Pediatrics_in_Nablus_City_Palestine_0.pdf) | Children's antibiotic brands | Names cited only |
| Valsartan study, Ther Clin Risk Manag, [doi:10.2147/TCRM.S110727](https://doi.org/10.2147/TCRM.S110727) | Valzan and Valzan-HCT (read from a search extract, not the full paper) | Names cited only |
| Amoxicillin capsules from Nablus, [PMC12225557](https://pmc.ncbi.nlm.nih.gov/articles/PMC12225557/) | Amoxicillin brands (read from a search extract, not the full paper) | Names cited only |
| [EME System](https://emecenter.co/en/drugs/amoxicillin/), citing the Ministry of Health list | The company that makes Amoxitid | Name cited only |

The studies behind `study_findings` are in `palestine.sources` with their addresses. `read_as` is `extract` for those read only as an abstract or a search extract, not the whole paper: check these against the paper before quoting them.

## Limits

- A pharmacist has not reviewed any of this yet. The pages say so.
- The formulary is from 2013. Advice may have changed since, and some of its medicines may no longer be sold.
- The studies date from about 2006 to 2025. A brand may have changed or left the market since.
- A product on a ministry list is not always in stock.
- The Arabic names, spellings and terms were written for this project, and so were the Arabic summaries of the US labels. A pharmacist has to check them.
- Birzeit Pharmaceutical Company's site does not allow republishing without written consent, so nothing was copied from it.
