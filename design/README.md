# PharmaAssist design

## Brand canvas

`brand-canvas/` holds the source of the brand identity canvas: 19 artboards on three pages (identity, product, applications). The identity itself, with its guidelines and every asset, is in [`brand/`](../brand/README.md). Where the product canvas below differs from it (logo, type, palette values), the brand identity wins.

Live canvas: https://claude.ai/artifact/EL927iug97bHGxnFChLJVz
Design system: https://claude.ai/artifact/2JKj9XhAfpReier63A8jHS

## Product canvas

`canvas/` holds the source of the product design canvas: one `.dc.html` file per screen, plus `canvas.json`, which places the screens on the canvas.

These files run inside the Claude Design canvas, which supplies their runtime (`support.js`). Opened directly in a browser they will not render. The live canvas is here:

https://claude.ai/artifact/VVHuTb1FNs8fPceu7Bn2Fi

## Screens

| Group | Files |
| --- | --- |
| Overview and design system | `Overview`, `Brand`, `Foundations`, `Components` |
| Public experience | `Main` (landing page), `Workspace`, `WorkspaceDark`, `Search`, `Details`, `Alternatives` |
| Accounts | `Dashboard`, `Auth`, `Settings` |
| Mobile and tablet | `MobileHome`, `MobileChat`, `MobileDetails`, `MobileArabic`, `Tablet` |
| Future concepts | `Future` |

## Design tokens

| Token | Value | Use |
| --- | --- | --- |
| Deep Navy | `#102B3F` | Text, dark surfaces |
| Medical Teal | `#008F83` | Icons, charts, large type |
| Teal 700 | `#007A70` | Text links and buttons (passes 4.5:1 on white) |
| Soft Mint | `#DDF5EE` | Surfaces, success states |
| Cloud White | `#F5F7FA` | Page background |
| Warning Amber | `#F59E0B` | Caution states (text on amber uses `#92400E`) |
| Critical Red | `#DC2626` | Critical warnings |

Type: Inter for English, IBM Plex Sans Arabic for Arabic. Spacing on an 8-point scale; 12-column desktop grid at 1440 px, 8 columns at 768 px, 4 columns at 390 px.

Pharmacist and admin screens are left out for now and will be added later.
