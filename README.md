# ED Colonization Finder

A desktop GUI that finds the best **claimable** star systems for Elite Dangerous
System Colonisation, ranked by the current colonization meta. Data comes live
from the [Spansh](https://spansh.co.uk) API — no game files or login needed.

## Run

```bash
python3 app.py
```

Requires Python 3 with `tkinter` and `requests` (both already present on this
system). No other dependencies.

## Windows build

```bash
./build_windows.sh
```

Produces `dist/ColonizationFinder.exe`, a single self-contained file: copy it
to any 64-bit Windows 10/11 PC and double-click it; no Python install needed.
The script builds from Linux using Wine, with the official Windows Python and
PyInstaller installed into a dedicated Wine prefix
(`~/.cache/colonization-finder-wine`, separate from `~/.wine`). The first run
downloads Python (~25 MB) and takes a few minutes; rebuilds take ~15 s.

Windows SmartScreen may warn about an unrecognised app the first time it runs
(the exe is unsigned): click **More info → Run anyway**.

## How it works

1. Enter a **reference system** (your base of operations) and a search radius.
2. The app queries Spansh for systems that are *actually claimable*:
   unpopulated, not colonised or being colonised, no permit required, within
   **15 LY of an inhabited system** (Frontier's claim requirement), with **no
   controlling faction and no stations** — megaships, installations and
   outposts disqualify a system even at population 0 (that's why systems like
   21 Eridani look free but aren't). Player fleet carriers are ignored since
   they roam and don't block claims.
3. Tick **"Only anomalous (NS/BH/WD/WR)"** to restrict results to systems
   containing a neutron star, black hole, white dwarf or Wolf-Rayet star —
   rare claims and prime tourism-beacon material. They also score bonus
   points when found in a normal search. Tick **"Only ELW"** to restrict to
   systems containing an Earth-like world (the toggles combine).
4. The top candidates get a full system lookup (rings, reserve levels,
   landability, bio/geo signals) and a meta score.

## The scoring meta

| Factor | Why it matters |
|---|---|
| Body count | Every body = building slots; more slots = more flexible colony |
| Landable bodies | Add surface slots on top of orbital ones |
| Rings (pristine metallic > metal-rich > icy > rocky) | Extra orbital slots + strong extraction economies |
| ELW / Water world / Ammonia world / terraformables | High system value, tourism economy links |
| Bio/geo signals | Exobiology credits, research/tourism links |
| Anomalous stars (BH > NS > WR > WD) | Tourism beacons and rare-claim prestige |
| Scoopable main star | Fuel-scooping QoL for the hundreds of hauling runs |
| Compact layout (median distance to arrival) | Less supercruise per hauling trip |

Click a row for the full score breakdown; click column headers to sort;
double-click a row (or use the buttons) to open the system in Spansh, Inara,
or EDSM. "Copy name" puts the system name on the clipboard for the in-game
galaxy map. The **Beacon pickup** column shows the nearest inhabited system —
where you'll find the System Colonisation Contact to buy the claim and
collect the beacon — and "Copy beacon system" copies that name.

Rows marked `~score` / `?` are candidates beyond the detail-fetch limit
(top 60 by body count get full data) — their true score is likely higher.

**Tip:** the inner bubble is picked completely clean — the only unclaimed
systems left near Sol are unclaimable ones hosting permanent megaships.
Good claims start ~150 LY out; search from a frontier system on the
colonization edge for the best pickings.

Always verify a claim in-game before committing: Spansh data can lag behind
live claims, and first-come-first-served applies.
