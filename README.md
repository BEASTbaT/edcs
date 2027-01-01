<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.png">
    <img src="docs/logo.png" alt="EDCS logo: a ringed planet with an orange star" width="260">
  </picture>
</p>

# EDCS: Elite Dangerous Colonization Scout

**Find a system worth claiming, and work out how to get there.**

EDCS finds empty systems you can still colonise, ranks them by what they'd be
like to build in, and plans the bridges to reach the far ones. It's free, and
you don't need a login or an account.

**[Download for Windows](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-windows-x64.exe)** · **[Download for Linux](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-linux-x86_64.AppImage)** · [User guide](docs/GUIDE.md)

![EDCS showing bridge targets ranked by Scenic home base, and a planned route to the selected system](docs/screenshot.png)

## What it does

- **[Finds what you can claim today.](docs/GUIDE.md#direct-claims)** Taken, locked and
  blocked systems are left out, including recent claims Spansh doesn't show yet.
- **[Plans bridges to the rest.](docs/GUIDE.md#bridge-targets)** You get an actual chain
  of systems to claim, with a build plan and names ready to paste.
- **[Searches for what you want.](docs/GUIDE.md#must-haves)** Earth-likes, landable worlds
  with an atmosphere, black holes, a huge planet fixed in the sky and many more.
- **[Ranks for a purpose.](docs/GUIDE.md#build-for-a-purpose)** Refinery, high tech,
  tourism, a home with a view and others.
- **[Watches your targets.](docs/GUIDE.md#watch-your-targets)** It tells you if someone
  claims your system, or a bridge on the way.
- **[Finds systems nobody has reported.](docs/GUIDE.md#exploration-unreported-systems)**
  The Exploration page lists star systems you could be the first to visit.
- **[Snipes Stratum Tectonicas.](docs/GUIDE.md#exobiology-stratum-tectonicas-sniper)** The
  Exobiology page lists worlds likely to have this life form, worth about 95 million
  credits when you're the first to set foot there.

| Your results in 3D | Unreported Systems Finder | Stratum Tectonicas Sniper |
|---|---|---|
| ![The map in 3D view, with lines showing how far above or below each system sits](docs/map.png) | ![The Exploration page with its list of unreported systems](docs/exploration.png) | ![The Exobiology page with its list of worlds likely to have Stratum Tectonicas](docs/exobiology.png) |

## Download

| Platform | Download |
|---|---|
| Windows 10/11 (64-bit) | [**EDCS-windows-x64.exe**](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-windows-x64.exe) |
| Linux (x86-64) | [**EDCS-linux-x86_64.AppImage**](https://github.com/BEASTbaT/edcs/releases/latest/download/EDCS-linux-x86_64.AppImage) |

It's a single file, so there's nothing to install.

- **Windows:** double-click it. SmartScreen may warn you the first time,
  because the file isn't code-signed. Choose **More info**, then **Run anyway**.
- **Linux:** make it executable (`chmod +x EDCS-linux-x86_64.AppImage`) and run
  it. It needs FUSE, which most distros already have.

EDCS tells you when there's a new version.
[Updating and removing](docs/GUIDE.md#updating-and-removing)

## Before you fly

- **Check the galaxy map first.** Claims are first come, first served, and a
  new one can take a while to show up in community data.
- **Start about 150 LY out.** Near Sol, nearly everything you can claim is gone.

## Support EDCS

<p align="center">
  EDCS is free, and every feature will stay that way.<br>
  If it helped you find a good system, you can buy me a coffee. Tips are entirely optional.
</p>
<p align="center">
  <a href="https://ko-fi.com/beastbat"><img src="docs/kofi.png" alt="Support me on Ko-fi" width="260"></a>
</p>

## Privacy policy

EDCS has no accounts, analytics or tracking, and never sends personal data or
game files. It only talks to Spansh, Raven Colonial and GitHub.

<details>
<summary><b>What it asks each of them, and when</b></summary>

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
and so does a cache of system data from Spansh (at most 50 MB).

</details>

## License

EDCS is free software under the
[GNU General Public License v3.0 or later](LICENSE) (GPL-3.0-or-later). See
[NOTICE](NOTICE) for the copyright line and one added term: a modified version
must use its own name and icon rather than EDCS's.

The release builds also include Python, Tcl/Tk and a few Python packages under
their own licences. Their licence texts ship inside each build (**About >
Third-party licences**), generated by `tools/make_notices.py`.

Want to run or build it yourself? See
[Running from source](docs/GUIDE.md#running-from-source).

## Credits

EDCS stands on the work of the colonisation community:

- System data comes from [Spansh](https://spansh.co.uk).
- The Stratum Tectonicas Sniper follows the
  [Stratum sniping guide](https://wanderer-toolbox.com/routes/stratum-sniping/)
  on Wanderer's Toolbox.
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
