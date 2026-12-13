# Brahma Sol code attribution

Several IRA features are adapted from Brahma Sol, the owner's earlier desktop
assistant (reference copy: `Downloads\Brahma-sol-main`). They were merged at the
owner's request and renamed to fit IRA.

| IRA file | Adapted from |
|---|---|
| `core/iris_globe_window.py`, `actions/iris_geospatial_globe.py`, `assets/globe/` | `core/globe_window.py`, `actions/geospatial_globe.py`, `assets/globe/` |
| `core/iris_auto_heal.py`, `core/iris_skill_forge.py`, `core/iris_skill_crucible.py` | auto-heal engine, skill forge, skill crucible |
| `core/workspace_snapshots.py` | `core/flowstate.py` |

The globe page bundles three.js, OrbitControls and Leaflet, which carry their
own MIT/BSD licenses, and uses OpenStreetMap, OSRM, USGS, RainViewer and
wheretheiss.at data under those services' terms.

Brahma Sol's licensing files disagree: `LICENSE` is GPL-3.0, while its README
describes a personal-use license and `TRADEMARK.md` restricts rebranded forks.
Before publishing or distributing IRA, settle which terms apply to these files.
