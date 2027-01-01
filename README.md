# EDCS: Elite Dangerous Colonization Scout

**Find a system worth claiming, and work out how to get there.**

EDCS searches the galaxy for empty systems you can still colonise and ranks
them by what they'd be like to build in. It also plans bridges: chains of
cheap outposts that let you reach systems too far from inhabited space to
claim directly. You don't need a login, game files or an account. The app
reads live data from [Spansh](https://spansh.co.uk).

![EDCS showing bridge targets ranked by Scenic home base, each with the view from its best port site, and a planned route to the selected system](docs/screenshot.png)

## Download

| Platform | Download |
|---|---|
| Windows 10/11 (64-bit) | [**EDCS-windows-x64.exe**](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-windows-x64.exe) |
| Linux (x86-64) | [**EDCS-linux-x86_64.AppImage**](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-linux-x86_64.AppImage) |

Each download is a single file, so there's nothing to install.

- **Windows:** double-click the exe. The exe isn't code-signed, so
  SmartScreen may warn you the first time. Choose **More info**, then
  **Run anyway**.
- **Linux:** make the file executable (`chmod +x EDCS-linux-x86_64.AppImage`)
  and run it. Your distro needs FUSE for AppImages, and most have it already.

EDCS checks for new versions when it starts (you can turn this off under
**About**). If there is one, an **Update**
button appears in the top corner. Click it to read what's new and choose
whether to update; updating downloads it, checks it against the release's
checksums and restarts into the new version, and your current results come
back with you. The first time the new version starts, it shows what changed.

**Removing EDCS:** delete the exe or AppImage. To remove your settings and
saved searches too, delete `%APPDATA%\EDCS` on Windows or `~/.config/edcs` on
Linux. EDCS changes nothing else on your system.

## What it does

### Direct claims
These are systems within 15 LY of inhabited space, so you can claim them
today. EDCS removes everything you can't actually take: systems with
stations, megaships, a controlling faction, a permit lock, or a claim
already in progress, including recent claims that Spansh doesn't show yet. A **?** before a name
means the system may be claimed: a colonisation beacon was seen there in the past few weeks, so check
the galaxy map before you fly out. It also removes the systems the game keeps out of
colonisation: Guardian and Thargoid sites, prison megaship systems, landmarks
such as Jackson's Lighthouse, systems with a generation ship, a listening post or a
tourist beacon, and systems with a crashed ship, an abandoned settlement or another
special surface site such as Jameson's crash site. Fleet
carriers don't count, since they move around and don't block claims. For each result it shows where to buy the claim and how
far away that is.

### Bridge targets
Switch to **Bridge targets** to look past the claim limit. To reach a distant
system you claim a stepping stone within range, build its cheapest primary
port, claim the next system from there, and repeat until the target is in
reach. EDCS:

- finds systems up to your chosen number of bridges out, and says in the
  summary how many more would need just one bridge more,
- works out an actual chain of claimable systems for each one,
- prefers bridge systems that are cheap to build in: companion stars close
  by, so the port isn't stranded far from arrival,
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
choose **Targeted search** from **More** or the row's right-click menu. **Back to results** returns you to the list you
came from.

### Treat as colonised
Scouting somewhere far from inhabited space? Tick **Treat as colonised** next
to the reference system and EDCS searches as if you had already colonised it.
Direct claims lists what you could claim from there, and Bridge targets plans
routes that start there. It's a way to see what a colony out there would open
up before you commit to the long trip.

Anything that starts from your pretend colony is marked ◇. Until you've
colonised it for real and built its port, you can't claim anything from it.
The setting is kept with the results, so saves, re-planned routes and targeted
searches on a row all keep it, and exports list it with the search settings.

### Must-haves
Know what you want in your system? Open **Must have** and tick it, for
example an Earth-like world, a landable world with an atmosphere, metallic
rings or a second star close to arrival. EDCS then only looks at systems that
have everything you ticked, and the detail panel shows which bodies they are.
To find systems that have any one of them instead, pick **Has any one ticked**
at the top of the menu; the button then reads "Neon air or argon air", and the
detail panel lists only the ones each system has. It works with direct claims
and bridge targets alike.

| Group | You can ask for |
|---|---|
| Any notable sight | Systems with at least one of the notable sights below |
| Worlds | Earth-like, water or ammonia world; pink water world; three or more Earth-like worlds; six or more water worlds; an Earth-like world orbiting a planet; ringed Earth-like, water or ammonia world; terraformable metal-rich body; black lava world |
| Gas giants | With life; water giant; helium or helium-rich gas giant |
| Atmospheres | A landable world with any atmosphere; oxygen or water air; or air of one gas: ammonia, argon, carbon dioxide, helium, methane, neon, nitrogen, oxygen, silicate vapour, sulphur dioxide or water |
| Landable worlds | Its own rings, volcanism, silicate vapour geysers, large (6,000 km radius or more), tiny (under 190 km), a day under 2.6 hours |
| Views from the surface | A huge planet fixed in the sky; a binary partner planet filling the sky; an Earth-like, water or ammonia world in the sky; a huge star; an orbit that dives close to its star; a moon seeing its planet's rings from above; a landable orbiting a neutron star, black hole or white dwarf |
| Surface life | Brain trees, crystalline shards, sinuous tubers, anemones, Electricae |
| Rings | Metallic or icy rings |
| Stars | Any exotic star, or a black hole, neutron star, white dwarf or Wolf-Rayet star; carbon star; giant or supergiant; ringed star; two stars nearly touching; a second star within 500 Ls of arrival |
| Oddities | A moon of a moon of a moon; arriving at a planet instead of a star |

Some must-haves can't be searched for directly: Spansh can't tell which body
a moon orbits, whether it is tidally locked, how much sky something fills, or
what a planet's air is made of.
For these, EDCS searches for systems that might have it, then checks the full
system data and keeps only those that do. A search downloads full data for
60 candidates, starting with the ones whose search results look most likely
to pass (a locked moon close to a gas giant, say, rather than an unlocked one
far out); if more are left, **Check more** downloads the next batch when you
ask for it.

A **black lava world** is a big high metal content world so hot that its air
is vaporised rock: jet black with glowing magma, even on its sunlit side. You
can't land on one, but they look damn cool!

### Notable sights
Rare and striking things are pointed out in the **Notable** column, which
starts with how many kinds of sight a system has. Click the heading to sort by
that, and hover a cell to see every sight with its bodies. They don't change
the score; they're there to tell you what makes a system special. Every
notable sight is also a must-have, so you can search for it.

Sights marked **(WIP)** are worked out from the data but haven't been checked
in game yet, so treat them as likely rather than certain. Checked so far: a
planet fixed in the sky, pink water worlds, and the sky inside a nebula's
region.

- **Pink water worlds:** a water world with a thick atmosphere, lit by a
  brown dwarf.
- **Views from a landable body**, worked out from its orbit, with how much of
  the sky they fill:
  - a huge planet fixed in the sky (a tidally locked moon whose planet spans
    30° or more);
  - a binary partner planet that fills the sky;
  - an Earth-like, water or ammonia world in the sky;
  - a huge star (20° or more);
  - a landable whose orbit dives close to its star;
  - a moon tilted enough to see its planet's rings from above;
  - a landable orbiting a neutron star, black hole or white dwarf.
- **Surface life:** brain trees, crystalline shards, sinuous tubers,
  anemones and Electricae, when they have been scanned.
- **Rare bodies:** three or more Earth-like worlds or six or more water
  worlds in one system; Earth-like moons; ringed Earth-like, water and
  ammonia worlds; terraformable metal-rich bodies; black lava worlds; water
  giants and helium gas giants; moons of moons of moons; arriving at a
  planet.
- **Stars:** black holes, neutron stars, white dwarfs, Wolf-Rayet, carbon and
  giant stars; ringed stars; two stars nearly touching; close second stars.
- **Other sights:**
  - oxygen-, water- and helium-atmosphere landables;
  - ringed, large, tiny and fast-spinning landables;
  - silicate geyser worlds;
  - gas giants with life.

### Build for a purpose
Choose a **System purpose** to rank systems by how well they suit a
particular kind of colony, not just general value:

| Purpose | What it looks for |
|---|---|
| Construction supply | Every colonisation material from as few stations as possible, matched against the setups in the Supply System Guide: a single large rocky world with life, an Earth-like world with a refinery body, a refinery body with a second ground port, and so on. Shows the best match and the other setups the system allows, since the right one depends on your plans |
| Refinery | Big landable bodies without geological signals, with room for many Refinery Hubs. A large HMC often beats a small rocky body, and life on the body is fine |
| High tech | Landable bodies with both biological and geological signals and lots of room, or ammonia worlds and stellar remnants. Earth-like worlds make little high tech |
| Agriculture | Terraformable worlds and worlds with life, water worlds and Earth-like worlds, none of them icy or tidally locked |
| Extraction | High metal content worlds with plenty of room, or ones with volcanism |
| Mining | Metallic or icy rings (platinum and LTD hotspots where they've been mapped), with a tourism or high-tech station nearby to sell to |
| High population | An Earth-like or water world for a big Tier 3 port |
| Tourism | Black holes, neutron stars, white dwarfs and showpiece worlds |
| Exobiology / science | Landable worlds rich in biological signals |
| Scenic home base (WIP) | A landable port site with the best view from its surface: a planet filling the sky (more if it never moves, or is an Earth-like, water or ammonia world), rings seen from above, a huge star, a black hole or neutron star overhead. Also the sky behind the system: inside or just outside a nebula's region (Pleiades, Witch Head, the Snake and Pipe dark clouds and about 50 more), near the galactic core, or far above the galactic plane. Passes from about a 30° planet fixed in the sky, or from well inside a nebula's region; the system's other sights add to the score |

Each system gets a fit score out of 100 and a clear pass or fail on what the
purpose really needs. The detail panel shows which body would do which job,
and roughly how strong that economy could get with a settlement on every
ground slot.

The economy rules and setups follow CMDR Dubior's [Advanced Colonization
Guide](https://docs.google.com/document/d/1XI4z6Q9wFjBFk0mH3bdl33nw3df18pvUYXXGtVfSXbI/)
and [Supply System Guide](https://docs.google.com/document/d/1SL45xutvD8l5U6Flv-fEyGCLQUywXXlXhjBW99XwPJM/);
how close supply stations should be follows CMDR Gronkulous's [Guide to Hub Building](https://docs.google.com/document/d/1ykdefd-CZkPSrXnXK97KmjHiuAFFJ-EQK1c8tzeqOGQ/).
They match [Raven Colonial](https://ravencolonial.com) for almost every body.
Where newer in-game research disagrees with Raven (agriculture on rocky ice
and on icy bodies that are also tidally locked, and which binary pairs count
as tidally locked), EDCS follows the research and the detail panel tells you
what Raven will show and why.

### Everything you need to fly there
- **A route diagram** from the system where you buy the claim, through each
  bridge, to the target. Click any system in it to copy its name.
- **A Copy button for every step** in the route, plus one that copies the
  whole route in order. Paste names straight into the galaxy map.
- **A build plan** under each route: how many bridge outposts it takes, how
  much cargo and roughly what the claims cost, plus the rules that catch
  people out along the way (the beacon's 24 hours, the build limit of about
  4 weeks, keeping the next claim for your squadron, medium pads only).
  It starts closed: click **▸ BUILD PLAN** to open it, and it stays open
  for the next system you look at.
- **A map** (the orange **Map** button above the claim route) shows your results from above,
  coloured like the table, with the selected system's route drawn from start
  to target (Ctrl-click a few systems to compare their routes). Each hop is labelled with its real
  distance and each stop with how far above or below your reference system
  it sits, since stars that look close from above can be far apart. Point at
  a system and every system on the map that's really within 15 LY of it is
  ringed in green. **3D view** tilts the map so you can see what sits above
  or below: drag to turn it, Shift+drag to move it, and a thin line drops
  from each system to a grid level with your reference system. Click a system to select its row, right-click it to watch,
  flag or plan it, drag to move and use the wheel to zoom. A small inset shows
  where you are in the galaxy. The map only draws your results, so check
  claims in the game's Colonisation map before you commit.
- **One-click links** to the system on Spansh, Raven Colonial, Inara and EDSM,
  and to Spansh's own bridge plotter as a second opinion.
- **A full score breakdown** showing exactly why a system ranked where it did.
- **Plan bridge** plans or re-plans a route to the selected system with
  whatever Max bridges is set to, handy when a route came back empty.
- **A colour key** under the results: orange with a ♛ before the score for the
  top three, yellow when someone else is claiming nearby, grey for claimed or
  unreachable systems, red for systems you flagged. Each also has a mark, so
  colour isn't the only clue; on the map, the top three wear a ♛ and grey
  systems are hollow.
- **⚑ Unavailable** marks the selected systems as not claimable when the
  game refuses a claim but Spansh shows no reason. Flagged systems stay in
  your results, shown in red with a ⚑ before the name. The bridge planner
  never uses a flagged system as a bridge. Each bridge in a route also has
  its own Flag button: flag one the game refused and the route is re-planned
  around it. The flagged system stays listed under **Avoided** in that route
  with an Unflag button, so a flag set by mistake is easy to undo, and the
  route is planned again with it back in play. The same button reads **Unflag** when the selected systems are already flagged. Flags are stored only on your
  computer and aren't shared with anyone.
- Right-click a row for every action on it. **Columns** hides the table columns you don't
  use, and EDCS remembers the choice.
- **A ⚠ before the name** means [Raven Colonial](https://ravencolonial.com)
  shows someone at work there: a published system nickname, a CMDR assigned
  as architect, or structures built or under construction. Select the
  system to see what Raven shows. Nicknames come from Raven's public list;
  the architect and structures are checked when you select a system or press
  **Refresh live**, so the ⚠ for those appears once you've looked at it. It's
  only a hint: such a system isn't necessarily claimed, and one without a ⚠
  may still be taken.

### Fresh claim status
Spansh's search can run about an hour behind its live data. Once a search
finishes, EDCS re-checks the top 30 results live, plus every bridge in the
planned routes. To check any other system, select it (Ctrl or Shift-click
for several) and choose **Refresh live** from **More** or the right-click menu, or press F5. That fetches the latest
data, re-scores the system and re-checks its route. Anything claimed in the meantime is greyed out and labelled
with the reason. If a bridge was just taken, the route is re-planned around
it. The detail panel tells you whether a system was re-checked and when
Spansh last heard about it.

While a search runs, the results area shows what's happening, how far along
it is and roughly how many seconds are left. The estimate learns how fast
searches run on your connection, so it gets better the more you use it.

### Watch your targets
Bridge chains take days to build, so losing the target, or a bridge on the
way, halfway through hurts. Select systems and press **★ Watch** to keep an
eye on them (up to 25). The route planned to each is kept too, and its
bridges are watched with it. Press **★ Watch** again to stop.

EDCS re-checks the watchlist when it starts (at most once an hour) and
whenever you press **Check now** in the **★ Watchlist** window. When
something changes (a system claimed, a bridge on its route taken, someone
naming or planning it on Raven Colonial), the ★ Watchlist button turns orange
and says how many systems have news. **Open** looks a system up again and
re-plans its route around anything taken.

Spansh only learns about a claim once someone's game reports that system, so
a quiet area can take a while to show one. The watchlist is kept on your
computer only.

### Kind to the services it uses
EDCS keeps the full system data it downloads from Spansh in a cache on your
computer for 14 days, so running a search again in the same area fetches far
less. Claim status is never taken from the cache: the top results are always
re-checked live, from the same full system data, so a system that was just
downloaded for scoring needs no second request. **Refresh live** always
fetches fresh data. Must-haves that come down to a kind of body (Earth-like,
water and ammonia worlds, kinds of star and gas giant, a close second star)
are filtered in Spansh's system search, with no separate body search; the
others start from the rarest thing they need, and their body searches are
kept for a day, so trying another purpose or setting in the same area asks
Spansh only for the claim status. The cache is kept under 50 MB by dropping
the systems you haven't used for longest; **About** shows its size and can
clear it.

### Pick up where you left off
EDCS reopens exactly as you left it: the same search, results, planned
routes and selected system. Use **Save** to keep a search you want to come
back to, such as a bridge route you're halfway through building, and open it
again any time from **Saved**. Reopened results are re-checked for new
claims straight away, since they may be days old.

### Share your results
**Copy rows** (under **More**, or right-click) puts the selected systems on the clipboard, one per paragraph
with every column that has a value, ready to paste into Discord or a
squadron chat. Ctrl+A selects them all, and Ctrl+C does the same as Copy rows
when several are selected (with one selected, it copies just the name, for
the galaxy map). **Export CSV** saves the whole
table to a file you can open in Excel or Google Sheets, with the search
settings that produced it listed above the table. Both use the
columns you can see, in the order you've sorted them, give every step of a
planned bridge route, and spell out what the table shows with marks, such
as a system you flagged unavailable.

### Exploration: unreported systems

EDCS has a second page for explorers. Pick **Exploration** in the switcher
next to the EDCS title and it lists the systems near a reference that nobody
running a tool like EDMC or EDDiscovery has reported arriving in. Spansh only
knows them from routes plotted through them, so they have no known bodies at
all, not even their main star. Systems that need a permit are left out.

The list shows each system's distance, a star size letter taken from its name
(a for the smallest stars up to h for the largest) and when Spansh last heard
of it. Select a system and its name appears under the list with a **Copy
name** button, ready to paste into the galaxy map (a double-click or Ctrl+C
does the same, and with several selected you get one name per line).
**Spansh** opens its page, right-click a row for the same actions, and
**Export CSV** saves the list.

With several systems selected, **Copy as trip** copies them in a short order
to fly, setting out from the reference, so you can plot them in the galaxy
map one after another. **Mark visited** greys out a system in the list and on
the map and keeps it marked in later searches; **Hide visited** takes them out
of sight and **Clear visited** removes every mark. When you arrive somewhere,
**Visited, next** marks it and selects and copies the nearest system in the
list you haven't visited yet, ready to paste into the galaxy map.
**Check again** asks Spansh about the selected systems once more, so you find
out if someone has reported one since your search before you fly there.

**Star size** leaves out the smaller stars: pick **c or larger**, say, and
the list, the map and **Visited, next** skip every a and b. Systems with a
proper name stay, because their name doesn't tell their star's size.

The orange **Map** button draws the list the same way as the colonisation
map: from above, or tilted with **3D view** to see what sits above or below.
Clicking a system on the map selects it in the list. A search returns up to
1000 systems, which the map still turns smoothly on an average PC.

Someone who doesn't run those tools may still have been there first, so check
the galaxy map before you go. Switching pages keeps both pages' results, and
EDCS opens on the page you used last, with your last exploration search still
there.

## How systems are ranked

Without a purpose, systems are ranked on general colonisation value:

| What counts | Why |
|---|---|
| Lots of bodies | Every body is somewhere to build |
| Room on the ground | Estimated surface slots: bigger landable worlds, and ones with an atmosphere, volcanism or terraforming potential, have more (Raven Colonial's estimate) |
| Rings, metallic best | Extra slots and strong mining economies |
| Earth-like, water and ammonia worlds, terraformables | High value and tourism links |
| Biological and geological signals | Exobiology and research links |
| Black holes, neutron stars, Wolf-Rayets, white dwarfs | Tourism draws and rare claims |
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
  counts, orbital slots and where the primary port will go. EDCS uses Raven
  Colonial's ground slot estimate until then.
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

## Privacy policy

EDCS has no accounts, analytics or tracking, and never sends personal data or
game files. It only talks to three services:

- **[Spansh](https://spansh.co.uk)**, for everything it shows: the searches
  you run (reference system, filters, system names you look up), live checks
  of the systems in your results, and a re-check of your last session's
  systems when you reopen it.
- **[Raven Colonial](https://ravencolonial.com)**, to download its public list
  of published system nicknames (one small file, at most once every two
  days), and to look up the architect and structures of a system you select
  or refresh. Only that system's ID is sent, and each answer is reused for 12
  hours.
- **GitHub**, to ask at start-up whether a newer EDCS release exists, to
  download it if you choose to update, and once after an update to fetch
  what's new in it. You can turn these off under **About**. EDCS also
  downloads its list of systems that are recently claimed, or that the game
  won't let anyone colonise, from GitHub: at start-up, every six hours while it's open, and when you press
  **Check now**. That is one small file and sends nothing. See GitHub's
  [privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).

Like any website, each sees your IP address and EDCS's version number. Links to
Spansh, Inara, EDSM, Raven Colonial and Ko-fi open in your browser only when
you click them. Your settings, session and saved searches stay on your computer,
and so does a cache of system data from Spansh (see below).

## Support EDCS

EDCS is free, and every feature will stay that way. If it helped you find a
good system and you'd like to say thanks, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/beastbat). Tips are entirely
optional.

## License

EDCS is free software under the
[GNU General Public License v3.0 or later](LICENSE) (GPL-3.0-or-later). See
[NOTICE](NOTICE) for the copyright line and one added term: a modified version
must use its own name and icon rather than EDCS's.

The release builds also include Python, Tcl/Tk and a few Python packages under
their own licences. Their licence texts ship inside each build (**About >
Third-party licences**), generated by `make_notices.py`.

## Credits

EDCS stands on the work of the colonisation community:

- System data comes from [Spansh](https://spansh.co.uk).
- The tourist beacon systems come from the
  [Elite Dangerous Wiki](https://elite-dangerous.fandom.com/wiki/Tourist_Beacon)'s
  beacon list, plus any beacon players have logged on Spansh since.
- The crashed ship sites, abandoned settlements and the beacons the wiki
  misses come from [eddb2](https://eddb2.io).
- The recent claims, generation ships, listening posts and beacon signals are found in the EDDN archives of
  [Elite Dangerous Galaxy Data](https://edgalaxydata.space).
- Nebula positions were measured from the systems named after each nebula on
  Spansh.
- Ground-slot estimates and the Raven comparisons follow
  [Raven Colonial](https://ravencolonial.com), which also publishes the system
  nicknames EDCS shows.
- Economy rules, purposes and supply setups follow CMDR Dubior's
  [Advanced Colonization Guide](https://docs.google.com/document/d/1XI4z6Q9wFjBFk0mH3bdl33nw3df18pvUYXXGtVfSXbI/),
  [Supply System Guide](https://docs.google.com/document/d/1SL45xutvD8l5U6Flv-fEyGCLQUywXXlXhjBW99XwPJM/)
  and [ED Colonization Economic Effects](https://docs.google.com/spreadsheets/d/1Cu6we6PUmyRrmKr-XDgeWoRuxR9uV6L8-5afxoKvkO8/)
  sheet.
- How far apart supply stations can be follows CMDR Gronkulous's
  [Guide to Hub Building](https://docs.google.com/document/d/1ykdefd-CZkPSrXnXK97KmjHiuAFFJ-EQK1c8tzeqOGQ/).

## Special thanks

- **CMDR Dubior**, for his colonisation guides and the in-game research
  behind them, and for reviewing how EDCS rates systems and pointing it at
  the right sources.
- **CMDR Gronkulous**, for his Guide to Hub Building.

---

EDCS is a fan-made tool and isn't affiliated with or endorsed by Frontier
Developments. Elite Dangerous is a trademark of Frontier Developments plc.
