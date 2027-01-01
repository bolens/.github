# CSS Wallace monthly metrics

Latest snapshot: **2027-01** (captured 2027-01-01T11:33:14.775Z, commit `unknown`).

Wallace CLI analytics ([projectwallace/wallace-cli](https://github.com/projectwallace/wallace-cli)) per client stylesheet. Machine-readable history: `metrics/css-wallace-history.json`.

## Latest aggregate

| Metric | Value |
| --- | ---: |
| Stylesheets | 4 |
| Lines of code (sum) | 4,442 |
| Size (sum) | 159.6 KiB |
| Rules (sum) | 989 |
| Selectors (sum) | 1,174 |
| Declarations (sum) | 3,196 |
| Max selector complexity (across files) | 13 |

## Latest per file

| File | LoC | Size | Rules | Selectors | Decl | Max cx |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `src/index.css` | 3477 | 125.3 KiB | 787 | 965 | 2445 | 13 |
| `src/theme/color-palettes.css` | 203 | 8.6 KiB | 9 | 9 | 193 | 3 |
| `src/theme/reading-comfort.css` | 55 | 3.2 KiB | 20 | 27 | 27 | 5 |
| `src/ui/ui-kit.css` | 707 | 22.5 KiB | 173 | 173 | 531 | 6 |

## Trend (3 months)

| Period | LoC | Size | Rules | Selectors | Decl | Max cx |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-04 | 4,394 | 157.2 KiB | 980 | 1,157 | 3,165 | 13 |
| 2026-12 | 4,442 | 159.6 KiB | 989 | 1,174 | 3,196 | 13 |
| 2027-01 | 4,442 | 159.6 KiB | 989 | 1,174 | 3,196 | 13 |

## Trend charts

Rendered where [Mermaid](https://mermaid.js.org/) is supported (for example GitHub file preview, many doc sites, and VS Code Markdown preview).

```mermaid
xychart-beta
    title "Lines of code (sum)"
    x-axis ["2026-04", "2026-12", "2027-01"]
    y-axis "LoC" 4390 --> 4446
    line [4394, 4442, 4442]
```

```mermaid
xychart-beta
    title "Rules (sum)"
    x-axis ["2026-04", "2026-12", "2027-01"]
    y-axis "Rules" 979 --> 990
    line [980, 989, 989]
```

```mermaid
xychart-beta
    title "Selectors (sum)"
    x-axis ["2026-04", "2026-12", "2027-01"]
    y-axis "Selectors" 1155 --> 1176
    line [1157, 1174, 1174]
```

```mermaid
xychart-beta
    title "Declarations (sum)"
    x-axis ["2026-04", "2026-12", "2027-01"]
    y-axis "Declarations" 3162 --> 3199
    line [3165, 3196, 3196]
```

