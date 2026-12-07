"""What Gear2429's catalog builders share: reading a part's pitch, teeth, width, bore and material from its name, and placing a belt,
chain or gear part in WCP's tree.  Used by build_ttb_am.py and build_all.py."""
import re

B = "Belts, Chain & Gears"
# HXL (WCP, 2026) only where the name says the part's bore or ID is HXL: "1/2" Hex ID x HXL OD" is a 1/2" hex bore, and
# "0.750" ID x HXL x .375" WD" sleeves are round inside.
BORES = [(r"\bHXL\s*(?:Bore|ID)\b", "HXL"), (r"MAXSpline", "MAXSpline"), (r"Spline\s*XS", "SplineXS"), (r"Spline\s*XL", "SplineXL"), (r"Kraken", "Kraken spline"),
         (r"Falcon", "Falcon spline"), (r'1/2"\s*(?:Rounded\s*)?Hex|1/2\s*in\.?\s*(?:Rounded\s*)?Hex|0\.50?0?\s*in\.?\s*(?:Rounded\s*)?Hex|500 Hex', '1/2" hex'),
         (r'3/8"\s*(?:Rounded\s*)?Hex|3/8\s*in\.?\s*Hex|0\.375\s*in\.?\s*Hex|375 Hex', '3/8" hex'), (r"8\s*mm\s*Hex", "8mm hex"),
         (r"0\.5\s*in\.?\s*Key|1/2\s*in\.?\s*Key", '1/2" key'), (r"8\s*mm\s*Key", "8mm key"), (r"\bCIM\b", "CIM key"),
         (r"0\.875\s*in\.?\s*Round", '0.875" round'), (r"1\.125\s*in\.?\s*Round|Bearing Bore", '1.125" bearing'),
         (r"0\.5\s*in\.?\s*Round|1/2\s*in\.?\s*Round|1/2\"\s*Round", '1/2" round'), (r"0\.375\s*in\.?\s*Round", '3/8" round'),
         (r"0\.250?\s*in\.?\s*Round|1/4\s*in\.?\s*Round", '1/4" round'), (r"0\.1875\s*in\.?\s*Round", '3/16" round'),
         (r"0\.125\s*in\.?\s*Round|1/8\s*in\.?\s*Round", '1/8" round'), (r"8\s*mm\s*(?:Round|Bore)", "8mm round"),
         (r"6\s*mm\s*D\b", "6mm D"), (r"5\s*mm\s*Round", "5mm round"), (r"\bDD\b", "DD"), (r"Nub", "nub"), (r"Servo", "servo spline"),
         (r"\bNEO\b", "NEO")]
PROFILES = [(r"GT2|GT3", "GT2 3mm"), (r"HTD|5\s*mm\s*Pitch|\b5M\b", "HTD 5mm"), (r"RT25", "RT25"), (r"#25|\b25 Series|\b25H?\s+Chain", "#25 chain"),
            (r"#35|\b35 Series|\b35H?\s+Chain", "#35 chain"), (r"8\s*mm\s*Pitch", "8mm chain"),(r"\b10\s*DP\b", "10DP"), (r"\b32\s*DP\b", "32DP"), (r"\b48\s*DP\b", "48DP"), (r"\b20\s*DP\b", "20DP"),
            (r"Polybelt|Round Belt", "round belt")]


def fields(name: str) -> dict:
    t = re.search(r"\b(\d{1,3})\s*(?:t|T|Tooth|tooth|Teeth)\b", name)
    w = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*Wide", name)
    mod = re.search(r"(\d(?:\.\d+)?)\s*Module", name)
    part = ("belt" if re.search(r"\bBelt", name) else "pulley" if "Pulley" in name else "sprocket" if "Sprocket" in name
            else "chain" if re.search(r"Chain|Link", name) else "gear" if re.search(r"Gear|Pinion", name) else "")
    prof = next((v for r, v in PROFILES if re.search(r, name)), "") or (f"{mod[1]} module" if mod else "")
    return {"profile": prof, "teeth": int(t[1]) if t else None, "width": f"{w[1]}mm" if w else "",
            "bore": next((v for r, v in BORES if re.search(r, name)), ""),
            "material": next((m for m in ("Aluminum", "Steel", "Bronze", "Brass", "Plastic", "Polycarbonate", "Nylon", "Nitrile") if m.lower() in name.lower()), ""),
            "part": part}


def place(name: str, f: dict) -> tuple[str, str]:
    """(group, type) in the WCP tree."""
    n = name.lower()
    if f["part"] in ("belt", "pulley"):
        if f["profile"] == "GT2 3mm":
            return "Belts & Pulleys", "GT2 Pulleys & Belts"
        if f["profile"] == "round belt":
            return "Belts & Pulleys", "Round Belts & Cord"
        return "Belts & Pulleys", "HTD Belts" if f["part"] == "belt" else "HTD Pulleys"
    if f["part"] == "sprocket":
        return "Sprocket & Chain", "Sprockets"
    if f["part"] == "chain":
        return "Sprocket & Chain", "Roller Chain"
    if re.search(r"bevel|miter|worm|dog|turntable|ratchet|planet", n):
        return "Specialty Gears", "Bevel & Shifting Gears"
    if f["profile"] in ("32DP", "48DP", "10DP") or "module" in f["profile"] and not re.search(r"falcon|kraken|spline", n):
        return "Specialty Gears", "10DP & 32DP Gears"
    if re.search(r"pinion|hardware kit|falcon|kraken|spline\s*xs|lantern", n) or f["bore"] in ("8mm round", "8mm key", "CIM key", "NEO", "nub"):
        return "Gears", "Motor Gears"
    if f["bore"] == "HXL":
        return "Gears", "HXL Bore Gears"
    if "hex" in f["bore"]:
        return "Gears", "Hex Bore Gears"
    return "Gears", "Round Bore Gears"


def opt_text(name: str, value: str) -> str:
    n = name.lower()
    if n in ("tooth count", "number of teeth"):
        if re.search(r"tooth", value, re.I):                # ThriftyBot already says "12 Tooth"
            return value
        m = re.match(r"(\d+)\s*(.*)", value)
        return f"{m[1]} Tooth{(' ' + m[2]) if m[2] else ''}" if m else value
    if n == "bore":
        return f"{value} Bore"
    if value.lower() in ("yes", "no"):                     # "Weight Relieved: Yes" -> "Weight Relieved"; a No says nothing
        return name if value.lower() == "yes" else ""
    return value
