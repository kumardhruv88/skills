# Direction Library

Starting points, not templates. Pick one, adapt it to the brief, and commit to it. All fonts listed are free
(Google Fonts / open licences).

| Direction | Feels | Type | Colour | Layout | Motion | Good for |
|---|---|---|---|---|---|---|
| **Editorial** | Considered, literate | Serif display (Fraunces, Playfair Display) + clean sans body (Source Sans 3) | Off-white paper, near-black ink, one deep accent | Strong columns, large headlines, pull quotes, generous margins | Minimal fades | Content, studios, non-profits |
| **Swiss / International** | Precise, confident | Grotesk (Inter Tight, Archivo) with tight tracking at display sizes | White, black, one primary (red/blue) | Strict grid, flush-left, big numbers | Snappy, short | Tech, events, data |
| **Brutalist** | Raw, bold, honest | Mono or heavy grotesk (Space Grotesk, JetBrains Mono) | High contrast, flat colour blocks | Visible borders, hard edges, no radius | Instant, no easing | Dev tools, indie, art |
| **Warm local** | Friendly, human | Rounded sans (Nunito, DM Sans) + a characterful display | Warm neutrals + an energetic accent | Photos of real people and places, cards with texture | Gentle | Clubs, cafés, community |
| **Soft product** | Calm, trustworthy | Humanist sans (Plus Jakarta Sans, Manrope) | Light surfaces, low-saturation palette, one accent | Spacious, rounded (8–16px radius), subtle shadows | Smooth 200–250ms | SaaS, health, finance |
| **Utilitarian dashboard** | Dense, efficient | Neutral sans + tabular numerals (IBM Plex Sans) | Neutral greys, semantic colours only for meaning | Information density, aligned numbers, minimal chrome | Almost none | Analytics, admin, ops |
| **Retro-futurist** | Playful, nostalgic | Display with character (Orbitron sparingly, Space Mono) | Dark base, neon accents (check contrast!) | Bold sections, scanline/grain texture used once | Purposeful glow on hover | Games, music, launches |
| **Luxury minimal** | Exclusive, quiet | High-contrast serif display + light sans | Black/ivory/stone, metallic accent | Huge whitespace, few elements, large imagery | Slow, elegant | Fashion, hospitality |

## Token starter (CSS custom properties)

```css
:root {
  /* type */
  --font-display: "Fraunces", Georgia, serif;
  --font-body: "Source Sans 3", system-ui, sans-serif;
  --step--1: 0.875rem; --step-0: 1rem; --step-1: 1.25rem; --step-2: 1.563rem;
  --step-3: 1.953rem; --step-4: 2.441rem; --step-5: 3.052rem;
  /* colour (roles, not names) */
  --bg: #faf7f2; --surface: #ffffff; --text: #1c1917; --text-muted: #57534e;
  --accent: #b45309; --accent-contrast: #ffffff;
  /* space (8-based) */
  --space-1: 0.5rem; --space-2: 1rem; --space-3: 1.5rem; --space-4: 2rem; --space-6: 3rem; --space-8: 4rem;
  /* shape + motion */
  --radius: 4px; --shadow: 0 1px 2px rgb(0 0 0 / 0.08);
  --dur: 200ms; --ease: cubic-bezier(0.2, 0, 0, 1);
}
@media (prefers-reduced-motion: reduce) { :root { --dur: 0ms; } }
```

Check every text/background pair with `accessibility-audit/scripts/contrast.py` before building.
