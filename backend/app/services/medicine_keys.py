"""One key for a medicine's active ingredients, whatever a list calls them.

`Amoxycillin 500 mg + Clavulanic acid 125 mg` on a Palestinian list, `amoxicillin and clavulanic acid` in
the national formulary and `Amoxicillin and Clavulanate Potassium` on a US label all give
`amoxicillin+clavulanate`. The key joins the lists, the formulary and the labels in the database."""

import re
from functools import lru_cache

# Another spelling, or the international name -> the name the US labels use
SAME = {
    "paracetamol": "acetaminophen", "paracetmol": "acetaminophen", "acetylsalicylic": "aspirin", "acetyl salicylic": "aspirin", "amoxycillin": "amoxicillin",
    "clavulanic": "clavulanate", "cefalexin": "cephalexin", "cefazoline": "cefazolin", "glibenclamide": "glyburide", "frusemide": "furosemide",
    "salbutamol": "albuterol", "thyroxin": "levothyroxine", "thyroxine": "levothyroxine", "ibuprufen": "ibuprofen", "ezomeprazole": "esomeprazole",
    "rosuvastatine": "rosuvastatin", "metformine": "metformin", "sulphamethoxazole": "sulfamethoxazole", "chlorphenamine": "chlorpheniramine",
    "guaiphenesin": "guaifenesin", "aciclovir": "acyclovir", "ciclosporin": "cyclosporine", "cyclosporin": "cyclosporine", "rifampicin": "rifampin",
    "adrenaline": "epinephrine", "clomiphene": "clomifene", "clomifen": "clomifene", "hyoscine n butylbromide": "hyoscine butylbromide",
    "hyoscine n butyl": "hyoscine butylbromide", "mesalamine": "mesalazine", "aminosalicylic": "mesalazine", "povidone lodine": "povidone iodine", "povidone": "povidone iodine",
    "dextrose": "glucose", "lignocaine": "lidocaine", "sulphadiazine": "sulfadiazine", "erythropiotin": "erythropoietin",
    "isotretinion": "isotretinoin", "dypirone": "dipyrone", "metamizole": "dipyrone", "nitroglycerin": "glyceryl trinitrate",
    "nitroglycerine": "glyceryl trinitrate", "benzhexol": "trihexyphenidyl", "norfloxacine": "norfloxacin", "valproic": "valproate",
    "sodium valproate": "valproate", "divalproex": "valproate", "isophane insulin": "insulin isophane", "xylomethazoline": "xylometazoline",
    "phenytoin sodium": "phenytoin", "northisterone": "norethisterone", "norethindrone": "norethisterone", "glycerin": "glycerol",
}
# Misspellings found in the ministry's own lists, each checked by hand
SAME |= dict(pair.split("=") for pair in """
abiratirone=abiraterone acetazolamid=acetazolamide acyclover=acyclovir albendazol=albendazole aluminum=aluminium amoxicilin=amoxicillin
atropin=atropine benzidamine=benzydamine benzocain=benzocaine benzydamin=benzydamine betahistin=betahistine bisacodyle=bisacodyl bortizomib=bortezomib
cabergolline=cabergoline caffiene=caffeine calcipotiol=calcipotriol capecetabine=capecitabine capecitabin=capecitabine cefuroxim=cefuroxime
chlorohexidin=chlorhexidine chlorohexidine=chlorhexidine chlorpheniramin=chlorpheniramine cisplatinum=cisplatin clindamycine=clindamycin
clobetazole=clobetasol clotrimazol=clotrimazole codiene=codeine colbetasole=clobetasol colecalciferol=cholecalciferol dapaglifozin=dapagliflozin
defersirox=deferasirox desloratidine=desloratadine dexamethazone=dexamethasone dicolfenac=diclofenac dimethendene=dimethindene
dimetindene=dimethindene diphenylhydramine=diphenhydramine dipyron=dipyrone ethinylesradiol=ethinylestradiol fludarabin=fludarabine
gentamicine=gentamicin gentamycine=gentamicin goseraline=goserelin guaifenasine=guaifenesin hydrochlorothizide=hydrochlorothiazide
hydrochlorthiazide=hydrochlorothiazide hydrocotison=hydrocortisone butlbromide=butylbromide hypochlorothiazied=hydrochlorothiazide ibupofen=ibuprofen
influanza=influenza lidocain=lidocaine loratidine=loratadine metoclopramid=metoclopramide montileukast=montelukast moontelukast=montelukast
mupirocine=mupirocin neomycine=neomycin neomyvin=neomycin papaverin=papaverine phenylephrene=phenylephrine phenylphrine=phenylephrine
polymixin=polymyxin pregabaline=pregabalin progesteron=progesterone thiocil=thiouracil pseudorphedrine=pseudoephedrine psudoephedrine=pseudoephedrine
pseudoephedrene=pseudoephedrine sildenafile=sildenafil sildinafil=sildenafil sitagliptine=sitagliptin tecloplanin=teicoplanin
tetrahydrazoline=tetrahydrozoline tetrahydrozolone=tetrahydrozoline tetrahydrzoline=tetrahydrozoline valporate=valproate vancomycine=vancomycin
vincristin=vincristine vinorelbin=vinorelbine warfarine=warfarin zoledronc=zoledronic sulphamethoxasole=sulfamethoxazole
sulfamethoxasole=sulfamethoxazole
""".split())
SAME |= {"fusidate": "fusidic acid", "metamizol": "dipyrone", "glycerine": "glycerol", "chloramphnicol": "chloramphenicol", "menotropin": "menotrophin",
         "updacitinib": "upadacitinib", "cyanocopolamin": "cyanocobolamin", "polythylene": "polyethylene", "diclofenacdiethylamine": "diclofenac", "methyl dopa": "methyldopa", "propyl thiouracil": "propylthiouracil", "benzoyl proxide": "benzoyl peroxide", "benzyl peroxide": "benzoyl peroxide",
         "bismuth sub salicylate": "bismuth subsalicylate", "polyhydroxy ethyl starch": "hydroxyethyl starch", "mycophenolate mofetil": "mycophenolate"}
_SALTS = re.compile(
    r"\b(hydrochloride|hydrochlorid|hydrochlor|hcl|hydrobromide|sodium|sod|potassium|calcium|magnesium|maleate|besylate|besilate|fumarate|tartrate|"
    r"bitartrate|succinate|phosphate|sulphate|sulfate|citrate|mesylate|mesilate|acetate|axetil|proxetil|cilexetil|medoxomil|bisulfate|bisulphate|hydrogen|"
    r"trihydrate|tri|dihydrate|monohydrate|hemihydrate|anhydrous|hydrate|base|acid|hyclate|dihydrochloride|tromethamine|disodium|nitrate|carbonate|bromide|chloride|"
    r"dipropionate|propionate|valerate|furoate|besilat|pivoxil|gluconate|lactate|decanoate|palmitate|enanthate|tosylate|oxalate|malate|"
    r"trometamol|embonate|diethylamine|scalp|app|application|nasal|mouthwash|mint|lozenges?|equivalent|equiv|eq|to|as|of|in|the|each|contains?|containing|with|and|for|or|per|from|"
    r"tablets?|tabs?|caps?|capsules?|caplets?|syrup|suspension|susp|gel|cream|ointment|oint|injection|inj|ampoules?|amps?|vials?|film|coated|"
    r"drops?|spray|lotion|powder|sachets?|suppositor(?:y|ies)|supp|patch|human|recombinant|micronized|extended|release|modified|"
    r"mg|mcg|gm?|kg|ml|iu|units?|mmol|meq|mu|miu|usp|bp|ph|eur|x|f|c|es|sr|xr|xl|er|la|retard|forte|resp|sol|solution|oral)\b")
_WHOLE = ("sodium chloride", "potassium chloride", "calcium gluconate", "calcium carbonate", "sodium bicarbonate", "magnesium hydroxide", "magnesium sulfate", "zinc acetate",
          "isosorbide mononitrate", "isosorbide dinitrate", "folic acid", "fusidic acid", "tranexamic acid", "nalidixic acid", "hyoscine butylbromide",
          "povidone iodine", "benzoyl peroxide", "silver sulfadiazine", "sodium nitroprusside", "glyceryl trinitrate")


@lru_cache
def _known() -> tuple[tuple[str, re.Pattern], ...]:
    from .arabic_leaflets import LEAFLETS
    names = {k for k in LEAFLETS if " topical" not in k} | set(_WHOLE)
    return tuple((k, re.compile(rf"\b{re.escape(k)}\b")) for k in sorted(names, key=len, reverse=True))


@lru_cache
def _spellings() -> tuple[tuple[re.Pattern, str], ...]:
    return tuple((re.compile(rf"\b{re.escape(k)}\b"), v) for k, v in sorted(SAME.items(), key=lambda kv: -len(kv[0])))


@lru_cache(maxsize=20000)
def names_in(text: str) -> tuple[str, ...]:
    """The active ingredients a scientific name lists, salts and strengths left out."""
    low = re.sub(r"[‐-–\-_]+", " ", text.lower())
    low = re.sub(r"\([^)]*\)", " ", low)
    low = re.sub(r"(\d) ?(mg|ml|mcg|gm?|iu|%)(?=[a-z]{3})|/tablet(?=[a-z]{4})", " + ", low)          # "200 mg/5mlTrimethoprim"
    low = " " + re.sub(r"\s+", " ", low).replace("sulphate", "sulfate").replace("sulpha", "sulfa") + " "
    low = re.sub(r"(?<=[a-z]{4})(?=\d)", " ", low)
    for pattern, name in _spellings():
        low = pattern.sub(f" {name} ", low)
    low = re.sub(r"\biodine\s+iodine\b", "iodine", re.sub(r"\s+", " ", low))
    found = []
    for name, pattern in _known():
        if pattern.search(low):
            found.append(name)
            low = pattern.sub(" + ", low)
    for part in re.split(r"[+&,/;:]|\band\b", re.sub(r"\d+(\.\d+)?", " ", low)):
        words = [w for w in re.findall(r"[a-z][a-z']+", _SALTS.sub(" ", part)) if len(w) >= 3]
        if words:
            found.append(" ".join(words))
    return tuple(sorted(set(found)))


def key_of(text: str | None) -> str | None:
    return "+".join(names_in(text)) or None if text else None


def key_for_label(keys: list[str]) -> str | None:
    """The key for a US label, from the ingredient names `arabic_leaflets.ingredients` reads on it."""
    return "+".join(sorted({k.replace(" topical", "") for k in keys})) or None
