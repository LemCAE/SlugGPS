"""Campaign IDs and story-region tables from Rain World's SlugcatStats v1.11.8."""

BASE = {"white": "White", "yellow": "Yellow", "red": "Red", "night": "Night"}
DLC = {"gourmand": "Gourmand", "artificer": "Artificer", "rivulet": "Rivulet",
       "spear": "Spear", "saint": "Saint", "inv": "Inv"}
WATCHER = {"watcher": "Watcher"}

# Chinese label, English label, cached map-symbol key, campaign type.
SLUGCATS = {
    "white": ("求生者", "Survivor", "white", "story"),
    "yellow": ("僧侣", "Monk", "yellow", "story"),
    "red": ("猎手", "Hunter", "red", "story"),
    "night": ("夜猫", "Nightcat", "nightcat", "alternate"),
    "gourmand": ("饕餮", "Gourmand", "gourmand", "story"),
    "artificer": ("工匠", "Artificer", "artificer", "story"),
    "rivulet": ("溪流", "Rivulet", "rivulet", "story"),
    "spear": ("矛大师", "Spearmaster", "spear", "story"),
    "saint": ("圣徒", "Saint", "saint", "story"),
    "inv": ("索凡希尔", "Sofanthiel / Inv", "Inv", "hidden"),
    "watcher": ("守望者", "The Watcher", "watcher", "story"),
}
ALIASES = {
    "survivor": "white", "monk": "yellow", "hunter": "red", "nightcat": "night",
    "spearmaster": "spear", "sofanthiel": "inv", "thewatcher": "watcher", "the watcher": "watcher",
}
STANDARD = "SU HI DS CC GW SH SL SI LF UW SS SB".split()
STANDARD_DLC = [*STANDARD[:6], "VS", *STANDARD[6:]]
STORY = {
    "gourmand": [*STANDARD_DLC, "OE"],
    "artificer": "SU HI DS CC GW SH VS LM SI LF UW SS SB LC".split(),
    "rivulet": "SU HI DS CC GW SH VS SL SI LF UW RM SB MS".split(),
    "spear": "SU HI DS CC GW SH VS LM SI LF UW SS SB DM".split(),
    "saint": "SU HI UG CC GW VS CL SL SI LF SB HR".split(),
    "watcher": "WSKA WSKB WRFA WRRA WPGA WARF WSKD WMPA WTDA WTDB WARG WARD WBLA WARE WRFB WSKC WVWA WVWB WARB WARC WPTA WARA WAUA WORA".split(),
}
OPTIONAL = {
    "white": ["OE", "MS"], "yellow": ["OE", "MS"], "red": ["MS"], "saint": ["MS"], "gourmand": ["MS"],
    "watcher": "HI SU CC SH WHIR WSUR WDSR WGWR WSSR".split(),
}


def canonical_campaign(value):
    name = value.strip().casefold()
    return ALIASES.get(name, name)


def map_choice(campaign, variant=None):
    name = canonical_campaign(campaign or "")
    if name == "watcher":
        return "watcher"
    if name in DLC or (name in BASE and variant == "downpour"):
        return f"downpour-{name}"
    return name if name in BASE else None


def region_groups(map_id):
    campaign = map_id.split("-")[-1]
    if map_id == "watcher" or map_id.startswith("downpour-"):
        return STORY.get(campaign, STANDARD_DLC), OPTIONAL.get(campaign, ())
    return STANDARD, ()
