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

## System purpose

Pick a **System purpose** to rank systems by how well their bodies support a
build goal instead of the general meta (which stays visible as **META**):

| Purpose | Looks for |
|---|---|
| Construction supply | Refinery, industrial, high-tech and agriculture markets on separate bodies (each economy in that port's top two, so its supply is protected), a landable refinery body for a Refinery Hub, a ground industrial site for CMM composites, markets close together |
| High population / high tech | An ELW (T3 population ceiling ~3.1bn) or water world (~1.8bn) for a Tier 3, the strongest high-tech port, landable bio/geo bodies for high-tech settlements and Scientific Hubs |
| Refinery | Mega Guide case study #1 ratings: vanilla rocky ice best, vanilla rocky great, geo/bio/rings worse; needs a landable body for the ground port + Refinery Hub |
| Agriculture | Case study #2 ratings: rocky with bio and water worlds best; tidal lock to a star cripples a farm |
| Extraction / mining | Strongest extraction ports (HMC/metal-rich, volcanism, reserves), ringed bodies for asteroid bases, reserve level |
| Tourism | Tourism-capable ports (black holes, neutron stars, white dwarfs, ELW/WW/AW), landmarks, bio/geo sights |
| Exobiology / science | Biological signals on landable bodies |

- Each purpose gives a 0–100 fit score and a pass/fail on its core needs;
  **Hide systems that don't fit** filters the failures out. The detail panel
  lists the checks, which body plays which role, and the score parts.
- Body economies follow Raven Colonial's model (`economy.py`): the economies
  a colony port inherits from its body plus the bio/geo/reserve/tidal
  modifiers. Validated against Raven's own body data (types, features and
  parent chains matched on all 103 bodies of HIP 96256). One deliberate
  difference: a body tidally locked to a binary partner that isn't a star
  is not treated as star-locked (in-game test, Synuefe OU-M d8-19).
- Ground slots use Raven Colonial's estimate (radius, HMC, terraformable,
  volcanism/geo, atmosphere; none above 700 K or 2.7 g). Real slot counts
  and the primary port's slot are only known in-game.
- A purpose needs full system records, so the top 100 candidates (ranked by
  the body types that purpose needs) are fetched instead of 60. Candidates
  beyond that are "not checked" and hidden while the filter is on.
- In bridge mode the bridge cost applies to the purpose score.

## Bridge mode

Set **Find: Bridge targets** and a **Max bridges** count to look past the
15 LY claim range. A system further out can only be reached by *bridging*:
claim a system within range, build the cheapest primary port (an outpost,
29+ Cutter loads, 4-week limit), claim the next system from its new
colonisation contact, and repeat until the target is in range.

- The search keeps claimable systems more than 15 LY and at most
  15 × (max bridges + 1) LY from inhabited space, scored with the same meta
  as direct claims (shown as **Base**).
- The app plans routes (`bridging.py`): it works backwards from the target
  with 15 LY neighbour searches on Spansh, keeping only claimable systems
  that are close enough to populated space for the chain to close. Selecting
  any unplanned row plans its route on demand.
- Each bridge system gets a 0–10 **bridge score**: scoopable main star (4),
  compact star layout (4; the primary port's slot is fixed by the game and
  could sit at a far companion star), and bodies worth keeping later (2).
- **Score** = base × (1 − cost)^bridges, where the cost per bridge runs from
  12% (bridge score 10) to 20% (bridge score 0): each bridge is another
  outpost to haul and another 4-week build before the real claim. Until a
  route is planned the score shows as `≤x`, a best case (fewest possible
  bridges, perfect ones). Routes are planned best-first until the top 15
  rows all have real scores, so no unplanned system can be hiding above
  them. Unreachable targets show `—` and sink to the bottom.
- **Bridges** shows `≥n` (straight-line minimum) until a route is planned,
  then the real count, or `✗` if no chain within the limit was found.
- ⚠ flags a claim in progress within 15 LY of the target (someone may be
  bridging toward it) and hops of 14.9 LY or more (confirm in-game).
- **Copy beacon system** copies where the first claim is bought, **Copy
  first bridge** the first system to claim, and **Spansh bridge plotter**
  opens Spansh's own plotter pre-filled as a cross-check (it is queued
  server-side and can take a few minutes, so the app doesn't call it).

Limits: Spansh's "nearest populated" also counts inhabited systems outside
the bubble (Colonia etc.) that have no colonisation contact, so bridge
counts are only trustworthy for searches around the bubble.

## Tests

```bash
python3 -m unittest discover tests
```

Offline tests for the route planner against a fake galaxy.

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

Click a row for the claim-route diagram and full score breakdown; click column headers to sort;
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
