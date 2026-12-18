# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""What building a bridge route takes: cargo, claim fees and the rules.

Figures, checked December 2026:
  * Outpost primary port: 21,835 t, the same fixed cargo list for every
    outpost variant since the late-2025 change that removed random amounts
    (Raven Colonial's haul costs; CMDR Dubior's Advanced Colonization Guide).
  * Claim fee: about 25 M cr, not refunded. Frontier only says it varies;
    every current community guide gives 25 M for an outpost claim.
  * Fleet carrier: 25,000 t, so one outpost is one carrier load.
  * Beacon within 24 h of the claim (Frontier 4.1.0.0 notes).
  * About 4 weeks to finish the primary port (community figure; Frontier
    says only "a fixed period of time").
  * Cancelling loses the delivered cargo (4.2.1.0 notes).
  * A completed port's new claims are held for its architect for 30 minutes,
    then for the architect's squadron until 24 h have passed (4.2.1.2,
    4.2.2.0 notes).
  * Outposts only have medium landing pads.
  * A new colony's controlling faction is the one controlling the station
    the claim was bought at, so it carries down a bridge chain.
"""

from __future__ import annotations

OUTPOST_TONNES = 21835
CLAIM_FEE_CR = 25_000_000
CARRIER_TONNES = 25000


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def credits(cr: int) -> str:
    if cr >= 1_000_000_000:
        return f"{cr / 1_000_000_000:.3g} bn cr"
    return f"{cr / 1_000_000:,.0f} M cr"


def totals(count: int) -> str:
    """One line: what the bridges cost (the target's own claim is extra)."""
    return (f"{_plural(count, 'bridge outpost')} · {count * OUTPOST_TONNES:,} t of "
            f"cargo · about {credits(count * CLAIM_FEE_CR)} in claim fees · one "
            "fleet-carrier load each")


def per_outpost() -> str:
    return (f"Each outpost takes {OUTPOST_TONNES:,} t, whichever outpost type you "
            f"pick, and its claim about {credits(CLAIM_FEE_CR)}. The target's own "
            "claim and port come on top. They're built one after another: the next "
            "claim is only sold once an outpost is finished.")


def checklist() -> list[str]:
    """The rules that catch people out on a bridge chain, in the order they
    come up."""
    return [
        "Join a squadron before the first claim; a squadron of just you works. "
        "When an outpost is finished, claims bought from it are kept for you "
        "for 30 minutes, then for your squadron until a full day has passed.",
        "Deploy the beacon within 24 hours of each claim, or the claim lapses, "
        "the fee is lost and the system opens up to everyone again.",
        "Finish each outpost within about 4 weeks. If it fails or you cancel, "
        "the claim fee and everything delivered are lost.",
        "Outposts only have medium landing pads: buy the next claim there in "
        "a ship that fits.",
        "The faction running the station where you buy the first claim also "
        "starts out running every system in the chain, target included.",
    ]
