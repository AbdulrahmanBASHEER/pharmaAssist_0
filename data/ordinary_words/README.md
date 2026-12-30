# Ordinary words

`ar.txt` and `en.txt` hold common words that look or sound like the name of a medicine here. The name matching (`backend/app/services/names.py`, `palestine.py`, and the demo in `frontend/prototype`) reads one of them as a medicine only when it is written exactly like its name.

They were found by running the 50,000 most common Arabic words and 12,000 most common English words through the matching on 31 December 2026, and keeping those it took for a medicine. The word lists come from [wordfreq](https://github.com/rspeer/wordfreq) by Robyn Speer, whose data is under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), so these two lists are under the same licence.

When a new medicine makes an ordinary word match by mistake, add the word here and run `database/palestine/build_demo.py`.
