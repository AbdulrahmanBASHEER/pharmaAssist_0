# Medicines in Palestine

The database has a part of its own, the schema `palestine`, for what Palestinian sources publish about medicines. Every fact keeps its source. No price and no dose is stored.

| Table | Rows | What it holds | From |
| --- | ---: | --- | --- |
| `ingredients` | 360 | Medicines with their English and Arabic names, whether they are on the essential list, and whether Birzeit University's manual covers them | National formulary |
| `formulary_entries` | 386 | One row for each entry in the formulary: chapter, page, pregnancy letter, breastfeeding, storage | National formulary |
| `formulary_facts` | 8,723 | Uses, who should not take it, cautions, side effects and interactions | National formulary |
| `formulary_forms` | 504 | Pack forms on the formulary's list | National formulary |
| `products` | 3,545 | Trade names with active ingredient, maker, country, form, pack, uses and the end of the registration; 1,253 are made in Palestine | Ministry of Health |
| `notices` | 196 | Recalls with their batch numbers, safety letters, falsified medicines, and unregistered products the ministry warned about | Ministry of Health |
| `controlled` | 33 | Narcotic and controlled medicines, given only with the unified prescription | Ministry of Health |
| `us_labels`, `us_label_facts` | 436, 8,029 | Uses and safety facts of ingredients that neither the formulary nor a local leaflet covers | US labels (openFDA) |
| `leaflets` | 158 | Leaflets companies publish for their own medicines, with their addresses | Beit Jala, Pharmacare |
| `leaflet_facts` | 4,161 | Uses, who should not take it, cautions, side effects and interactions | The leaflets |
| `ingredient_names` | 531 | Arabic names of ingredients the formulary does not have | Written for this project |
| `essential_medicines` | 720 | The essential medicines list | Ministry of Health |
| `brands` | 159 | Brands with Arabic spellings and their source | University studies |
| `study_findings` | 20 | What Palestinian studies found, in one sentence each | University studies |
| `sources`, `terms` | 25, 405 | Every source with its address, and every term in English and Arabic | |

The view `palestine.medicine_information` joins the facts into readable rows:

```sql
SELECT kind, information, information_ar, formulary_page
FROM palestine.medicine_information WHERE medicine = 'warfarin';
```

`palestine.leaflet_information` does the same for the leaflets, and `palestine.product_notices` puts each notice next to the products it may concern. The files are in `data/palestine` and `data/israel`, and the tables are made by `008_palestine.sql`, `009_leaflets.sql`, `010_notices.sql` and `011_israel.sql` in `database/migrations`. The app loads the files when it starts if they changed. By hand: `python -m app.cli load-palestine`.

## The national formulary

*Palestinian National Formulary* (دليل الأدوية الوطني الفلسطيني), Ministry of Health with An-Najah National University, 2013, 738 pages: [PDF on the ministry's site](https://pharmacy.moh.ps/Content/PDF/VInzIA6ItPgYKz9i2BjRtvLv_sC4Tn7Bxg572BtRfmmOJm7lC.pdf). Its preface says it builds on US and British references, so its text is not copied here and the PDF is not in this repository.

`database/palestine/extract_formulary.py` reads the book and compares each sentence with a list of terms (`data/palestine/terms.csv`). It keeps the term, the section and the page. So the database says "Side effects of warfarin: bleeding, hair loss (page 342)" and a pharmacist can open that page to check. Sentences about overdose are left out of the side effects, and sentences such as "not recommended for" out of the uses.

The results were checked by eye: all the uses, samples of the other sections, and every case where a warning seemed to contradict the medicine's own use. What was wrong was fixed in the terms or listed in `database/palestine/corrections.csv`. That is not a pharmacist's review. The script can still miss a fact or read one too broadly.

## The companies' own leaflets

Two companies here put leaflets on their sites, most of them in Arabic and English:

- [Beit Jala Pharmaceutical Company](https://beitjalapharma.com): 156 PDFs on its product pages. Some are the same leaflet at two addresses, so 145 are listed.
- [Pharmacare](http://www.pharmacare-ltd.net): 13. Its product lists were empty when they were read, so there may be more. Two of the 13 are leaflets of other companies' medicines, Purlex (Hikma) and NovoMix (Novo Nordisk).

The leaflets belong to the companies. The database has their addresses and the facts, not their text, and the app links to the PDF. `database/palestine/extract_leaflets.py` reads their text with the same terms as the formulary. Names, ingredients and what the script read wrongly are in `database/palestine/leaflets_checked.csv`. All the uses and "do not take" facts were compared with the leaflets by eye, and samples of the rest. No doses are read.

No leaflets that could be used were found for Birzeit, Jerusalem Pharmaceuticals (Jepharm) or Sama. The original leaflets of imported medicines are not here either.

What the app shows for a medicine comes from the first of these that has it: the formulary, then the leaflets, then the US label of the same ingredient, then the uses in the ministry's register. The page says which one (`basis` in the API).

## The Ministry of Health lists

All come from the public pages of the General Administration of Pharmacy, read on 29 December 2026:

- [Registered medicines](https://pharmacy.moh.ps/index/RegisteredProducts/Language/ar): 2,492 human medicines, with maker, country and form. Each has a page with its composition, use and registration dates; the uses are matched with the terms, and what was wrong is in `database/palestine/product_corrections.csv`.
- [Medicines on the market](https://pharmacy.moh.ps/index/PriceList/Language/ar): 2,745 products, with trade name, scientific name, pack and company. The page is a price list; the prices are left out. For imported products the company is often the agent, not the maker.
- [Essential medicines](https://pharmacy.moh.ps/index/EDL/Language/ar): 720 items.

`database/palestine/merge_products.py` joins the first two by name; 663 register rows matched. `linked_by` says how a product's active ingredient is known: `register` or `list` when the ministry names it, `brand` when the other packs of the same brand have it, `name` when the product is named after it. No terms of reuse were seen on the site, so ask the ministry before using the lists beyond this project.

`database/palestine/join_products.py` then goes over the result once more:

- It corrects ingredients that were misread because of spelling mistakes or extra words in the ministry's text ("Ibuprufen", "Iopromide 623mg equiv. to 300mg iodine"). The corrections were written by hand in `key_corrections.csv` and `product_ingredients.csv`. 8 products are left without an ingredient, instead of 104.
- It makes one row of a product that is in the register and on the list, when the brand, ingredients, form, strength and words such as "plus" or "forte" agree. 1,029 rows were joined this way. 800 products are only in the register and 913 only on the list, so a few may still appear twice.

`check_forms.py` runs after it. For 49 products the list gives a form that the product's own name contradicts (a nasal spray under syrups, a syrup under tablets), and there the name decides.

## Products on the Israeli list

Many medicines in pharmacies and hospitals here come from Israeli companies or through Israeli importers. 471 of the products above do. `data/israel` adds the rest of what the Israeli Ministry of Health lists as prescription medicines, so that a name on a box is recognised. The app marks these products and says that they are not on the lists of the Palestinian ministry.

- **Names and holders.** `price_list.csv` has the 2,604 packs of the ministry's list of 1 January 2026, as printed. The prices were not kept.
- **Active ingredients.** The list has none. `brand_ingredients.csv` gives them for each trade name, and `confirmed_by` says where each came from: `us-label`, `ema`, `wikipedia`, `pubchem`, `leaflet` (the product's own Israeli leaflet, or a drug guide that quotes it), `palestinian-list`, or `name` when the product is named after its ingredient.
- **What is not confirmed is not shown.** 70 names have no source yet. For those the app names the product, says that its ingredient must be read on the box, and gives no advice. This matters: of 14 unconfirmed guesses that were first checked, 3 were wrong. To add one, fill `confirmed_by` and run `database/israel/build_products.py`.
- **Result.** 2,550 products (one for each name, strength and form), 2,450 with a confirmed ingredient. 1,291 of them have a trade name that the Palestinian lists do not have, and the app loads only these.
- **Limits.** Products sold without a prescription are only here if a Palestinian list has them. The drug registry of the Israeli ministry has every product with its leaflet, but its site does not serve automated readers, so it was not used.

## Recalls and warnings

The ministry's pharmacy department publishes its letters on [its site](https://pharmacy.moh.ps/), in the parts for recalls, warnings, circulars and medicines. They were read on 30 December 2026; the newest was of 20 May 2025. The letters are scans, so they were read by eye. `database/palestine/notices_checked.txt` has the medicine, the batch numbers and the date of each, and the app links to the letter. `build_notices.py` joins them to the products by trade name and ingredient.

| Kind | Rows | Meaning |
| --- | ---: | --- |
| `recall` | 96 | Taken off the market, whole or by batch (from 2017 on) |
| `safety` | 71 | A safety letter to health workers |
| `unsafe` | 19 | A product sold as a slimming aid and the like that is not a registered medicine |
| `fake` | 10 | A falsified medicine, from WHO alerts the ministry passed on |

A recall counts as current for four years and a safety letter for three; older ones are shown closed, under "Older letters". Letters about veterinary products, cosmetics and office matters are left out. If a letter names no batch number, the app says that the numbers are in the letter.

## Controlled medicines

The list of 33 is on the ministry's page of [dangerous medicines](https://pharmacy.moh.ps/index/DangerousProducts), with its tables of March 2026. The rule the app quotes (the unified prescription, within five days of its date) is from the ministry's [instructions of 22 May 2024](https://pharmacy.moh.ps/Content/Laws/EfCRNSynhjjNcVjYxJZHA46p_YWr2dkUPESFBz7iroZLgnTEf.pdf).

## Facts from US labels

For 436 ingredients sold here or on the Israeli list that no Palestinian source covers, `extract_us_labels.py` reads the US labels in `data/openfda` with the same terms. That adds safety facts for about 1,560 products. When an ingredient has several labels, a fact is kept if at least half of them have it. All the uses, "do not take" facts and cautions were read by hand, and what was wrong is in `us_corrections.csv`. For the 201 ingredients added on 31 December 2026, the uses and "do not take" facts were read by hand, and only the rare cautions and side effects. A label that is for another form or use is left out (`drop`). The app says that the facts are from the US label of the same ingredient and links to it. The product here can have other strengths and advice.

## Birzeit University's manual

*The Most Commonly Used Drugs at the Primary Health Care Level in Palestine* (Khatib and Daoud, editors, Institute of Community and Public Health, 2003, © Birzeit University): [PDF](https://fada.birzeit.edu/bitstream/20.500.11889/797/1/2003-%20Most%20commony%20used%20drugs.pdf). The book is protected, so the database only records which medicines it covers (`birzeit_manual`).

## Brand names

`company` is filled only when a source names it: 96 of the 159 have one, 40 of them from the ministry's list. `catalogue_term` is what the brand is searched by. The app checks whether the catalogue has a US label with that ingredient. If not, it shows what the formulary says, or names the ingredient and its general group (`GROUPS` in `arabic_terms.py`), and sends the person to a pharmacist. `origin` is `local`, `imported`, or empty when no source says.

## US labels

`data/openfda/04 - Medicines Used in Palestine` has 142 US labels for 49 ingredients that are common here. Folders 05 and 06 have one label for each of 479 more ingredients, everything on the ministry's lists, in the formulary or in the leaflets that openFDA has a label for. Folder 07 has 242 more, for medicines on the Israeli list. They are shown for a brand with the same ingredient, and are not the brand's own leaflet.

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
- A product on a ministry list is not always in stock, and the register still shows some whose registration has ended (`registered_until`).
- There may be ministry letters newer than May 2025 that were not on the pages read. Check a recall with the pharmacist or the ministry.
- About 520 products have no safety facts here, only their uses or their ingredients. Most are combinations, and the app offers each ingredient by itself.
- A leaflet covers one company's product. Another brand of the same medicine can have other strengths and advice.
- Some leaflets are several years old. Few print their date.
- The Arabic names, spellings and terms were written for this project, and so were the Arabic summaries of the US labels. A pharmacist has to check them.
- Birzeit Pharmaceutical Company's site does not allow republishing without written consent, so nothing was copied from it.

## The public demo

`python database/palestine/build_demo.py` writes `frontend/prototype/k/psdb.json`: all products, facts, notices and names, with the rules the assistant reads questions by. The public page has no server and works from that file. Run it after any change in `data/palestine`, `data/ordinary_words` or those rules, and raise the number after `k/psdb.json?` in `index.html` so browsers fetch it again.
