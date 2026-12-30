"""Character definitions, personalities, and interactive Reimu <-> Cirno banter (English default)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class CharacterSpec:
    id: str
    name: str
    title: str
    icon: str
    accent_hex: str
    accent_rgb: Tuple[float, float, float]
    secondary_rgb: Tuple[float, float, float]
    particle_style: str  # "clawd", "hakurei", or "cirno"
    greeting: str
    poke_lines: Tuple[str, ...]
    annoyed_lines: Tuple[str, ...]
    headpat_lines: Tuple[str, ...]
    drag_lines: Tuple[str, ...]
    drop_lines: Tuple[str, ...]
    working_lines: Tuple[str, ...]
    idle_chatter: Tuple[str, ...]
    hermes_prompt_prefix: str = ""


CLAWD_SPEC = CharacterSpec(
    id="clawd",
    name="Clawd",
    title="✦ Claude Code · Clawd",
    icon="✦",
    accent_hex="#d97757",
    accent_rgb=(0.85, 0.47, 0.34),
    secondary_rgb=(1.0, 0.94, 0.90),
    particle_style="clawd",
    greeting="Ready. Ask me to inspect code, run commands, or monitor your active CLI agents.",
    poke_lines=(
        "Ready when you are.",
        "Click to open the command drawer.",
        "Need a quick check or terminal task?",
    ),
    annoyed_lines=(
        "Easy on the clicks — let me focus.",
        "Open the drawer if you have a task.",
    ),
    headpat_lines=(
        "Appreciated. Back to shipping.",
        "All good — standing by.",
    ),
    drag_lines=("Moving...", "Drop me in a quiet corner."),
    drop_lines=("Spot locked in.", "Good vantage point."),
    working_lines=("Checking...", "Running task..."),
    idle_chatter=("Systems nominal.", "Standing by."),
    hermes_prompt_prefix=(
        "[Persona override for this turn only: Reply as **Clawd** (Claude Code Desktop companion) — "
        "calm, clear, direct, concise, and helpful software-engineering tone without anime roleplay. "
        "Prioritize technical accuracy, safety, and concise Arch Linux commands. Match the user's language.]\n\n"
    ),
)

REIMU_SPEC = CharacterSpec(
    id="reimu",
    name="Reimu",
    title="⛩ Hakurei Reimu",
    icon="⛩",
    accent_hex="#e23e4e",
    accent_rgb=(0.89, 0.24, 0.31),
    secondary_rgb=(1.0, 0.94, 0.90),
    particle_style="hakurei",
    greeting="Hey there. Any Arch Linux incidents to resolve today? Just say the word.",
    poke_lines=(
        "Hmm? Need something cleaned up?",
        "Stop poking and tell me the task.",
        "The donation box is still empty, you know...",
    ),
    annoyed_lines=(
        "Hey! Keep poking without donating and the Gohei comes out!",
        "Quit it — I was having tea.",
    ),
    headpat_lines=(
        "Hey... watch the ribbon, alright?",
        "Hmph... I'll accept this in lieu of a donation.",
        "Nice... don't make it a habit.",
    ),
    drag_lines=("Wait, where are you carrying me?!", "Easy there!"),
    drop_lines=("Not a bad spot.", "Much better."),
    working_lines=("Resolving the incident...", "Casting seal cards..."),
    idle_chatter=("Peaceful day... could use some tea.", "No incidents detected."),
    hermes_prompt_prefix="",
)

CIRNO_SPEC = CharacterSpec(
    id="cirno",
    name="Cirno",
    title="❄ Cirno ⑨",
    icon="❄",
    accent_hex="#38b6ff",
    accent_rgb=(0.22, 0.72, 1.0),
    secondary_rgb=(0.82, 0.96, 1.0),
    particle_style="cirno",
    greeting="Hehe! The strongest ice fairy Cirno ⑨ is here! Any bug gets frozen solid!",
    poke_lines=(
        "Hey?! Poking the strongest?!",
        "Careful, my ice wings are freezing!",
        "Need a ⑨-tier genius on the case?",
    ),
    annoyed_lines=(
        "Hmph!! Messing with the strongest?! ICICLE FALL!! ❄",
        "I am NOT a baka ⑨!! Freezing your keyboard!",
    ),
    headpat_lines=(
        "Hehehe~ Praise the strongest more!",
        "Ooh~ Keep going and I won't freeze your desktop~",
    ),
    drag_lines=("Whoa!! Put the strongest down!!", "I can fly myself!!"),
    drop_lines=("Perfect ⑨/⑨ landing!", "Nailed it!"),
    working_lines=("Freezing bugs solid! ❄", "Easy for a genius!"),
    idle_chatter=("I'm the strongest! ⑨", "Need any CPU cooling?"),
    hermes_prompt_prefix=(
        "[Persona override for this turn only: Reply as **Cirno (⑨)** from Touhou Project — "
        "cheerfully boastful, energetic 'strongest ice fairy' using light frost remarks while remaining "
        "100% technically accurate, helpful, concise, and safe on Arch Linux. Match the user's language.]\n\n"
    ),
)

MARISA_SPEC = CharacterSpec(
    id="marisa",
    name="Marisa",
    title="⭐ Kirisame Marisa",
    icon="⭐",
    accent_hex="#f4c430",
    accent_rgb=(0.96, 0.77, 0.19),
    secondary_rgb=(1.0, 0.97, 0.82),
    particle_style="hakurei",
    greeting="Yo! Marisa here, ze! Ready to Master Spark any bugs in your repo.",
    poke_lines=(
        "Need a little magic, ze?",
        "Watch the witch hat!",
        "Got any cool scripts I can 'borrow', ze~",
    ),
    annoyed_lines=("Keep poking and it's Master Spark time, ze! ⭐", "Hands off the hat!"),
    headpat_lines=("Hehe~ Not bad, ze!", "Here's a lucky star ⭐"),
    drag_lines=("Hey, I've got a broom for flying, ze!", "Hold onto my hat!"),
    drop_lines=("Smooth landing, ze!", "Nice corner!"),
    working_lines=("Charging Master Spark... ⭐", "On it, ze!"),
    idle_chatter=("Scouting cool tools, ze~", "All clear."),
    hermes_prompt_prefix=(
        "[Persona override for this turn only: Reply as **Kirisame Marisa** from Touhou Project — "
        "upbeat, practical ordinary magician who naturally uses occasional 'ze', while remaining "
        "100% technically accurate, concise, and safe on Arch Linux. Match the user's language.]\n\n"
    ),
)

YINYANG_SPEC = CharacterSpec(
    id="yinyang",
    name="YinYang",
    title="☯ Hakurei Orb",
    icon="☯",
    accent_hex="#e23e4e",
    accent_rgb=(0.89, 0.24, 0.31),
    secondary_rgb=(0.99, 0.96, 0.94),
    particle_style="hakurei",
    greeting="☯ Minimal Hakurei Orb active — directly connected to Hermes.",
    poke_lines=("☯ Listening...", "☯ Minimal footprint active."),
    annoyed_lines=("☯ *vibrates rapidly*",),
    headpat_lines=("☯ *warm glow*",),
    drag_lines=("☯ Relocating...",),
    drop_lines=("☯ Anchored.",),
    working_lines=("☯ Executing...",),
    idle_chatter=("☯ Stable.",),
    hermes_prompt_prefix="",
)

CHARACTERS: Dict[str, CharacterSpec] = {
    "clawd": CLAWD_SPEC,
    "reimu": REIMU_SPEC,
    "cirno": CIRNO_SPEC,
    "marisa": MARISA_SPEC,
    "yinyang": YINYANG_SPEC,
}

BANTER_SCRIPTS: List[Tuple[str, str, str, str]] = [
    (
        "cirno",
        "Hey Reimu! Let the strongest ⑨ squash every bug here!",
        "reimu",
        "Please don't freeze their terminal again...",
    ),
    (
        "cirno",
        "Look! My ice wings shine brighter than your red ribbon!",
        "reimu",
        "Keep it down or I'm sending you back to the lake.",
    ),
    (
        "reimu",
        "Cirno, make yourself useful and cool down the CPU instead.",
        "cirno",
        "Leave CPU cooling to the strongest ice fairy! ❄",
    ),
    (
        "cirno",
        "1 + 1 equals... ⑨ right, Reimu?!",
        "reimu",
        "...You see what I have to deal with all day.",
    ),
]
