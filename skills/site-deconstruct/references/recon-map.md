# Recon map: {{app}} ({{platform}})

Scope: {{the slice or full app being reverse-engineered}}
Mode: {{1:1 Exact Replica | Rebranded Clone | Improved Competitor}}
Date: {{YYYY-MM-DD}}

## Sources & Harvested Artifacts

| # | source | URL / Path | notes |
| --- | --- | --- | --- |
| 1 | live session / HAR / XHR | `captures/harvest.json` | auth, endpoints, JSON payloads |
| 2 | JS bundles / sourcemaps | `captures/bundles/` | state store, client routes, validation |
| 3 | DOM / CSS / Design tokens | `STYLE.md`, `tokens.json` | typography, palette, spacing, motion |
| 4 | WebGL / GLSL / GSAP | `REVERSE.md`, `shaders/` | your-server/fragment shaders, ScrollTrigger |

## Core loop

{{one sentence: the primary value loop of the application}}

## Screens

| ID | screen | route / how to reach | purpose | key components | states captured |
| --- | --- | --- | --- | --- | --- |
| S01 | | | | | empty, loading, filled, error, mobile |

## Flows

```
F01 {{goal}}
    S01 -> S02 -> S03
    happy path clicks: {{n}}
    API calls: {{POST /api/..., GET /api/...}}
    edge: {{cases}}
```

## Components

| component | variants | states | used on |
| --- | --- | --- | --- |
| Button | primary, secondary, ghost, danger | default, hover, focus, disabled, loading | all |

## Extracted Data Model & API Endpoints

```
{{Entity}}  {{fields}}
            evidence: {{XHR payload / GraphQL schema / bundle types / screen IDs}}
            confidence: exact | high | inferred
```

Relationships: {{User 1-n Workspace, Workspace 1-n Project, ...}}

## Feature matrix

See `features.csv`. Must: {{n}}, should: {{n}}, could: {{n}}, skip: {{n}}.

## Size & Hard Engineering Parts

Screens {{n}}, flows {{n}}, entities {{n}}, endpoints {{n}}. Hard parts: {{realtime, WebGL, sync, billing, ...}}.
