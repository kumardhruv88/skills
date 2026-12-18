# Fix Patterns

| Problem (axe rule) | Fix |
|---|---|
| Low contrast (`color-contrast`) | Darken text or lighten background in the **token**, re-check with `contrast.py`. Don't override per element |
| Icon button without a name (`button-name`) | `<button aria-label="Close dialog">` or visually hidden text inside the button |
| Image without alt (`image-alt`) | Meaningful `alt` describing purpose; `alt=""` if decorative |
| Form field without label (`label`) | `<label for="email">Email</label><input id="email">`; placeholders are not labels |
| Missing page language (`html-has-lang`) | `<html lang="en">`; mark other-language passages with `lang` |
| Skipped heading level (`heading-order`) | Use the correct level for the structure; style with CSS, not heading level |
| Non-unique IDs (`duplicate-id-aria`) | Generate unique IDs per component instance |
| Clickable `div` (keyboard) | Replace with `<button>` (actions) or `<a href>` (navigation) |
| Focus outline removed | Use `:focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }` |
| Modal focus escapes | Use native `<dialog>` with `showModal()`, or trap focus and restore it to the trigger on close |
| Link text "click here" (`link-name`) | Describe the destination: "Read the pricing details" |
| Small targets | `min-width/min-height: 24px` (44px is better for touch), or add spacing |
| Animation ignores preferences | `@media (prefers-reduced-motion: reduce) { * { animation: none; transition: none; } }` (scope it sensibly) |
| Colour-only error | Add text + icon; associate with `aria-describedby`; announce with `role="alert"` when appropriate |

## Visually hidden utility

```css
.visually-hidden {
  position: absolute !important; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
}
```
