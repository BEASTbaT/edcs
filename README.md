# EDCS: Elite Dangerous Colonization Scout

**Find a system worth claiming, and work out how to get there.**

EDCS searches the galaxy for empty systems you can still colonise and ranks
them by what they'd be like to build in. It also plans bridges: chains of
cheap outposts that let you reach systems too far from inhabited space to
claim directly. You don't need a login, game files or an account. The app
reads live data from [Spansh](https://spansh.co.uk).

![EDCS showing bridge targets, with a planned route to the selected system](docs/screenshot.png)

## Download

| Platform | Download |
|---|---|
| Windows 10/11 (64-bit) | [**EDCS-windows-x64.exe**](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-windows-x64.exe) |
| Linux (x86-64) | [**EDCS-linux-x86_64.AppImage**](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-linux-x86_64.AppImage) |

Each download is a single file, so there's nothing to install.

- **Windows:** double-click the exe. SmartScreen may warn you the first time
  because the app isn't code-signed. Choose **More info**, then **Run
  anyway**.
- **Linux:** make the file executable (`chmod +x EDCS-linux-x86_64.AppImage`)
  and run it. Your distro needs FUSE for AppImages, and most have it already.

EDCS checks for new versions when it starts. If there is one, an **Update**
button appears in the top corner. One click downloads it, checks it against
the release's checksums and restarts into the new version, and your current
results come back with you.

## What it does

### Direct claims
These are systems within 15 LY of inhabited space, so you can claim them
today. EDCS removes everything you can't actually take: systems with
stations, megaships, a controlling faction, a permit lock, or a claim
already in progress. Fleet carriers don't count, since they move around and
don't block claims. For each result it shows where to buy the claim and how
far away that is.

### Bridge targets
Switch to **Bridge targets** to look past the claim limit. To reach a distant
system you claim a stepping stone within range, build its cheapest primary
port, claim the next system from there, and repeat until the target is in
reach. EDCS:

- finds systems up to your chosen number of bridges out,
- works out an actual chain of claimable systems for each one,
- prefers bridge systems that are cheap to build in: a scoopable star, and
  companion stars close by so the port isn't stranded far from arrival,
- shows how many bridges each target needs next to its score, without
  marking it down for them,
- warns you when someone else is already claiming near your target, and when
  a hop sits right on the 15 LY limit and is worth checking in-game.

The best routes are planned as soon as the search finishes. Click any other
row and its route gets planned too.

### Targeted search
Already have a system in mind? Switch to **Targeted**, type its name and
EDCS looks up just that system, whatever state it's in. You get its score,
the full breakdown and a live check of its claim status. If it's more than
15 LY from inhabited space, a bridge route is planned to it straight away.

Any system in your results can be looked at this way too: select it and
press **Targeted search**. **Back to results** returns you to the list you
came from.

### Must-haves
Know what you want in your system? Open **Must have** and tick it, for
example an Earth-like world, a landable world with an atmosphere, metallic
rings or a second star close to arrival. EDCS then only looks at systems that
have everything you ticked, and the detail panel shows which bodies they are.
It works with direct claims and bridge targets alike.

| Group | You can ask for |
|---|---|
| Worlds | Earth-like, water or ammonia world |
| Landable worlds | Any atmosphere, oxygen or water air, its own rings, volcanism, black lava (silicate vapour geysers) |
| Rings | Metallic or icy rings |
| Stars | Neutron star, black hole, white dwarf or Wolf-Rayet; a second star within 500 Ls of arrival |

### Notable sights
Rare and striking things are pointed out in the **Notable** column, such as
oxygen- or water-atmosphere landables, ringed landables, black lava worlds,
large landable worlds, gas giants with life and close second stars. They
don't change the score; they're there to tell you what makes a system special.

### Build for a purpose
Choose a **System purpose** to rank systems by how well they suit a
particular kind of colony, not just general value:

| Purpose | What it looks for |
|---|---|
| Construction supply | Refinery, industrial, high tech and agriculture markets, each on its own body, so you can buy every colonisation material in one place |
| High population / high tech | An Earth-like or water world for a big Tier 3 port, plus surfaces for high-tech settlements |
| Refinery | Plain rocky and rocky-ice worlds with room for ground ports and a Refinery Hub |
| Agriculture | Water worlds and rocky worlds with life, avoiding worlds tidally locked to their star |
| Extraction / mining | Metal-rich worlds, pristine rings, volcanism and healthy reserves |
| Tourism | Black holes, neutron stars, white dwarfs and showpiece worlds |
| Exobiology / science | Landable worlds rich in biological signals |

Each system gets a fit score out of 100 and a clear pass or fail on what the
purpose really needs. The detail panel shows which body would do which job.
The economy rules follow [Raven Colonial](https://ravencolonial.com)'s model,
so the results line up with what you'll see when you plan the build there.

### Everything you need to fly there
- **A route diagram** from the system where you buy the claim, through each
  bridge, to the target. Click any system in it to copy its name.
- **A Copy button for every step** in the route, plus one that copies the
  whole route in order. Paste names straight into the galaxy map.
- **One-click links** to the system on Spansh, Raven Colonial, Inara and EDSM,
  and to Spansh's own bridge plotter as a second opinion.
- **A full score breakdown** showing exactly why a system ranked where it did.
- **Plan bridge** plans or re-plans a route to the selected system with
  whatever Max bridges is set to, handy when a route came back empty.
- **A colour key** under the results: orange for the top three, yellow when
  someone else is claiming nearby, grey for claimed or unreachable systems.

### Fresh claim status
Spansh's search can run about an hour behind its live data. Once a search
finishes, EDCS re-checks the top 30 results live, plus every bridge in the
planned routes. To check any other system, select it (Ctrl or Shift-click
for several) and press **Refresh live**, or F5. That fetches the latest
data, re-scores the system and re-checks its route. Anything claimed in the meantime is greyed out and labelled
with the reason. If a bridge was just taken, the route is re-planned around
it. The detail panel tells you whether a system was re-checked and when
Spansh last heard about it.

While a search runs, the results area shows what's happening, how far along
it is and roughly how many seconds are left. The estimate learns how fast
searches run on your connection, so it gets better the more you use it.

### Pick up where you left off
EDCS reopens exactly as you left it: the same search, results, planned
routes and selected system. Use **Save** to keep a search you want to come
back to, such as a bridge route you're halfway through building, and open it
again any time from **Saved**. Reopened results are re-checked for new
claims straight away, since they may be days old.

## How systems are ranked

Without a purpose, systems are ranked on general colonisation value:

| What counts | Why |
|---|---|
| Lots of bodies | Every body is somewhere to build |
| Room on the ground | Estimated surface slots: bigger landable worlds, and ones with an atmosphere, volcanism or terraforming potential, have more (Raven Colonial's estimate) |
| Rings, pristine metallic best | Extra slots and strong mining economies |
| Earth-like, water and ammonia worlds, terraformables | High value and tourism links |
| Biological and geological signals | Exobiology and research links |
| Black holes, neutron stars, Wolf-Rayets, white dwarfs | Tourism draws and rare claims |
| A scoopable main star | Free fuel across hundreds of hauling trips |
| Bodies close to arrival | Less supercruise on every delivery |

## Good to know

- **Check in-game before you commit.** Claims are first come, first served.
  A new claim only shows up in community data once someone running a data
  uploader (EDMC, EDDiscovery and similar) visits the system. The live
  re-check catches everything Spansh knows about, but the in-game galaxy
  map's colonisation view is the only complete picture.
- **The bubble is picked clean.** Near Sol the only "empty" systems left are
  ones that can't be claimed. Good claims start about 150 LY out, so search
  from a frontier system.
- **Some things are only known in-game.** That includes exact building slot
  counts and where the primary port will go. EDCS uses Raven Colonial's slot
  estimate until then.
- **Bridges work from the bubble.** Distances count every inhabited system,
  including places like Colonia that have no colonisation contact, so bridge
  counts are most reliable around the bubble.

## Running from source

You need Python 3.10 or newer with Tk, plus `requests`:

```bash
pip install requests
python3 app.py
```

Run the tests with `python3 -m unittest discover tests`. To build locally,
`./build_appimage.sh` makes the Linux AppImage and `./build_windows.sh`
makes the Windows exe from Linux using Wine. Releases are built and published
by GitHub Actions: bump `VERSION` in `version.py`, then run the **Release**
workflow.

## Credits

System data comes from [Spansh](https://spansh.co.uk). The economy model and
slot estimates follow [Raven Colonial](https://ravencolonial.com), and the
colonisation rules follow the community Colonisation Mega Guide. EDCS is a
fan-made tool and isn't affiliated with or endorsed by Frontier
Developments. Elite Dangerous is a trademark of Frontier Developments plc.
