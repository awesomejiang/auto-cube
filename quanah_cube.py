import ctypes
import json
import os
import random
import re
import shutil
import sys
import threading
import time
import unicodedata
from ctypes import wintypes
from difflib import SequenceMatcher, get_close_matches
from functools import lru_cache
from itertools import permutations, product
from pathlib import Path

from PIL import Image, ImageChops, ImageGrab, ImageOps, ImageStat
import pytesseract

KEY_INTERVAL = 0.20
KEY_JITTER = 0.04
TIMEOUT = 20.0
REF_WIDTH, REF_HEIGHT = 2048, 1111
REGIONS = {
    "dialog": (680, 340, 1370, 735),
    "left": (695, 711, 960, 761),
    "right": (1080, 711, 1355, 761),
    "after_lines": (1030, 500, 1435, 711),
    "reset": (820, 938, 1230, 1080),
}
# Offsets from the BEFORE label at a 488-pixel BEFORE–AFTER separation.
COMPARISON_REGIONS = {
    "before_rank": (118, 48, 294, 88),
    "after_rank": (606, 48, 782, 88),
    "left_cp_label": (78, 339, 400, 379),
    "right_cp_label": (573, 339, 902, 379),
    "left": (36, 381, 373, 434),
    "right": (558, 380, 826, 439),
    "after_1": (536, 138, 894, 177),
    "after_2": (536, 187, 894, 227),
    "after_3": (536, 235, 894, 275),
    "reset": (382, 672, 526, 724),
}
FLAME_REGIONS = {
    "banner": (219, -99, 730, -43),
    "left_cp_label": (80, 641, 390, 687),
    "right_cp_label": (568, 641, 878, 687),
    "left": (61, 686, 350, 747),
    "right": (547, 686, 836, 747),
    "reset": (379, 910, 548, 962),
}
FAILURE = "failure"
RESULT = "result"
stop_requested = threading.Event()
COOLDOWN_LABEL = r"(?:all )?(?:skill )?cool\s*downs?(?: reduc(?:e|tion))?"
COOLDOWN_NAMES = ("cooldown", "cool down", "skill cooldown", "skill cooldowns",
                  "all skill cooldowns", "cooldown reduction", "skill cooldown reduction")
COOLDOWN_SECONDS = {"CD1": 1, "CD2": 2}
STAT_THRESHOLDS = {
    **{stat: (9, 10, 12, 13) for stat in ("STR", "DEX", "INT", "LUK")},
    "ALL": (6, 7, 9, 10),
}
THRESHOLD_TARGETS = {
    f"{stat}{minimum}": (stat, minimum)
    for stat, minimums in STAT_THRESHOLDS.items()
    for minimum in minimums
}
CUSTOM_STAT_TARGET = re.compile(r"(STR|DEX|INT|LUK)>([0-9]{1,3})(?:\.([0-9]))?")
STAT_PERCENT_SCALE = 100


def stat_target_minimum(choice):
    if choice in THRESHOLD_TARGETS:
        stat, minimum = THRESHOLD_TARGETS[choice]
        return stat, minimum * STAT_PERCENT_SCALE
    match = CUSTOM_STAT_TARGET.fullmatch(choice)
    if match:
        stat, whole, tenth = match.groups()
        return stat, int(whole) * STAT_PERCENT_SCALE + int(tenth or 0) * 10 + 1
    return None
POTENTIAL_TYPES = {
    "STR": r"str",
    "DEX": r"dex",
    "INT": r"int",
    "LUK": r"luk",
    "ALL": r"all stats?",
    "ATT": r"att(?:ack(?: power)?)?",
    "MATT": r"m\.?\s?att(?:ack)?|magic (?:att(?:ack)?(?: power)?|power)",
    "HP": r"(?:max )?hp",
    "MP": r"(?:max )?mp",
    "DEF": r"def(?:ense)?",
    "BOSS": r"(?:damage (?:on|to) )?boss(?: monster(?:s)?(?: damage)?| damage)?",
    "IED": r"ignores? (?:monster |enemy )?def(?:ense)?",
    "DMG": r"(?:total )?damage",
    "CRIT": r"critical (?:hit )?rate",
    "CRITDMG": r"critical damage",
    "DROP": r"item drop rate",
    "MESO": r"mesos? (?:obtained|acquisition(?: rate)?)",
    "CD1": COOLDOWN_LABEL,
    "CD2": COOLDOWN_LABEL,
}
POTENTIAL_LABELS = {
    "ALL": ("all stat", "all stats"),
    "ATT": ("att", "attack", "attack power"),
    "MATT": ("matt", "m.att", "m.attack", "magic att", "magic attack", "magic attack power", "magic power"),
    "HP": ("hp", "max hp"),
    "MP": ("mp", "max mp"),
    "DEF": ("def", "defense"),
    "BOSS": ("boss damage", "boss monster damage", "damage on boss monsters", "damage to boss monsters"),
    "IED": ("ignore monster def", "ignores monster defense", "ignore enemy defense"),
    "DMG": ("damage", "total damage"),
    "CRIT": ("critical rate", "critical hit rate"),
    "CRITDMG": ("critical damage",),
    "DROP": ("item drop rate",),
    "MESO": ("meso obtained", "mesos obtained", "meso acquisition rate"),
    "CD1": COOLDOWN_NAMES,
    "CD2": COOLDOWN_NAMES,
}


def normalize_ocr_line(text):
    text = unicodedata.normalize("NFKC", text).replace("−", "-").replace("–", "-")
    return " ".join(text.split())


def parse_potential(text, *, expected_count=3):
    lines = []
    for raw_line in text.splitlines():
        line = normalize_ocr_line(raw_line).lower()
        clipped = re.search(r"(?:\.{2,3}|…)$", line)
        visible = line[:clipped.start()].strip() if clipped else line
        visible = re.sub(r"(?<=\d) +(?=\d)", "", visible)
        # OCR can insert an I between the letters of Max MP.
        visible = re.sub(r"^max m\s*i\s*p(?=\s*[:+]?\s*\d)", "max mp", visible)
        for kind, label in POTENTIAL_TYPES.items():
            match = re.fullmatch(rf"(?:{label})\s*:?\s*(?P<sign>[+-]?)\s*(?P<value>\d+)\s*(?P<unit>%|sec(?:onds?)?\.?)?", visible)
            if not match:
                continue
            sign, value, unit = match.group("sign", "value", "unit")
            if kind in ("CD1", "CD2") and (sign != "-" or value != kind[-1] or unit == "%"):
                continue
            if kind in ("ATT", "MATT") and unit != "%":
                kind = frozenset((kind,)) if clipped and unit is None else None
            lines.append((kind, line if clipped else visible))
            break
        else:
            # Keep recognizable non-target lines available for wildcard slots.
            if (re.fullmatch(r"[a-z][a-z ()/.'-]+\s*(?::\s*[+-]?|[+-])\s*\d+\s*%?", line)
                    or re.fullmatch(r"(?:enables? (?:the )?(?:use of )?)?[<«]?decent [a-z ]+[>»]?", line)
                    or re.fullmatch(r"(?:\d+|§)\s*% chance to ignore \d+\s*% (?:damage\.*|d(?:a(?:m(?:a(?:g)?)?)?)?\.+)", line)
                    or re.fullmatch(r"hp recovery [il]tems and skills(?:\s*\.+|\s*[+:]?\s*\d+\s*%)", line)
                    or re.fullmatch(rf"{COOLDOWN_LABEL}\s*:?\s*[+-]?\s*\d+\s*sec(?:onds?)?\.?", visible)):
                lines.append((None, line))
            elif clipped and len(re.findall(r"[a-z]", visible)) >= 3:
                prefix = visible.rstrip(" :+-")
                candidates = frozenset(
                    kind for kind in POTENTIAL_TYPES
                    if any(label.startswith(prefix) for label in POTENTIAL_LABELS.get(kind, (kind.lower(),)))
                )
                kind = next(iter(candidates)) if len(candidates) == 1 else None
                complete_label = (kind and kind not in ("ATT", "MATT") and " " in prefix
                                  and prefix in POTENTIAL_LABELS.get(kind, ()))
                lines.append((kind if complete_label else candidates or None, line))
    return tuple(lines) if len(lines) == expected_count else ()


def potential_choices(line):
    kind, _ = line
    if isinstance(kind, frozenset):
        return frozenset(), kind
    certain = {kind} if kind is not None else set()
    return certain, certain


def matches_potential(targets, lines):
    if len(lines) != 3:
        return False
    if any(stat_target_minimum(choice) for choices in targets for choice in choices):
        return matches_with_stat_totals(targets, lines)
    if any(choices & COOLDOWN_SECONDS.keys() for choices in targets):
        return matches_with_cooldown(targets, lines)
    possible = False
    for order in permutations(map(potential_choices, lines)):
        if all("*" in choices or choices & certain for choices, (certain, _) in zip(targets, order)):
            return True
        if all("*" in choices or choices & candidates for choices, (_, candidates) in zip(targets, order)):
            possible = True
    return None if possible else False


def matches_with_stat_totals(targets, lines):
    # Reserve rows for ordinary conditions, then allocate each remaining row
    # to at most one percentage or cooldown total.
    possible_match = False
    for selection in product(*targets):
        required = []
        totals = {}
        for choice in selection:
            threshold = stat_target_minimum(choice)
            if threshold:
                stat, minimum = threshold
                totals[stat] = totals.get(stat, 0) + minimum
            elif choice in COOLDOWN_SECONDS:
                totals["CD"] = totals.get("CD", 0) + COOLDOWN_SECONDS[choice]
            elif choice != "*":
                required.append(choice)

        main_stats = (totals.keys() | set(required)) & (STAT_THRESHOLDS.keys() - {"ALL"})
        all_to_main_weight = 115 if len(main_stats) == 1 else STAT_PERCENT_SCALE
        for order in permutations(lines):
            assigned = tuple(zip(required, order))
            if any(wanted != kind and not (isinstance(kind, frozenset) and wanted in kind)
                   for wanted, (kind, _) in assigned):
                continue
            uncertain = any(wanted != kind for wanted, (kind, _) in assigned)
            row_options = []
            for kind, text in order[len(required):]:
                candidates = kind if isinstance(kind, frozenset) else {kind}
                percent = re.search(r"(\d+)\s*%$", text)
                clipped = text.endswith("..")
                options = [(None, 0, False)]
                for stat, minimum in totals.items():
                    if stat == "CD":
                        seconds = max((COOLDOWN_SECONDS.get(candidate, 0) for candidate in candidates), default=0)
                        if seconds:
                            options.append((stat, seconds, isinstance(kind, frozenset)))
                    elif stat in candidates or "ALL" in candidates:
                        if isinstance(kind, frozenset) or clipped:
                            options.append((stat, minimum, True))
                        elif percent:
                            weight = all_to_main_weight if kind == "ALL" and stat != "ALL" else STAT_PERCENT_SCALE
                            options.append((stat, int(percent[1]) * weight, False))
                row_options.append(options)

            for allocation in product(*row_options):
                if all(sum(value for stat, value, _ in allocation if stat == wanted) >= minimum
                       for wanted, minimum in totals.items()):
                    if not uncertain and not any(unknown for _, _, unknown in allocation):
                        return True
                    possible_match = True
    return None if possible_match else False


def matches_with_cooldown(targets, lines):
    line_choices = tuple(map(potential_choices, lines))
    possible = False
    for selection in product(*targets):
        required = tuple(kind for kind in selection if kind != "*" and kind not in COOLDOWN_SECONDS)
        seconds = sum(COOLDOWN_SECONDS.get(kind, 0) for kind in selection)
        for order in permutations(line_choices):
            assigned = tuple(zip(required, order))
            remaining = order[len(required):]
            if (all(wanted in certain for wanted, (certain, _) in assigned)
                    and sum(max((COOLDOWN_SECONDS.get(kind, 0) for kind in certain), default=0)
                            for certain, _ in remaining) >= seconds):
                return True
            if all(wanted in candidates for wanted, (_, candidates) in assigned):
                possible_seconds = sum(
                    max((COOLDOWN_SECONDS.get(candidate, 0) for candidate in candidates), default=0)
                    for _, candidates in remaining
                )
                possible |= possible_seconds >= seconds
    return None if possible else False


def matched_target_group(target_groups, lines):
    possible = False
    for index, targets in enumerate(target_groups or (), 1):
        match = matches_potential(targets, lines)
        if match is True:
            return index
        possible |= match is None
    return None if possible else 0


def parse_target(value):
    choices = frozenset(part.strip() for part in (value.strip().upper() or "*").split("|"))
    if "CD" in choices:
        choices = (choices - {"CD"}) | {"CD1", "CD2"}
    if choices == {"*"} or all(choice in POTENTIAL_TYPES or stat_target_minimum(choice) for choice in choices):
        return choices
    raise ValueError("请输入词条类别，例如 STR|ALL，或留空。")


def configure_targets():
    print("可选词条 " + ", ".join(POTENTIAL_TYPES))
    print("每条条件可用 | 添加备选，例如 STR|ALL。留空表示任意。三条条件可换序。")
    targets = []
    for index in range(1, 4):
        while True:
            try:
                targets.append(parse_target(input(f"条件 {index} > ")))
                break
            except ValueError as error:
                print(error)
    return targets


def classify(dialog, reset, modal=False, *, flame=False):
    dialog = " ".join(re.findall(r"[a-z0-9]+", dialog.lower()))
    dialog = re.sub(r"\b(relevant|used) [lt1]tem\b", r"\1 item", dialog)
    reset = " ".join(re.findall(r"[a-z0-9]+", reset.lower()))
    words = dialog.split()

    def resembles(phrase):
        if phrase in dialog:
            return True
        if not modal:
            return False
        expected = phrase.replace(" ", "")
        count = len(phrase.split())
        for width in range(max(1, count - 1), count + 2):
            for start in range(len(words) - width + 1):
                candidate = "".join(words[start:start + width])
                if SequenceMatcher(None, expected, candidate, autojunk=False).ratio() >= 0.85:
                    return True
        return False

    buttons = set(words)
    if ("please try again later" in dialog
            or ("confirm" in buttons and "cancel" not in buttons and resembles("please try again later"))):
        return FAILURE
    if {"confirm", "cancel"} <= buttons:
        subjects = ("bonus stats", "additional options") if flame else ("potential",)
        if resembles("reset") and any(resembles(subject) for subject in subjects):
            material = r"quanah crystal" if flame else r"(?:quanah crystal|mapae fragment)"
            if "used item" in dialog:
                if resembles("relevant item") and re.search(rf"\bused item {material}\b", dialog):
                    return "confirm2"
                return None
            if resembles("one more time") or (flame and resembles("would you like")):
                return "confirm1"
    if not modal and "materials owned" in reset:
        return RESULT
    return None


def parse_number(value, *, allow_spacing=True):
    lines = value.strip().splitlines()
    if len(lines) == 1:
        normalized = normalize_ocr_line(lines[0])
        if not allow_spacing:
            if re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", normalized):
                return int(normalized.replace(",", ""))
            raise ValueError(value)
        normalized = normalized.replace(" ", "")
        if re.fullmatch(r"[+-]?[0-9]+(?:,[0-9]+)*", normalized):
            groups = normalized.split(",")
            digits_right = 0
            for group in reversed(groups[1:]):
                digits_right += len(group)
                if digits_right % 3:
                    break
            else:
                if len(groups) == 1 or len(groups[0].lstrip("+-")) <= 3:
                    return int("".join(groups))
    raise ValueError(value)


def ocr(frame, name, numeric=False, threshold=None, psm=11):
    x1, y1, x2, y2 = REGIONS[name]
    box = (round(x1 * frame.width / REF_WIDTH), round(y1 * frame.height / REF_HEIGHT),
           round(x2 * frame.width / REF_WIDTH), round(y2 * frame.height / REF_HEIGHT))
    return ocr_box(frame, box, numeric=numeric, threshold=threshold, psm=psm)


def ocr_box(frame, box, *, numeric=False, threshold=None, psm=11):
    crop = ImageOps.grayscale(frame.crop(box))
    return recognize_crop(crop.size, crop.tobytes(), numeric, threshold, psm)


@lru_cache(maxsize=64)
def recognize_crop(size, pixels, numeric, threshold, psm):
    crop = Image.frombytes("L", size, pixels)
    crop = crop.resize((crop.width * 3, crop.height * 3), Image.Resampling.LANCZOS)
    crop = ImageOps.invert(ImageOps.autocontrast(crop))
    if threshold is not None:
        crop = crop.point(lambda pixel: 255 if pixel >= threshold else 0)
    config = "--psm 7 -c tessedit_char_whitelist=0123456789,+-" if numeric else f"--psm {psm}"
    return pytesseract.image_to_string(crop, lang="eng", config=config, timeout=2)


@lru_cache(maxsize=2)
def comparison_labels(size, pixels):
    labels = pytesseract.image_to_data(
        ImageOps.invert(Image.frombytes("L", size, pixels)), lang="eng", config="--psm 11",
        output_type=pytesseract.Output.DICT, timeout=3,
    )
    return labels


def find_comparison_pair(gray):
    labels = comparison_labels(gray.size, gray.tobytes())
    positions = {"BEFORE": [], "AFTER": []}
    for index, text in enumerate(labels["text"]):
        if text in positions and labels["conf"][index] >= 70:
            positions[text].append((labels["left"][index], labels["top"][index], labels["height"][index]))
    pairs = [
        (left, right) for left in positions["BEFORE"] for right in positions["AFTER"]
        if right[0] > left[0] and abs(left[1] - right[1]) <= max(left[2], right[2]) / 2
        and 14 * left[2] <= right[0] - left[0] <= 45 * left[2]
    ]
    return pairs[0] if len(pairs) == 1 else None


def potential_fingerprint(row):
    mask = ImageOps.grayscale(row).point([0] * 145 + [255] * 111, mode="1")
    box = mask.getbbox()
    if box is None:
        return None
    ink = mask.crop(box)
    return ink.size, ink.tobytes()


@lru_cache(maxsize=1)
def potential_templates():
    directory = Path(__file__).with_name("potential-templates")
    try:
        entries = json.loads((directory / "rows.json").read_text(encoding="utf-8"))
        templates = {}
        for filename, text in entries.items():
            with Image.open(directory / filename) as image:
                fingerprint = potential_fingerprint(image)
            if fingerprint is not None:
                templates.setdefault(fingerprint, text)
                if templates[fingerprint] != text:
                    templates[fingerprint] = None
        return templates
    except (OSError, ValueError):
        return {}


def panel_pixels(frame, x, y, scale, *, flame=False):
    # Include Reset x1 so unchanged headers alone cannot signal a ready result.
    regions = ((-2, -2, 96, 23), (486, -2, 570, 23),
               (FLAME_REGIONS if flame else COMPARISON_REGIONS)["reset"])
    return tuple(
        ImageOps.grayscale(frame.crop((
            round(x + left * scale), round(y + top * scale),
            round(x + right * scale), round(y + bottom * scale),
        ))).tobytes()
        for left, top, right, bottom in regions
    )


def cached_comparison_position(frame, panel, *, flame=False):
    saved = panel.get("position") if panel is not None else None
    if saved is not None:
        size, position, signatures = saved
        if size == frame.size and panel_pixels(frame, *position, flame=flame) == signatures:
            return position
    return None


def reset_result_signature(frame, panel):
    position = cached_comparison_position(frame, panel)
    if position is None or has_teal_dialog(frame):
        return None
    x, y, scale = position
    # Include both potential panels through the last row, above the animated CP area.
    box = tuple(round(base + offset * scale)
                for base, offset in zip((x, y, x, y), (-2, 32, 903, 276)))
    return frame.crop(box).tobytes()


def locate_comparison_position(frame, *, flame=False):
    gray = ImageOps.grayscale(frame)
    top, bottom = (.234, .274) if flame else (.32, .43)
    x_offset, y_offset = round(frame.width * .24), round(frame.height * top)
    title_band = gray.crop((x_offset, y_offset, round(frame.width * .76), round(frame.height * bottom)))
    pair = find_comparison_pair(title_band)
    if pair is None:
        # Smaller UI text and offset panels can evade the native-size title band.
        x_offset, y_offset = round(frame.width * .15), round(frame.height * .17)
        search = gray.crop((x_offset, y_offset, round(frame.width * .85), round(frame.height * .48)))
        enlarged = search.resize((search.width * 2, search.height * 2), Image.Resampling.LANCZOS)
        pair = find_comparison_pair(enlarged)
        if pair is not None:
            pair = tuple(tuple(value / 2 for value in label) for label in pair)
    if pair is None:
        x_offset = y_offset = 0
        pair = find_comparison_pair(gray)
    if pair is None:
        raise ValueError("未能定位唯一的一组 BEFORE / AFTER 标题")
    (x, y, _), (after_x, _, _) = pair
    scale = (after_x - x) / 488
    return x + x_offset, y + y_offset, scale


def comparison_reading(frame, *, read_cp=True, targets=None, panel=None, flame=False, read_ranks=False):
    position = cached_comparison_position(frame, panel, flame=flame)
    found_position = position is None
    if found_position:
        position = locate_comparison_position(frame, flame=flame)
    x, y, scale = position
    regions = FLAME_REGIONS if flame else COMPARISON_REGIONS

    def region(name):
        left, top, right, bottom = regions[name]
        box = (round(x + left * scale), round(y + top * scale),
               round(x + right * scale), round(y + bottom * scale))
        if box[0] < 0 or box[1] < 0 or box[2] > frame.width or box[3] > frame.height:
            return None
        return box

    def read(name, **options):
        box = region(name)
        return ocr_box(frame, box, psm=7, **options) if box is not None else ""

    if flame and not re.search(r"\bbonus\s+stats?\b", read("banner").lower()):
        raise ValueError("未能确认 Bonus Stats 火焰结果页")
    if not all("combat power change" in read(name).lower()
               for name in ("left_cp_label", "right_cp_label")):
        raise ValueError("已定位比较面板，但未能确认两侧 Combat Power Change 标题")
    if found_position and panel is not None:
        panel["position"] = (frame.size, position, panel_pixels(frame, *position, flame=flame))
    ranks = None
    if read_ranks:
        raw_ranks = tuple(read(name).strip().lower() for name in ("before_rank", "after_rank"))
        rank_names = ("rare", "epic", "unique", "legendary")
        matches = [get_close_matches(raw, rank_names, n=2, cutoff=.85) for raw in raw_ranks]
        if any(len(match) != 1 for match in matches):
            raise ValueError(f"无法确认潜能等级。BEFORE / AFTER OCR：{raw_ranks[0]!r} / {raw_ranks[1]!r}")
        ranks = tuple(match[0] for match in matches)
        if ranks[0] == "unique" or (panel is not None and panel.get("tier_up")):
            if not re.search(r"\breset\s*x\s*1\b", read("reset").lower()):
                raise ValueError("已读取潜能等级，但未能确认 Reset x1")
            if ranks not in {("unique", "unique"), ("unique", "legendary")}:
                raise ValueError(f"升阶期间潜能等级异常：{ranks[0]} / {ranks[1]}")
            return (None, None), (), ranks
    if flame:
        if not re.search(r"\breset\s*x\s*1\b", read("reset").lower()):
            raise ValueError("已定位火焰结果页，但未能确认 Reset x1")
        values = []
        for name, side in (("left", "左侧"), ("right", "右侧")):
            box = region(name)
            if box is None:
                raise ValueError(f"{side}火焰 CP 区域不完整")
            gray = ImageOps.grayscale(frame.crop(box))
            try:
                values.append(read_cropped_cp_number(gray.size, gray.tobytes()))
            except ValueError as error:
                raise ValueError(f"{side}火焰 CP 数值无法确认。OCR 原文：{error}") from error
        return tuple(values), ()
    templates = potential_templates()
    names = tuple(f"after_{index}" for index in range(1, 4))
    raw_lines = [""] * 3
    known_lines = [None] * 3
    unknown = (frozenset(POTENTIAL_TYPES), "未读取（已确定未命中目标）")

    def settled_lines():
        lines = tuple(line if line is not None else unknown for line in known_lines)
        if all(line is not None for line in known_lines):
            return lines
        if targets is not None and matched_target_group(targets, lines) == 0:
            return lines
        return None

    for index, name in enumerate(names):
        box = region(name)
        text = templates.get(potential_fingerprint(frame.crop(box))) if box and templates else None
        if text:
            raw_lines[index] = text
            parsed = parse_potential(text, expected_count=1)
            if parsed:
                known_lines[index] = parsed[0]
    lines = settled_lines()
    if lines is None:
        for index, name in enumerate(names):
            if known_lines[index] is not None:
                continue
            raw_lines[index] = read(name, threshold=150).strip()
            parsed = parse_potential(raw_lines[index], expected_count=1)
            if not parsed:
                alternate = read(name).strip()
                parsed = parse_potential(alternate, expected_count=1)
                if parsed:
                    raw_lines[index] = alternate
            if parsed:
                known_lines[index] = parsed[0]
            lines = settled_lines()
            if lines is not None:
                break
    if lines is None:
        raw = " | ".join(line or "（空）" for line in raw_lines)
        raise ValueError(f"无法确认三条 AFTER 词条。OCR 原文：{raw}")
    if not re.search(r"\breset\s*x\s*1\b", read("reset").lower()):
        raise ValueError("已读取 CP 和词条，但未能确认 Reset x1")
    values = read_comparison_cp(read, frame, region) if read_cp else (None, None)
    return (values, lines, ranks) if read_ranks else (values, lines)


@lru_cache(maxsize=32)
def read_cropped_cp_number(size, pixels):
    gray = Image.frombytes("L", size, pixels)
    text = ""
    for threshold in (155, 115, 95, 175):
        mask = gray.point([0] * threshold + [255] * (256 - threshold))
        ink = mask.getbbox()
        if ink is None:
            continue
        image = ImageOps.expand(ImageOps.invert(mask.crop(ink)), border=12, fill=255)
        text = pytesseract.image_to_string(
            image, lang="eng",
            config="--psm 7 -c tessedit_char_whitelist=0123456789,+-", timeout=2,
        )
        try:
            return parse_number(text)
        except ValueError:
            continue
    raise ValueError(text.strip() or "（空）")


def read_comparison_cp(read, frame, region):
    values = []
    for name in ("left", "right"):
        try:
            value = parse_number(read(name, numeric=True, threshold=150), allow_spacing=False)
        except ValueError:
            try:
                value = parse_number(read(name, numeric=True), allow_spacing=False)
            except ValueError:
                try:
                    box = region(name)
                    if box is None:
                        raise ValueError("数字区域不完整")
                    gray = ImageOps.grayscale(frame.crop(box))
                    value = read_cropped_cp_number(gray.size, gray.tobytes())
                except ValueError as error:
                    side = "左侧" if name == "left" else "右侧"
                    raise ValueError(f"{side} CP 数值无法确认。OCR 原文：{error}") from error
        values.append(value)
    return tuple(values)


def dialog_layouts(frame):
    sx, sy = frame.width / 2048, frame.height / 1152
    yield sx, sy, 0, 0
    # A wider or taller client can center a uniformly scaled dialog.
    scale = min(sx, sy)
    if abs(sx - sy) > scale * .03:
        yield scale, scale, (frame.width - 2048 * scale) / 2, (frame.height - 1152 * scale) / 2


def has_teal_dialog(frame):
    for sx, sy, dx, dy in dialog_layouts(frame):
        for y in range(360, 661, 10):
            matches = 0
            for x in range(800, 1250, 25):
                r, g, b = frame.getpixel((round(x * sx + dx), round(y * sy + dy)))[:3]
                matches += g - r >= 65 and b - r >= 75 and abs(b - g) <= 65
            if matches >= 16:
                return True
    return False


CONFIRMATION_PATCHES = {
    FAILURE: {"message": (1134, 638, 1426, 706), "button": (1195, 766, 1366, 824)},
    "confirm1": {"message": (1087, 638, 1474, 706), "buttons": (1107, 766, 1453, 824)},
    "confirm2": {"message": (1192, 687, 1369, 719), "crystal": (1240, 634, 1398, 662),
                 "buttons": (1107, 800, 1453, 858)},
}
FLAME_CONFIRMATION_MESSAGES = {
    "confirm1": (1134, 638, 1426, 706),
    "confirm2": (1099, 687, 1461, 719),
}


@lru_cache(maxsize=12)
def confirmation_template(name):
    try:
        with Image.open(Path(__file__).with_name("confirmation-templates") / f"{name}.png") as image:
            return image.convert("RGB")
    except OSError:
        return None


def matches_confirmation_template(frame, expected, *, flame=False, mapae=False):
    patches = CONFIRMATION_PATCHES[expected]
    if flame:
        patches = {**patches, "message": FLAME_CONFIRMATION_MESSAGES[expected]}
    for sx, sy, dx, dy in dialog_layouts(frame):
        for name, (left, top, right, bottom) in patches.items():
            prefix = "mapae-" if mapae else "flame-" if flame and name == "message" else ""
            template = confirmation_template(f"{prefix}{expected}-{name}")
            if template is None:
                return False
            box = (round(left * .8 * sx + dx), round(top * .8 * sy + dy),
                   round(right * .8 * sx + dx), round(bottom * .8 * sy + dy))
            patch = frame.crop(box).convert("RGB")
            if patch.size != template.size:
                patch = patch.resize(template.size, Image.Resampling.BILINEAR)
            difference = ImageChops.difference(template, patch)
            if max(ImageStat.Stat(difference).rms) > 12:
                break
        else:
            return True
    return False


def read_confirmation(frame, expected, layout=None):
    # The two dialogs share a center, but the material dialog is taller.
    sx, sy, dx, dy = layout or next(dialog_layouts(frame))

    def read(box, psm):
        left, top, right, bottom = box
        scaled = (round(left * sx + dx), round(top * sy + dy),
                  round(right * sx + dx), round(bottom * sy + dy))
        return ocr_box(frame, scaled, psm=psm).strip()

    message = read((810, 471, 1240, 581), 6)
    if expected == FAILURE:
        return message
    top = 621 if expected == "confirm1" else 648
    confirm = read((900, top, 1002, top + 29), 7)
    cancel = read((1043, top, 1148, top + 29), 7)
    return "\n".join((message, confirm, cancel))


def numbers(frame):
    values = []
    for name in ("left", "right"):
        first = parse_number(ocr(frame, name, numeric=True))
        second = parse_number(ocr(frame, name, numeric=True, threshold=150))
        if first != second:
            raise ValueError(name)
        values.append(first)
    return tuple(values)


class MouseInput(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class KeyboardInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class InputData(ctypes.Union):
    _fields_ = [("mouse", MouseInput), ("keyboard", KeyboardInput)]


class Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("data", InputData)]


class BitmapHeader(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG),
        ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("compression", wintypes.DWORD),
        ("image_size", wintypes.DWORD), ("x_pixels_per_meter", wintypes.LONG),
        ("y_pixels_per_meter", wintypes.LONG), ("colors_used", wintypes.DWORD),
        ("important_colors", wintypes.DWORD),
    ]


class RegionCapture:
    def __init__(self, user):
        self.user = user
        self.gdi = gdi = ctypes.WinDLL("gdi32", use_last_error=True)
        handle, integer = wintypes.HANDLE, ctypes.c_int
        user.GetDC.argtypes, user.GetDC.restype = (handle,), handle
        user.ReleaseDC.argtypes = (handle, handle)
        gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = (handle,), handle
        gdi.CreateDIBSection.argtypes = (
            handle, ctypes.POINTER(BitmapHeader), wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), handle, wintypes.DWORD,
        )
        gdi.CreateDIBSection.restype = handle
        gdi.SelectObject.argtypes, gdi.SelectObject.restype = (handle, handle), handle
        gdi.BitBlt.argtypes = (
            handle, integer, integer, integer, integer, handle, integer, integer, wintypes.DWORD,
        )
        gdi.GdiFlush.argtypes = ()
        gdi.DeleteDC.argtypes = (handle,)
        gdi.DeleteObject.argtypes = (handle,)

    def grab(self, x, y, width, height):
        screen = self.user.GetDC(None)
        if not screen:
            raise OSError("GetDC failed")
        target = bitmap = previous = None
        try:
            target = self.gdi.CreateCompatibleDC(screen)
            if not target:
                raise OSError("CreateCompatibleDC failed")
            header = BitmapHeader(ctypes.sizeof(BitmapHeader), width, -height, 1, 32)
            pixels = ctypes.c_void_p()
            bitmap = self.gdi.CreateDIBSection(screen, ctypes.byref(header), 0, ctypes.byref(pixels), None, 0)
            if not bitmap or not pixels.value:
                raise OSError("CreateDIBSection failed")
            previous = self.gdi.SelectObject(target, bitmap)
            if previous in (None, ctypes.c_void_p(-1).value):
                previous = None
                raise OSError("SelectObject failed")
            if not self.gdi.BitBlt(target, 0, 0, width, height, screen, x, y, 0x00CC0020):
                raise OSError("BitBlt failed")
            self.gdi.GdiFlush()
            return Image.frombytes("RGB", (width, height), ctypes.string_at(pixels, width * height * 4),
                                   "raw", "BGRX")
        finally:
            if previous:
                self.gdi.SelectObject(target, previous)
            if bitmap:
                self.gdi.DeleteObject(bitmap)
            if target:
                self.gdi.DeleteDC(target)
            self.user.ReleaseDC(None, screen)


class ManualStop(RuntimeError):
    pass


class Window:
    def __init__(self, *, detailed_log=True):
        user = ctypes.WinDLL("user32", use_last_error=True)
        try:
            user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            user.SetProcessDPIAware()
        user.GetForegroundWindow.restype = wintypes.HWND
        user.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
        user.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
        user.MapVirtualKeyW.restype = wintypes.UINT
        user.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int)
        user.SendInput.restype = wintypes.UINT
        self.user = user
        self.capture = RegionCapture(user)
        self.handle = user.GetForegroundWindow()
        title = ctypes.create_unicode_buffer(512)
        user.GetWindowTextW(self.handle, title, len(title))
        if not self.handle or not title.value:
            raise RuntimeError("没有读到前台窗口标题")
        if detailed_log:
            print(f"已锁定窗口 {title.value}", flush=True)

    def check(self):
        if stop_requested.is_set():
            raise ManualStop("已手动停止")
        if self.user.GetAsyncKeyState(0x77) & 0x8000:
            raise ManualStop("已按 F8 停止")
        if self.user.GetForegroundWindow() != self.handle:
            raise RuntimeError("游戏窗口已失去焦点")

    def pause(self, seconds):
        end = time.monotonic() + seconds
        while True:
            self.check()
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.05, remaining))

    def screenshot(self):
        self.check()
        rect = wintypes.RECT()
        origin = wintypes.POINT()
        if not (self.user.GetClientRect(self.handle, ctypes.byref(rect))
                and self.user.ClientToScreen(self.handle, ctypes.byref(origin))):
            raise RuntimeError("无法读取窗口位置")
        if rect.right < 640 or rect.bottom < 480:
            raise RuntimeError("窗口尺寸过小")
        try:
            return self.capture.grab(origin.x, origin.y, rect.right, rect.bottom)
        except OSError:
            return ImageGrab.grab((origin.x, origin.y, origin.x + rect.right,
                                   origin.y + rect.bottom), all_screens=True)

    def key(self, vk):
        self.check()
        name = "空格" if vk == 0x20 else "回车"
        scan = self.user.MapVirtualKeyW(vk, 0)
        if not scan:
            raise RuntimeError(f"无法获取{name}的扫描码")

        def send(flags, action):
            event = Input(1, InputData(keyboard=KeyboardInput(0, scan, flags, 0, 0)))
            ctypes.set_last_error(0)
            if self.user.SendInput(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
                code = ctypes.get_last_error()
                detail = f"（Windows 错误 {code}）" if code else ""
                raise RuntimeError(f"Windows 未接受{name}{action}事件{detail}")

        send(0x0008, "按下")
        try:
            time.sleep(0.06)
        finally:
            send(0x0008 | 0x0002, "松开")
        self.pause(KEY_INTERVAL + random.uniform(-KEY_JITTER, KEY_JITTER))


def wait_for(window, expected, *, allow_failure=True, read_cp=True, targets=None, panel=None,
             flame=False, reset_signature=None, detailed_log=False):
    started = time.monotonic()
    deadline = started + TIMEOUT
    previous = None
    comparison_error = None
    while time.monotonic() < deadline:
        frame = window.screenshot()
        modal = has_teal_dialog(frame)
        state = None
        if modal and matches_confirmation_template(frame, FAILURE):
            state = FAILURE
        elif modal and expected in ("confirm1", "confirm2"):
            if (matches_confirmation_template(frame, expected, flame=flame)
                    or (expected == "confirm2" and not flame
                        and matches_confirmation_template(frame, expected, mapae=True))):
                state = expected
            else:
                for layout in dialog_layouts(frame):
                    cropped = read_confirmation(frame, expected, layout)
                    state = classify(cropped, "", True, flame=flame)
                    comparison_error = "确认框 OCR 原文：" + " | ".join(cropped.splitlines())
                    if state is not None:
                        break
        elif modal and expected == RESULT:
            cropped = read_confirmation(frame, FAILURE)
            if classify(cropped, "", True, flame=flame) == FAILURE:
                state = FAILURE
            comparison_error = "弹窗 OCR 原文：" + " | ".join(cropped.splitlines())
        if state is None and (modal or expected != RESULT):
            state = classify(ocr(frame, "dialog"), "", modal, flame=flame)
        if reset_signature is not None:
            if modal or state is not None or reset_result_signature(frame, panel) != reset_signature:
                reset_signature = None
            elif time.monotonic() - started >= 2:
                # Recheck immediately before retrying the non-consuming Reset action.
                if reset_result_signature(window.screenshot(), panel) == reset_signature:
                    window.key(0x20)
                    if detailed_log:
                        print("结果页未变化，已补按一次 Reset", flush=True)
                    comparison_error = "结果页未变化，补按一次 Reset 后仍未确认弹窗"
                reset_signature = None
        observed = None
        if state == FAILURE and allow_failure:
            observed = (state, None)
        elif state == expected and state != RESULT:
            observed = (state, None)
        if (expected == RESULT and state is None and not modal and panel
                and time.monotonic() - started < 0.6
                and cached_comparison_position(frame, panel, flame=flame) is None):
            previous = None
            window.pause(0.12)
            continue
        if observed is None and expected == RESULT and state is None and not modal:
            try:
                observed = (RESULT, comparison_reading(
                    frame, read_cp=read_cp, targets=targets, panel=panel, flame=flame,
                    read_ranks=not flame,
                ))
            except ValueError as error:
                comparison_error = str(error)
        if observed is not None and observed == previous:
            if not flame and observed[0] == RESULT and panel is not None:
                panel["tier_up"] = observed[1][2][0] == "unique"
            return observed
        if observed is not None:
            comparison_error = "连续两次读取尚未一致"
        previous = observed
        window.pause(0.12 if observed is not None else 0.25)
    stage = {RESULT: "结果页", "confirm1": "首次重洗确认框", "confirm2": "材料确认框"}[expected]
    detail = comparison_error or "未能确认该界面"
    raise RuntimeError(f"等待{stage}超时\n原因：{detail}")


def play_stop_sound(frequencies, volume=50):
    if volume == 0:
        return
    import io
    import math
    import wave
    import winsound
    from array import array

    rate = 16000
    # Keep the former maximum at 50%, with the remaining range below clipping.
    gain = 24000 * volume / 50 if volume <= 50 else 24000 + (32767 - 24000) * (volume - 50) / 50
    samples = array("h", (
        round(gain * math.sin(math.tau * frequency * index / rate))
        for frequency in frequencies
        for index in range(rate * 160 // 1000)
    ))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        audio.writeframes(samples.tobytes())
    try:
        winsound.PlaySound(buffer.getvalue(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    except RuntimeError:
        pass


def run(window, targets=None, stop_on_cp=True, *, detailed_log=True, flame=False, alert_volume=50, max_rolls=99999):
    reading_options = {
        "read_cp": stop_on_cp,
        "targets": targets,
        "panel": {},
        "flame": flame,
    }
    _, reading = wait_for(window, RESULT, allow_failure=False, **reading_options)
    rolls = 0
    while True:
        values, lines = reading[:2]
        tier_up = not flame and reading[2][0] == "unique"
        if tier_up:
            if detailed_log:
                print(f"潜能等级：Unique → {reading[2][1].title()}", flush=True)
            if reading[2][1] == "legendary":
                play_stop_sound((660, 880), alert_volume)
                return "AFTER 已升到 Legendary，请在游戏中选择 AFTER"
        left, right = values
        if detailed_log and left is not None:
            print(f"左 CP {left:,} | 右 CP {right:,}", flush=True)
        if detailed_log and lines:
            print("AFTER 词条  " + " | ".join(line for _, line in lines), flush=True)
        match = matched_target_group(targets, lines)
        if match:
            play_stop_sound((660, 880), alert_volume)
            return f"AFTER 命中目标组 {match}，请在游戏中选择 AFTER"
        if not tier_up and stop_on_cp and right > left:
            play_stop_sound((660, 880), alert_volume)
            return "右侧 CP 更高，请在游戏中选择 AFTER"
        if match is None:
            play_stop_sound((520, 330), alert_volume)
            return "AFTER 有截断词条可能命中目标，请在游戏中确认"
        if rolls >= max_rolls:
            return f"已达到重洗次数上限（{rolls:,} 次），停在结果页"
        for expected in ("confirm1", "confirm2", RESULT):
            signature = None
            if expected == "confirm1" and not flame:
                signature = reset_result_signature(window.screenshot(), reading_options["panel"])
            window.key(0x20)
            if expected == RESULT:
                rolls += 1
            state, reading = wait_for(window, expected, reset_signature=signature,
                                      detailed_log=detailed_log, **reading_options)
            if state == FAILURE:
                if detailed_log:
                    print("服务器提示稍后重试，正在关闭提示框", flush=True)
                window.pause(KEY_INTERVAL + random.uniform(-KEY_JITTER, KEY_JITTER))
                window.key(0x0D)
                _, reading = wait_for(window, RESULT, allow_failure=False, **reading_options)
                break
            if state == RESULT:
                break


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--potential", action="store_true")
    parser.add_argument("--also-cp", action="store_true")
    parser.add_argument("--flame", action="store_true", help="自动重洗 Bonus Stats，CP 提高时停止")
    parser.add_argument("--target", action="append", nargs=3, metavar=("FIRST", "SECOND", "THIRD"))
    parser.add_argument("--switch-now", action="store_true")
    parser.add_argument("--brief", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--alert-volume", type=int, default=50, metavar="0–100", help="提示音量")
    parser.add_argument("--max-rolls", type=int, default=99999, help="每次启动的重洗次数上限")
    args = parser.parse_args()
    if args.max_rolls < 1:
        parser.error("重洗次数上限必须至少为 1")
    if not 0 <= args.alert_volume <= 100:
        parser.error("提示音量必须在 0 到 100 之间")
    if args.flame and (args.potential or args.target or args.also_cp):
        parser.error("火焰模式只按 CP 判断")
    detailed_log = not args.brief
    if args.target is not None:
        try:
            if len(args.target) > 5:
                raise ValueError("最多可以设置五组目标")
            targets = [[parse_target(value) for value in group] for group in args.target]
            if any(all("*" in choices for choices in group) for group in targets):
                raise ValueError("每组目标至少需要一个指定词条")
        except ValueError as error:
            parser.error(str(error))
    else:
        targets = None
    if os.name != "nt":
        raise SystemExit("本脚本需要 Windows")
    bundled_ocr = Path(__file__).resolve().parent / "ocr"
    bundled_exe = bundled_ocr / "tesseract.exe"
    if bundled_exe.is_file():
        tesseract = str(bundled_exe)
        os.environ["TESSDATA_PREFIX"] = str(bundled_ocr / "tessdata")
    else:
        tesseract = shutil.which("tesseract")
    if not tesseract:
        candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe"
        if candidate.is_file():
            tesseract = str(candidate)
    if not tesseract:
        raise SystemExit("找不到 Tesseract OCR，请安装并加入 PATH")
    pytesseract.pytesseract.tesseract_cmd = tesseract
    if targets is None and args.potential:
        targets = [configure_targets()]
    if args.switch_now:
        def listen_for_stop():
            try:
                os.read(sys.stdin.fileno(), 1)
            finally:
                stop_requested.set()

        threading.Thread(target=listen_for_stop, daemon=True).start()
        if detailed_log:
            print("请在 5 秒内切回游戏的魔方结果页。", flush=True)
        for seconds in range(5, 0, -1):
            print(f"切回游戏倒计时 {seconds}", flush=True)
            if stop_requested.wait(1):
                print("已手动停止。", flush=True)
                return
    else:
        input("请先打开魔方结果页。按回车后有 5 秒切回游戏窗口……")
        time.sleep(5)
    try:
        print(run(Window(detailed_log=detailed_log), targets, targets is None or args.also_cp,
                  detailed_log=detailed_log, flame=args.flame, alert_volume=args.alert_volume,
                  max_rolls=args.max_rolls))
    except (RuntimeError, OSError) as error:
        if not isinstance(error, ManualStop):
            play_stop_sound((520, 330), args.alert_volume)
        message = str(error)
        if not detailed_log:
            message = message.partition("\n")[0]
        print(f"已停止。{message}")


if __name__ == "__main__":
    main()
