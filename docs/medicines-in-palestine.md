# Medicines sold in Palestine

`backend/app/data/brands_in_palestine.csv` lists 159 brands named in studies of the Palestinian market, most of them from An-Najah National University. Search and the assistant read it at start, so a new row needs no database change.

| Column | Meaning |
| --- | --- |
| `brand`, `other_spellings`, `brand_ar` | The name in the study, other spellings, and Arabic spellings written for this project |
| `active_ingredient` | The ingredient the study gives |
| `catalogue_term` | The search term for labels of the same ingredient here. Empty when there is none |
| `company` | Only when a source names it |
| `origin` | `local` (made in Palestine), `imported`, or empty when the source does not separate them |
| `source` | Where the row comes from |

75 brands have labels of the same ingredient in the catalogue, and search shows those. For the other 84 the app names the ingredient and its general group (`GROUPS` in `arabic_terms.py`), says it has no label, and sends the person to a pharmacist.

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

- The studies date from about 2008 to 2023. A brand may have changed or left the market since.
- The labels shown are US labels of the same ingredient, not the brand's own leaflet. Strength and form can differ.
- The Arabic spellings and the general groups were written for this project. A pharmacist has to check the whole file.
- Birzeit Pharmaceutical Company's site does not allow republishing without written consent, so nothing was copied from it. The Ministry of Health's register could not be opened when this list was made.
