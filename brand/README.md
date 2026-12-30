# PharmaAssistant brand identity

PharmaAssistant explains medicines from their approved labels, in English and Arabic. The identity is built on that one promise: every answer can be traced to the label it came from. It should feel like a careful pharmacist with a well-organised counter: calm, exact, and never louder than the safety information it shows.

**Tagline:** Every answer from the approved label. / كل إجابة من النشرة المعتمدة.


## Logo (December 2026)

The robot-head logo supplied in December 2026 replaces the earlier stem-and-leaflet mark in the app header, the footer, the loader, the website and both favicons.

- `logo/pharmaassistant-logo-2026-dark-ground.svg` is the file as supplied (#F1F8F7 and #59D7C7), for dark grounds.
- `logo/pharmaassistant-logo-2026-light-ground.svg` swaps those two colours for ink #102B3F and brand teal #008F83, for light grounds. The app does the same switch automatically with the theme.
- `logo/pharmaassistant-icon-2026-*.svg` is the robot head alone; `logo/pharmaassistant-app-icon-2026.svg` puts it on the navy tile used as the favicon.
- In Arabic the header shows the robot head beside the Arabic wordmark, فارما in ink and أسيستنت in teal, echoing the two-tone English wordmark.
- The older mark's files stay in `logo/` for reference only.

The app's look changed at the end of December 2026 (warm browns, orange and green, 3D icons and pharmacy photographs; the tokens are at the top of `frontend/prototype/index.html`). The logo stayed. The colours, type and components below describe the first design, which is kept in `frontend/old/`.

## Brand idea: the leaflet, explained

| | |
| --- | --- |
| Promise | You can check where every answer comes from. |
| Personality | Precise, calm, plain-spoken, careful, bilingual. |
| Not | Clinical and cold, playful, futuristic, alarmist. |
| Signature | The folded corner. It marks text that comes from an approved label, and nothing else. |

The brand avoids the usual medical shorthand (crosses, caduceus, hearts, glowing pills) and anything that looks like a robot. Trust comes from showing sources, not from symbols of medicine.

## Logo

The symbol is a **P** built from two parts:

- **The stem**, a rounded bar, like a capsule seen side-on. It is the steady upright of the P.
- **The leaflet**, the bowl of the P, with its top-right corner folded back: the approved label every answer is drawn from.

The wordmark is set in Instrument Sans Bold, outlined, with tracking tightened by 12 units. Its cap height is 70% of the stem, centred on it. The Arabic name is **فارما أسيستنت**, set in IBM Plex Sans Arabic Bold.

### Versions

| File (Logos group) | Use |
| --- | --- |
| `pharmaassistant-logo-horizontal-*` | Default: app bars, site header, documents |
| `pharmaassistant-logo-stacked-*` | Square spaces: splash screens, social avatars, signage |
| `pharmaassistant-logo-arabic-*` | Arabic pages and materials; the symbol sits on the right |
| `pharmaassistant-logo-bilingual-*` | Printed and shared material for both audiences |
| `pharmaassistant-symbol-*` | Small spaces, avatars, watermarks |

Each comes in four colourways: `color` (ink and teal on light grounds), `reversed` (white and teal-400 on ink), `mono-ink` and `mono-white` (one ink; the fold is cut out). The Arabic and bilingual files keep the Arabic as live text in IBM Plex Sans Arabic: outline it before print.

### Rules

- **Clear space:** three-quarters of the stem's width on every side (drawn into each file).
- **Minimum size:** horizontal logo 120px wide on screen, 25mm in print; symbol 24px. At 16 to 23px use the favicon artwork, which is drawn heavier.
- **Grounds:** `color` on white, `bg` and light photographs; `reversed` on ink-900 or dark photographs; mono versions for one-colour printing, embossing and stamps.
- **Never:** recolour the parts, separate the leaflet from the stem, rotate or mirror the symbol (it stays the same in Arabic), outline it, add shadows or gradients, stretch it, set the wordmark in another font, or put the colour version on teal.

### App icon and favicon

The app icon is the reversed symbol on an ink-900 tile: white stem, teal-400 leaflet, ink fold. Stores get the square file (they mask the corners); the web and mockups use the rounded tile (radius 10.8 of 48). A maskable 512px version keeps the symbol inside the safe zone. The favicon enlarges the symbol inside its tile so it survives 16px.

## Colour

Proportion: about 60% light neutrals (`bg`, `surface`), 30% ink, 10% teal. Teal is for the logo, actions and confirmation; it is never decoration.

**Primary:** Deep Navy `ink-900` #102B3F, Medical Teal `teal-600` #008F83, Action Teal `teal-700` #007A70, Fold Mint `fold-300` #8CD9CB, Soft Mint `mint-100` #DDF5EE.

**Secondary:** Clinic Blue `blue-600` #2B6699 for information and focus, Sky `sky-100` #E3EEF7, and the slate neutrals from `slate-50` #F5F7FA to `slate-700` #3D5366.

**Safety colours** belong to safety information only: amber for caution, red for critical. Never use them for decoration, buttons or branding.

- Use the semantic tokens (`text`, `surface`, `action`…), not the palette, in product UI; they switch with the theme.
- `brand-teal` is 3.99:1 on white: logo, icons and type 24px and larger only. Text and buttons use `action` (5.2:1).
- Every text pair in both themes meets WCAG AA (4.5:1); control borders and focus rings meet 3:1.

## Typography

| Role | Typeface | Why |
| --- | --- | --- |
| Latin display and text | **Instrument Sans** (400–700) | A crisp, slightly narrow grotesque: exact without feeling clinical |
| Arabic | **IBM Plex Sans Arabic** (400–700) | Clear, modern Arabic built for interfaces; its weights match Instrument Sans |
| Identifiers | **IBM Plex Mono** (400–500) | NDC, RxCUI and label versions only |

All three are free (SIL Open Font License) and load from Google Fonts.

- Arabic text runs one size step larger than Latin (17px for 16px body) with about 1.3 times the line height, so both read at the same size side by side.
- Headings are sentence case. No all-caps labels and no letter-spaced eyebrows.
- Doses, strengths and codes keep Western digits in both languages, as the labels print them, so a number reads the same on the screen and on the pack.
- Weights: 400 for text, 600 for headings and labels. 700 is reserved for the wordmark and Arabic headings.

## The fold

The folded corner is the identity's one recurring shape in the interface. It appears on things that come straight from an approved label: source chips and label excerpts (`pa-fold`, 10–12px, `brand-fold`). An AI-written summary, a pharmacy offer or a user's note never carries it. In Arabic it moves to the top-left corner.

## Iconography

24 custom icons (Icons group) drawn on a 24px grid with a 1.75 stroke, round caps and joins, and softly rounded corners. Icons for label content (leaflet, assistant) share the logo's folded corner; the dose icon carries graduation lines.

- Use them at 20px in UI and 16px in chips; they take `currentColor`.
- Safety icons always come with words. Caution uses the triangle, critical uses the octagon, so the two differ in shape as well as colour.
- No emoji, no filled illustration-style icons, no medical clichés.
- Four more interface icons join the set for the app: safety check (a shield with a check), gear, success check and error cross.

### Icon motion

Each icon has one gesture, tied to what it means, and none of them loops on its own:

| Icon | Moves when |
|---|---|
| Search | the glass moves only while a search runs |
| Medication (capsule) | it turns when its result row is pointed at |
| Alternatives | the two arrows trade places on hover |
| Warning | one attention beat on arrival; the warning text never moves |
| Notification | the bell swings once when something new is there |
| Favourite | the bookmark fills and pops when a medicine is saved |
| Safety check | the check draws once a label check has passed |
| Gear | it turns a quarter while its section is in use |
| Success, error | drawn in the toast |
| Loading | the symbol's fold turns while a page loads |

## Page illustrations

Four robot illustrations give the main pages their own character inside one identity. They are inline SVG, so their parts (head, eyes, arms, sign, magnifier, dots) animate on their own.

| Page | Robot | Gesture |
|---|---|---|
| Dashboard | waving, beside the greeting | waves twice on arrival, again on hover |
| Assistant | thinking, with a speech bubble | blinks, tilts its head, the dots bounce; the same dots are the typing indicator |
| Medicine search | holding a magnifier | sweeps once on arrival, and keeps sweeping only while a search runs |
| Alternatives | holding a caution sign, beside the pharmacist-approval band | the sign nudges twice towards the warning |
| Home | presenting a medicine box whose leaflet carries the fold, on a flat leaflet panel with a top rule and folded corner | rises in on arrival, floats gently, blinks and lifts the box once; floating and blinking pause while the search field is focused or the hero is scrolled away |

Props face the content: robots on the right of a page are mirrored, and in Arabic the mirroring swaps.

The Home search is one field that says where Enter goes: a medicine name opens Search, a question (a question mark, a question word, alternatives, or four words or more) opens the Assistant, and the button's label and icon change to match. The glass peeks when the field is focused and moves while you type. Suggestions carry the icon of where they lead: a capsule for a medicine record, the speech leaf for the assistant. Under reduced motion they stand still. The robots are the client's own art, so they keep their gradients and the assistant's violet bubble; the rest of the interface stays flat.

## Layout and components

- Spacing on a 4px base: `space-1` 4 to `space-16` 64. Cards use `space-5` padding, `space-4` on phones.
- Radii: `radius-s` 6 for controls, `radius-m` 10 for cards and alerts, `radius-l` 14 for panels and dialogs, `radius-pill` for pills, the stem's shape. Tabs and the main navigation use an underline, not a pill.
- Borders before shadows: cards sit on a `line` border; `shadow-pop` is only for menus and dialogs.
- Touch targets are at least 44px (`touch-min`).
- Components: Logo, Button, TextField, SearchField, Chip, SafetyAlert, SourceChip, LabelExcerpt, AnswerCard, ResultRow, OfferRow, Tabs, Switch, AppBar. Each has a live preview and its own guidelines.

## Light and dark

Both themes use the same token names. Dark grounds are deep ink (`bg` #0A1C29), never pure black. Teal brightens to teal-400 for contrast; safety colours keep their meaning with lighter text on deep tinted grounds. In dark mode the logo's stem and wordmark turn light and the fold shows the ground.

## Voice

Plain words, short sentences, the label's own wording when it matters.

- Say where it comes from: "The Advil label says…", not "Studies show…".
- Say what to do next: "Ask your pharmacist before taking them together."
- Never a personal dose, a diagnosis, or "safe" without the label saying so. "Nothing found in the labels" is not "safe together".
- Buttons are a verb and an object: "Save medicine", "Check interactions".
- No hype, no exclamation marks, no medical jargon without a plain explanation.

| Instead of | Write |
| --- | --- |
| AI-powered smart medication insights! | Answers from the approved label, with sources. |
| You can safely take both. | Neither label mentions the other medicine. That does not prove they are safe together. |
| Error 400 | This reset link was already used. Ask for a new one. |

## Accessibility

- AA contrast in both themes (see Colour); colour is never the only signal.
- Visible 2px `focus` ring, offset 2px, on everything interactive.
- Right-to-left: the layout, arrows, the search icon and the fold mirror; the logo symbol, numbers and medicine names do not.
- Motion is short (150ms hovers, 220ms states) and every animation stops under reduced motion, leaving its end state visible.
- The prototype loads Framer Motion 11.18.2 from jsDelivr as an optional layer. When it loads, it drives page transitions, the sliding underline under the navigation and tabs, the label accordion, toasts and the search-result reveal, and it follows the reduced-motion setting. If the script is blocked or offline, the same moments fall back to the CSS layer.
- Every control is at least 44px tall, and every control (buttons, fields, suggestion and profile buttons) uses the 6px corner. Pill shapes are only for status labels, which can't be clicked.
- Icons replace text symbols: a plus for new items, chevrons for collapse and expand, a cross for delete.

## Applications

The brand canvas shows the identity at work: the web app and site in both themes, mobile screens in English and Arabic, social posts, a business card, a letterhead and a slide title. Use them as the reference for new material.

## Files

| Path | What it holds |
| --- | --- |
| `logo/` | Every logo version as SVG: `symbol`, `horizontal`, `stacked`, `arabic` and `bilingual`, each in `color`, `reversed`, `mono-ink` and `mono-white` |
| `app-icon/` | The app icon as square, rounded and maskable SVG, and PNG at 1024, 512 and 192 |
| `favicon/` | `favicon.svg`, `favicon.ico`, PNG at 16, 32 and 48, and `apple-touch-icon.png` (180) |
| `icons/` | The 24 interface icons as SVG (24px grid, 1.75 stroke, `currentColor`) |
| `tokens.json` | Every token: colours for light and dark, the type scale, spacing, radii, shadows and sizes |
| `tokens.css` | The same tokens as CSS custom properties: light on `:root`, dark on `[data-theme=dark]` |
| `components.css` | The interface components (buttons, fields, chips, safety alerts, source chips with the fold, answer cards, rows, tabs, switch, app bar). Load it after `tokens.css` |

The SVGs open in Figma, Illustrator or Sketch as editable vectors; import `tokens.json` into a Figma variables plugin to get the colour and type variables. The Arabic and bilingual logos keep the Arabic name as live text in IBM Plex Sans Arabic: outline it before print.

## Where the identity is used

- `frontend/website/`: the landing page (logo, favicon, Instrument Sans and IBM Plex Sans Arabic, the palette and the icon set).
- `frontend/prototype/`: the app prototype (tokens for both themes, the logo, the fold on label sources). Since December 2026 it follows Visual Concept 02: dark navy by default with mint highlights, a light mode that maps every concept colour through `light-dark()`, a centred sign-in card, and a dashboard with summary cards and panels. The theme switch sits in the Assistant's chat header.
- `design/brand-canvas/`: the brand canvas source: the symbol and its construction, logo versions and rules, app icon, colour, type, icons, the interface in both themes, phone screens in English and Arabic, the website, social posts, a business card, a letterhead and a slide title.
