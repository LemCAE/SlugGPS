"""Source-verified Slugcat capability profiles from Rain World v1.11.8.

All numeric constants are extracted from local decompiled files under
`runtime/research/phase2/api-SlugcatStats.cs` and
`runtime/research/phase3/api-Player.cs` (not distributed in this repo).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CapabilityProfile:
    """Movement & physical parameters for a Slugcat configuration."""

    profile_id: str
    runspeed_fac: float = 1.0
    body_weight_fac: float = 1.0
    pole_climb_speed_fac: float = 1.0
    corridor_climb_speed_fac: float = 1.0
    throwing_skill: int = 1
    lungs_fac: float = 1.0
    buoyancy: float = 0.95
    swim_boost_cost: float = 0.18
    swim_boost_force: float = 3.0
    swim_boost_cooldown: int = 20
    # Body geometry (Player.cs L4640-4645, L4122)
    chunk0_rad: float = 9.0
    chunk1_rad: float = 8.0
    chunk_distance: float = 17.0
    # World & player physics defaults (Player.cs L4658-4664, Room.cs L324)
    gravity: float = 0.9
    room_gravity: float = 1.0
    air_friction: float = 0.999
    surface_friction: float = 0.5
    bounce: float = 0.1
    water_friction: float = 0.96
    # Fall thresholds (Player.cs L6532-6533)
    fall_stun_speed: float = 35.0
    fall_death_speed: float = 60.0
    # Variant override flags in Player.cs
    is_rivulet: bool = False
    is_gourmand: bool = False
    is_slugpup: bool = False
    pain_jumps: bool = False
    gourmand_exhausted: bool = False
    malnourished: bool = False
    can_throw_spear_boost: bool = True
    notes: str = ""


# Reference: SlugcatStats.cs L168-325 & Player.cs L4640-4665, L6532-6533
PROFILES: dict[str, CapabilityProfile] = {
    "white": CapabilityProfile(
        profile_id="white",
        throwing_skill=1,
        notes="Survivor baseline (SlugcatStats.Name.White)",
    ),
    "yellow": CapabilityProfile(
        profile_id="yellow",
        body_weight_fac=0.95,
        lungs_fac=1.2,  # 0.8 when MMF.cfgMonkBreathTime is enabled
        throwing_skill=0,
        notes="Monk (SlugcatStats.Name.Yellow); throwingSkill=0 affects spear speed/damage, not ThrowObject recoil",
    ),
    "red": CapabilityProfile(
        profile_id="red",
        runspeed_fac=1.2,
        body_weight_fac=1.12,
        pole_climb_speed_fac=1.25,
        corridor_climb_speed_fac=1.2,
        throwing_skill=2,
        notes="Hunter (SlugcatStats.Name.Red)",
    ),
    "gourmand": CapabilityProfile(
        profile_id="gourmand",
        body_weight_fac=1.35,
        pole_climb_speed_fac=0.8,
        corridor_climb_speed_fac=0.86,
        throwing_skill=2,
        fall_stun_speed=40.0,
        fall_death_speed=80.0,
        is_gourmand=True,
        notes="Gourmand; higher fall tolerance (40/80), spear throw causes exhaustion & recoil roll",
    ),
    "rivulet": CapabilityProfile(
        profile_id="rivulet",
        runspeed_fac=1.75,
        body_weight_fac=0.95,
        pole_climb_speed_fac=1.8,
        corridor_climb_speed_fac=1.6,
        throwing_skill=1,
        lungs_fac=0.15,
        buoyancy=0.90,
        swim_boost_cost=0.025,
        swim_boost_cooldown=10,
        is_rivulet=True,
        notes="Rivulet; enhanced jump, wall-jump, pounce, pole-skip, swim boost",
    ),
    "artificer": CapabilityProfile(
        profile_id="artificer",
        runspeed_fac=1.2,
        body_weight_fac=1.12,
        pole_climb_speed_fac=1.25,
        corridor_climb_speed_fac=1.2,
        throwing_skill=2,
        swim_boost_cost=0.015,
        swim_boost_force=6.0,
        notes="Artificer; baseline movement matches Hunter plus explosive double-jump (not modeled in base templates)",
    ),
    "spear": CapabilityProfile(
        profile_id="spear",
        runspeed_fac=1.2,
        body_weight_fac=0.85,
        pole_climb_speed_fac=1.25,
        corridor_climb_speed_fac=1.2,
        throwing_skill=2,
        notes="Spearmaster; baseline movement matches Hunter plus dual-wield & infinite spears",
    ),
    "saint": CapabilityProfile(
        profile_id="saint",
        throwing_skill=0,
        can_throw_spear_boost=False,  # Spears redirect to TossObject in story mode (Player.cs L11254)
        notes="Saint; cannot spear-throw boost (rocks still work), plus Tongue grapple",
    ),
    "watcher": CapabilityProfile(
        profile_id="watcher",
        throwing_skill=1,
        lungs_fac=0.8,
        notes="Watcher; baseline movement matches White, plus camo/levitation at high ripple",
    ),
    "sofanthiel": CapabilityProfile(
        profile_id="sofanthiel",
        throwing_skill=0,
        notes="Sofanthiel (Inv/Enot) outside CC; default stats with throwingSkill=0",
    ),
    "sofanthiel_cc_pain": CapabilityProfile(
        profile_id="sofanthiel_cc_pain",
        throwing_skill=0,
        pain_jumps=True,
        notes="Sofanthiel in CC non-gate/non-shelter rooms where Player.PainJumps == true",
    ),
    "slugpup": CapabilityProfile(
        profile_id="slugpup",
        runspeed_fac=0.8,
        body_weight_fac=0.65,
        pole_climb_speed_fac=0.8,
        corridor_climb_speed_fac=0.8,
        throwing_skill=0,
        lungs_fac=0.8,
        chunk_distance=12.0,  # Player.setPupStatus(true), Player.cs L4122
        is_slugpup=True,
        notes="Slugpup base stats (isPup=true); NPCStats adds per-seed variance in real game",
    ),
    "malnourished": CapabilityProfile(
        profile_id="malnourished",
        runspeed_fac=0.875,
        body_weight_fac=0.9,
        pole_climb_speed_fac=0.8,
        corridor_climb_speed_fac=0.86,
        throwing_skill=0,
        malnourished=True,
        notes="Default malnourished (starving) override from SlugcatStats.cs L318-323",
    ),
}
