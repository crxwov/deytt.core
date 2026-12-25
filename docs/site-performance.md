# Public website performance

The interactive globe stays in the home hero. Static geography, route strokes and labels use cached canvas layers; camera, route, traffic mode, theme and annotation changes invalidate them. Idle particles update independently. Compact canvases use fewer particles and approximately 30fps idle animation, while pointer interaction retains fast updates. Desktop globe cadence is unchanged.

Decorative shaders load only when their panel enters the viewport. Compact screens, data-saving connections, reduced motion and constrained CPU counts use a static CSS treatment. Desktop decoration is capped at24fps. Leaving the viewport or hiding the page pauses drawing. Destroyed effects release observers/listeners. Main script dependencies use ordered defer. Lower-page sections use content visibility when supported; phone backdrop blur is reduced.

## Controlled comparison

Six-second stationary globe interval in headless Edge. Desktop:1440px/DPR1, no CPU throttling. Mobile emulation:390px/DPR3, 4x CPU throttling. Measurements are synthetic and do not guarantee identical results on physical devices.

| Metric | Before | After | Change |
|---|---:|---:|---:|
| Desktop browser task time | 1.874s | 1.516s | -19% |
| Mobile browser task time | 5.273s | 4.226s | -20% |
| Desktop JavaScript time | .284s | .115s | -59% |
| Mobile JavaScript time | .670s | .185s | -72% |
| Desktop decorative WebGL draws | 991 | 142 | -86% |

Globe cache rebuilds while idle:0; globe redraws when scrolled away:0. Raw local evidence: .toolchain/site-connect-qa/performance-before.json and performance-final.json. Production already serves compressed geography JSON with a30-day cache; no global server/backend changes needed.

## Verification

Check route/viewport layouts, brand copy, keyboard zoom, themes, tariff calculator, route controls, traffic-mode cache invalidation, lazy effect allocation, reduced motion and hidden-page suspension. Deployment uses tools/deploy-connect-site.sh and only static website artifacts. Preserve public brand rules in brand-style.md and demonstration Moscow privacy.

## Verified delivery

Implementation d5b396a deployed to deytt.space with backup /home/deploy/.deploy-backups/connect-site-20261011T211909Z. All24 public route/asset probes returned200; nginx active and /health200. Atlas/bootstrap/performance CSS hashes match canonical Git content. Live20 page/viewport cases, lowercase/./ brand checks and functional performance checks passed without errors. Ephemeral read-only deployment token revoked. Only static website artifacts were deployed.
