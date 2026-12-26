# Design

How the interface looks and where each decision lives in the code. Values are
CSS variables in `frontend/src/app.css`; pages use the names, not raw values.

## Direction

The site is about people, so names, faces and testimony come first and the
interface stays quiet around them.

## Colour

| Role | Variable | Value |
|---|---|---|
| Actions, links, top header | `--color-primary` | `#25646a` |
| Team header, footer, portrait tiles | `--color-primary-deep` | `#123a3e` |
| Page background | `--color-bg` | `#f4f7f6` |
| Fields, tables, dialogs | `--color-bg-white` | white |
| Case status | `--status-*` | one per status |

Status is always a coloured dot plus the word, never colour alone. Text
contrast is at least 4.5:1.

## Type

PT Sans for text. PT Serif for headings, names and testimony. Body text is
17px or larger where people read, and nothing is under 15px. No uppercase
labels, no letter spacing.

## Shape and spacing

4px corners. Lists are separated by a rule (`.ruled-list`), not boxed. No
shadows except dialogs and toasts. Controls are at least 44px tall.

## Shared pieces

Use these before writing CSS in a page:

- Buttons: `.btn`, `.btn-secondary`, `.btn-danger`, `.row-action`
- Lists: `.ruled-list`, `.record`, `.facts`, `.data-table`, `.cases-grid`
- Page tops: `.page-header`, `.form-header`, `.back-link`, `.section-head`
- Forms: `.form-layout` with `FormOutline`, `.form-section`, `.form-grid`,
  `.field`, `.check-row`, `.chip`, `.picker`
- Private fields: `.private-mark` (a lock and the word "private")
- Messages: `.notice`, `.notice-warning`, `.notice-error`, `.notice-success`,
  `ErrorCard`, `Banner`, `LoginRequired`
- People: `.portrait` shows the name as the picture when there is no photo

Motion goes through `$lib/motion`, and every animated component respects
`prefers-reduced-motion`.
