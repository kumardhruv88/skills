---
name: chart-selection
description: Choose the right chart from the question being asked (comparison, trend, distribution, part-to-whole, relationship, ranking, geo) and the shape of the data, then check it for honest encodings - zero baseline for bars, no dual y axes by default, no 3D, no pie with more than 5 slices, colour-blind-safe palettes, sequential colour for quantities, direct labels. Includes a standard-library script that recommends charts from a small JSON spec and lints Vega-Lite specs for truncated bars, dual axes, crowded pies, rainbow scales and missing axis titles. Use when asked "which chart should I use", when a chart looks misleading or cluttered, when reviewing a Vega-Lite/Altair chart, when a stakeholder asks for a pie, a dual-axis or a 3D chart, or before putting a chart in a report or dashboard.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/chart_pick.py. Lints Vega-Lite v5 JSON, which Altair (Python) and Vega-Embed produce; the advice applies to any plotting library.
metadata:
  domain: 01-data-analytics
  type: decision
  tier: bronze
  hardware: cpu
  tags: data-visualization,charts,vega-lite,altair,accessibility,colour,analytics
  verified: "2026-12-19"
  version: "0.1.0"
---

# Chart Selection

A chart answers one question. Pick the chart from the question first, then from the data shape, then make
the encoding honest. Most misleading charts are not lies; they are defaults nobody checked (a truncated bar
axis, a rainbow scale, a second y axis).

## When to use
- "Which chart should I use for this?", or a chart for a report, notebook or dashboard tile.
- A chart looks cluttered, misleading or unreadable (spaghetti lines, 12-slice pie, legend hunting).
- Reviewing a Vega-Lite or Altair spec before it ships.
- A stakeholder asks for a pie, a dual-axis chart or a 3D chart.

## When not to use
- Laying out a whole dashboard (KPI hierarchy, freshness, definitions): use
  [dashboard-design](../dashboard-design/SKILL.md); come back here for each tile.
- Deciding whether a difference is real: that is statistics (for experiments,
  [ab-test-analysis](../ab-test-analysis/SKILL.md)), not chart choice.
- Brand styling (fonts, house colours): follow the style guide, but keep the encoding rules below.

## Inputs to gather first
1. **The question in one sentence** ("Did weekly signups grow after the launch?"), and who reads it.
2. **The data shape:** number of series, categories and points; whether the x axis is time; whether values
   are parts of a whole; units.
3. **The medium:** static report, interactive notebook, dashboard tile, slide (seconds of attention).

## Procedure
1. **Classify the question** and start from this table:

   | Question | First choice | When the data is bigger / different |
   |---|---|---|
   | Comparison | sorted bar (horizontal if > 7 categories or long labels) | 2-3 series: grouped bar or dot plot; > 3: small multiples or heatmap |
   | Trend (time) | line chart | < 7 periods: columns; > 5 series: small multiples or highlight one |
   | Distribution | histogram or ECDF | < 30 points: strip/dot plot; several groups: box/violin, ridgeline |
   | Part-to-whole | sorted bar; pie only for ≤ 5 labelled parts | across groups: 100% stacked bar; many hierarchical parts: treemap |
   | Relationship | scatter plot | > 5,000 points: hexbin/density; 3 variables: colour/size; many: scatterplot matrix |
   | Ranking | sorted horizontal bar | > 20 items: top-N; rank over time: slope or bump chart |
   | Geo | choropleth of **rates** | counts: proportional symbols; location not the point: sorted bar |

2. **Run the recommender** on a spec of the question (keys are listed in the script's docstring):
   ```bash
   python scripts/chart_pick.py recommend assets/question.trend.json
   python scripts/chart_pick.py recommend assets/question.part-to-whole.json --json
   ```
   For 8 weekly series it recommends a line chart with small multiples or one highlighted line, and lists
   dual axes as an anti-pattern. For 8 parts of a whole it recommends a sorted bar, not a pie.
3. **Apply the encoding rules:**
   - Bars and areas encode length: the value axis starts at zero. To show small differences, plot the
     difference itself or use a dot plot.
   - No dual y axes by default: the crossing point is set by two arbitrary scales. Use two aligned panels or
     index both series to 100.
   - No 3D. No pie or donut with more than 5 slices.
   - Colour: sequential palettes (viridis, ColorBrewer Blues) for magnitude; diverging only around a
     meaningful midpoint; categorical palettes (Okabe-Ito) only for unordered groups; at most 8 colours.
     Never rainbow/jet.
   - Do not encode meaning by colour alone: add direct labels, shapes or position.
   - Label lines at their ends instead of a legend; title axes with units; sort bars by value unless the
     categories have a natural order.
   - Put the conclusion in the title ("Mobile WAU grew 8% in October"), not just the variable names.
4. **Lint the spec** if it is Vega-Lite (Altair: `chart.to_json()`):
   ```bash
   python scripts/chart_pick.py lint assets/good-bar.vl.json              # OK, exit 0
   python scripts/chart_pick.py lint assets/bad-truncated-bar.vl.json     # bar-zero-baseline, exit 1
   python scripts/chart_pick.py lint assets/bad-pie.vl.json               # 8 slices, exit 1
   python scripts/chart_pick.py lint assets/bad-dual-axis.vl.json         # resolve.scale.y independent
   python scripts/chart_pick.py lint assets/bad-rainbow-heatmap.vl.json   # rainbow on quantitative
   ```
   Fix every error. Fix warnings (missing axis titles, > 8 colours) or record why they are acceptable.
5. **Read the chart as the audience would:** state the one takeaway in a sentence while looking at the
   chart for 5 seconds. If you cannot, simplify (fewer series, highlight, annotate) and repeat.

## Verification
- `chart_pick.py lint` exits 0 on the final spec, or every remaining warning is justified.
- The chart type matches the question row in the table; the title states the takeaway.
- Checked in a colour-blindness simulator (for example the one in browser developer tools) or in
  greyscale: series are still distinguishable through labels or position.

## Common mistakes
- Choosing the chart from the data columns instead of the question.
- Truncating a bar axis to make a 3% difference look like 300%.
- Dual axes that make two unrelated series appear correlated.
- Pies with many similar slices, donuts with the total missing, 3D anything.
- Rainbow or categorical palettes on continuous values (false boundaries, unreadable for colour-blind
  readers); red/green as the only signal.
- Choropleths of raw counts, which mostly map population.
- Legends far from the data and default field names (`rev_usd_m`) as axis titles.

## Security notes
- The script only parses the JSON you pass it (2 MB limit) and makes no network calls. It does not render
  specs; Vega specs can reference remote data URLs and expressions, so render untrusted specs only in a
  sandboxed viewer.
- Charts leak data: check labels, tooltips and inline `data.values` for personal data before sharing a
  spec or an HTML export.

## References
- Cleveland, W. S. & McGill, R. (1984), *Graphical Perception: Theory, Experimentation, and Application to
  the Development of Graphical Methods*, Journal of the American Statistical Association 79(387).
- Munzner, T. (2014), *Visualization Analysis and Design*, CRC Press.
- Crameri, F., Shephard, G. E. & Heron, P. J. (2020), *The misuse of colour in science communication*,
  Nature Communications 11, 5444.
- Okabe, M. & Ito, K. (2008), *Color Universal Design (CUD): how to make figures and presentations that
  are friendly to colorblind people*.
- Vega-Lite documentation (scales, `resolve`, colour schemes): https://vega.github.io/vega-lite/docs/
- Financial Times *Visual Vocabulary* (chart-by-question poster): https://github.com/Financial-Times/chart-doctor
