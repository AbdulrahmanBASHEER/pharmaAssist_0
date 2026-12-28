# Medicines sold in Palestine

Four kinds of data make the app useful for what people here buy.

| Data | Where | What it holds |
| --- | --- | --- |
| Official price list | `backend/app/data/moh_price_list.csv` | 2,745 products (1,020 made here): trade name, scientific name, price, pack, company, date of the last change |
| Essential medicines list | `backend/app/data/moh_essential_medicines.csv` | 720 items: code, medicine, form, group |
| Brand names | `backend/app/data/brands_in_palestine.csv` | 159 brands with Arabic spellings, ingredient, company and source |
| US labels | `data/openfda/04 - Medicines Used in Palestine` | 142 labels for 49 ingredients that are common here |

## The Ministry of Health lists

Both come from the public pages of the General Administration of Pharmacy: the [price list](https://pharmacy.moh.ps/index/PriceList/Language/ar) and the [essential medicines list](https://pharmacy.moh.ps/index/EDL/Language/ar). They were read on 29 December 2026 from the tables on those pages. The pages reported 2,759 and 738 entries and returned 2,745 and 720 rows. Names are kept as the ministry wrote them. The pages print no currency; prices are shown as shekels. For imported products the company is often the agent, not the maker. No terms of reuse were seen, so ask the ministry before using the lists beyond this project. The table of registered products on the same site (14,943 entries) was not copied.

## Brand names

`company` is filled only when a source names it: 96 of the 159 have one, 40 of them from the price list. `catalogue_term` is what the brand is searched by. The app checks whether the catalogue has a label with that ingredient. If not, it names the ingredient and its general group (`GROUPS` in `arabic_terms.py`) and sends the person to a pharmacist. `origin` is `local`, `imported`, or empty when no source says.

## Sources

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
| [EME System](https://emecenter.co/en/drugs/amoxicillin/), citing the Ministry of Health price list | The company that makes Amoxitid | Name cited only |

## Limits

- Prices change. The app shows the date the list was read and asks people to check with the pharmacy.
- The studies date from about 2008 to 2023. A brand may have changed or left the market since.
- The labels shown are US labels of the same ingredient, not the brand's own leaflet. Strength and form can differ.
- The Arabic spellings and the general groups were written for this project. So were the Arabic summaries of the 49 ingredients, from the US labels. A pharmacist has to check all of them.
- Birzeit Pharmaceutical Company's site does not allow republishing without written consent, so nothing was copied from it.
