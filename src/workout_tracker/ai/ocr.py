from __future__ import annotations

from datetime import date
from io import BytesIO
import re
import subprocess

from workout_tracker.schemas import SetEntry, WorkoutExtraction

LBS_TO_KG = 0.45359237

MONTH_MAP = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

# Common non-exercise UI chrome lines in gym tracker screenshots.
IGNORED_HEADERS = {
    "set",
    "sets",
    "previous",
    "prev",
    "kg",
    "kgs",
    "lb",
    "lbs",
    "weight",
    "load",
    "reps",
    "rep",
    "rpe",
    "rir",
    "rest",
    "notes",
    "note",
    "add set",
    "add exercise",
    "add exercises",
    "finish",
    "finish workout",
    "cancel",
    "cancel workout",
    "save",
    "done",
    "edit",
    "history",
    "profile",
    "exercises",
    "exercise",
    "exercise name",
    "name",
    "time",
    "rest time",
    "workout",
    "workouts",
    "summary",
    "workout summary",
    "duration",
    "volume",
    "total volume",
    "records",
    "prs",
    "personal records",
    "strength log",
    "log workout",
    "start workout",
    "rest timer",
    "timer",
    "warm up",
    "warmup",
    "cooldown",
    "customize charts",
    "primary muscles",
    "secondary muscles",
    "untargeted muscles",
    "gear",
}

# Section headings that appear below the sets table in full-page Garmin Connect screenshots.
GARMIN_FOOTER_SECTION_RE = re.compile(
    r"^(?:customize\s+charts|heart\s+rate|temperature|timing|self\s*evaluation|"
    r"training\s+effect|workout\s+details|time\s+in\s+zones|calories)\b",
    re.IGNORECASE,
)

DATE_ISO_RE = re.compile(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b")
DATE_DMY_RE = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2})\b")
DATE_MONTH_FIRST_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d{2}))?\b",
    re.IGNORECASE,
)
DATE_DAY_FIRST_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\.?(?:,?\s+(20\d{2}))?\b",
    re.IGNORECASE,
)

# Table header line, e.g. "SET  PREVIOUS  KG  REPS" or "SET  LBS  REPS"
TABLE_HEADER_RE = re.compile(
    r"^(?:set|sets|#)?\s*(?:previous|prev)?\s*(?:weight|load|kg|kgs|lb|lbs)?\s*(?:reps?|rpe)?\s*$",
    re.IGNORECASE,
)

# Garmin Connect / desktop wide table row:
# "[marker] Exercise Name  0:37.0  1:11.0  10  59 kg  590 kg" (or "-- --" / "Bodyweight Bodyweight")
TIME_TOKEN = r"(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,:]\d)?"
REST_TOKEN = rf"(?:{TIME_TOKEN}|\d{{3,4}}[.,]\d)"
DASH_TOKEN = r"(?:--+|—|–|-)"
BODYWEIGHT_TOKEN = r"(?:body\s*weight|bw)"
DASH_NOISE_TOKEN = r"(?:[-—–_~=\"“”'`]{1,4})"
WEIGHT_TOKEN = r"\d[\d,]*(?:[.,]\d+)?\s*(?:kg|kgs|lb|lbs)?"
GARMIN_TABLE_ROW_RE = re.compile(
    rf"^(?P<exercise>.+?)\s+"
    rf"(?P<duration>{TIME_TOKEN})"
    rf"(?:\s+(?P<rest>{REST_TOKEN}|{DASH_TOKEN}))?\s+"
    rf"(?P<reps>\d{{1,3}}|{DASH_TOKEN})\s+"
    rf"(?P<weight>{WEIGHT_TOKEN}|{BODYWEIGHT_TOKEN}|{DASH_TOKEN})"
    rf"(?:\s+(?P<volume>{WEIGHT_TOKEN}|{BODYWEIGHT_TOKEN}|{DASH_NOISE_TOKEN}))?"
    rf"(?:\s+(?:gear))?$",
    re.IGNORECASE,
)
WEIGHT_VALUE_UNIT_RE = re.compile(r"^(\d[\d,]*(?:[.,]\d+)?)\s*(kg|kgs|lb|lbs)?$", re.IGNORECASE)
LEADING_SET_MARKER_RE = re.compile(
    r"^(?:"
    r"[\u2460-\u2473\u24ea]"
    r"|\(\s*[^()\s]{0,3}\s*\)"
    r"|\[\s*[^\[\]\s]{0,3}\s*\]"
    r"|\d{1,2}[.)]?"
    r"|[©®@°•○◯●◉◎][A-Za-z0-9©®@°•)\]]{0,3}"
    r"|[A-Za-z0-9©®@]{1,2}[©®@][)\]]?"
    r"|[OQ0][)\]]?"
    r"|[A-Za-z0-9©®@]{1,2}[)\]]"
    r")\s+"
)

# Shorthand "3 x 8 @ 80 kg" or "3x8 80kg" or "3 x 8 - 80 lbs"
SETS_BY_REPS_AT_WEIGHT_RE = re.compile(
    r"^(\d{1,2})\s*[x×*]\s*(\d{1,3})\s*(?:@|at|-|:)?\s*(\d+(?:[.,]\d+)?)\s*(kg|kgs|lb|lbs)\b",
    re.IGNORECASE,
)

# Inline "Set 1: 80 kg x 8" or "80kg x 8 reps" or "1. 80.5 x 6"
WEIGHT_BY_REPS_RE = re.compile(
    r"^(?:(?:set\s*|s)(\d{1,2})[:.)\s-]+|(\d{1,2})[.)]\s+)?"
    r"(\d+(?:[.,]\d+)?)\s*(kg|kgs|lb|lbs)?\s*[x×*]\s*(\d{1,3})\s*(?:reps?)?$",
    re.IGNORECASE,
)

# Same-line exercise + set, e.g. "Bench Press: 80 kg x 8" or "Overhead Press 50kg x 8"
EXERCISE_INLINE_SET_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9\s()/'&-]{1,48}?)[\s:–-]+(\d+(?:[.,]\d+)?)\s*(kg|kgs|lb|lbs)?\s*[x×*]\s*(\d{1,3})\s*(?:reps?)?$",
    re.IGNORECASE,
)

# Tabular row: "1  [optional previous like 75kg x 8 or -]  80.0 [kg]  8 [reps]"
PREVIOUS_COL_RE = re.compile(
    r"^(?:(?:\d+(?:[.,]\d+)?\s*(?:kg|kgs|lb|lbs)?\s*[x×*]\s*\d{1,3})|[-—–]+)\s+",
    re.IGNORECASE,
)
TABULAR_SET_RE = re.compile(
    r"^(?:s|set\s*)?(\d{1,2}|w|d|f)\s+(.+)$",
    re.IGNORECASE,
)
WEIGHT_AND_REPS_PAIR_RE = re.compile(
    r"^(\d+(?:[.,]\d+)?)\s*(kg|kgs|lb|lbs)?(?:\s*[-/|]?\s+|\s+)(\d{1,3})\s*(?:reps?)?$",
    re.IGNORECASE,
)

STATUS_BAR_RE = re.compile(r"^\d{1,2}:\d{2}(?:\s*[ap]m)?$|^[\d.,]+\s*(?:%|gb|mb|kb|min|mins|m|h|hr|hrs|sec|s)$", re.IGNORECASE)
DURATION_STAT_RE = re.compile(r"^\d+\s*h(?:\s*\d+\s*m)?$|^\d+\s*m(?:\s*\d+\s*s)?$", re.IGNORECASE)
SUMMARY_VOLUME_RE = re.compile(r"^[\d,]+(?:\.\d+)?\s*(?:kg|kgs|lb|lbs)$", re.IGNORECASE)
ATTEMPTED_SET_HINT_RE = re.compile(
    r"(?:\b(?:kg|kgs|lb|lbs|reps?)\b|[x×*]|\?\?|\bblurred\b|\[|\bset\s*\d|^\d{1,2}\s+\S)",
    re.IGNORECASE,
)


class OcrError(RuntimeError):
    """Raised when local OCR execution fails."""


def _preprocess_for_ocr(image_bytes: bytes) -> bytes:
    """Optionally grayscale, auto-invert dark mode, and upscale small screenshots using Pillow."""
    try:
        from PIL import Image, ImageOps, ImageStat
    except ImportError:
        return image_bytes

    try:
        with Image.open(BytesIO(image_bytes)) as img:
            gray = ImageOps.grayscale(img)

            # Dark-mode workout screenshots have dark backgrounds; invert for higher Tesseract accuracy.
            mean_luminance = ImageStat.Stat(gray).mean[0]
            if mean_luminance < 128:
                gray = ImageOps.invert(gray)

            gray = ImageOps.autocontrast(gray, cutoff=1)

            width, height = gray.size
            max_dim = max(width, height)
            if max_dim < 1600:
                scale = 3
            elif max_dim < 3200:
                scale = 2
            else:
                scale = 1

            if scale > 1:
                resampling = getattr(Image, "Resampling", Image).LANCZOS
                gray = gray.resize((width * scale, height * scale), resampling)

            out = BytesIO()
            gray.save(out, format="PNG")
            return out.getvalue()
    except Exception:
        return image_bytes


def run_tesseract_ocr(
    image_bytes: bytes,
    *,
    tesseract_cmd: str = "tesseract",
    lang: str = "eng",
    timeout_seconds: float = 20.0,
) -> str:
    """Run local Tesseract OCR on image bytes via stdin/stdout without touching external networks."""
    processed_bytes = _preprocess_for_ocr(image_bytes)
    cmd = [
        tesseract_cmd,
        "stdin",
        "stdout",
        "-l",
        lang,
        "--psm",
        "6",
        "--oem",
        "3",
    ]
    try:
        result = subprocess.run(
            cmd,
            input=processed_bytes,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except FileNotFoundError as exc:
        raise OcrError(
            f"Local OCR binary '{tesseract_cmd}' is not installed. "
            "Install tesseract-ocr (e.g. 'brew install tesseract' on macOS or 'apt-get install tesseract-ocr' on Linux)."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise OcrError(f"Local OCR timed out after {timeout_seconds:.0f}s.") from exc
    except OSError as exc:
        raise OcrError(f"Failed to execute local OCR: {exc}") from exc

    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise OcrError(f"Tesseract OCR failed (exit {result.returncode}): {stderr or 'unknown error'}")

    return result.stdout.decode("utf-8", errors="replace")


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _extract_workout_date(lines: list[str], *, today: date | None = None) -> date | None:
    ref_year = (today or date.today()).year
    for raw_line in lines[:12]:
        line = raw_line.strip()
        if not line:
            continue

        m = DATE_ISO_RE.search(line)
        if m:
            parsed = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if parsed:
                return parsed

        m = DATE_MONTH_FIRST_RE.search(line)
        if m:
            month = MONTH_MAP[m.group(1).lower()]
            day = int(m.group(2))
            year = int(m.group(3)) if m.group(3) else ref_year
            parsed = _safe_date(year, month, day)
            if parsed:
                return parsed

        m = DATE_DAY_FIRST_RE.search(line)
        if m:
            day = int(m.group(1))
            month = MONTH_MAP[m.group(2).lower()]
            year = int(m.group(3)) if m.group(3) else ref_year
            parsed = _safe_date(year, month, day)
            if parsed:
                return parsed

        m = DATE_DMY_RE.search(line)
        if m:
            first, second, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
            # Prefer month/day if first <= 12 and second > 12, else day/month then month/day.
            if first > 12:
                parsed = _safe_date(year, second, first)
            elif second > 12:
                parsed = _safe_date(year, first, second)
            else:
                parsed = _safe_date(year, first, second) or _safe_date(year, second, first)
            if parsed:
                return parsed

    return None


def _clean_line(line: str) -> str:
    # Normalize unicode spaces, dashes, multiplication signs, and trailing checkmarks.
    text = line.replace("\u00a0", " ").strip()
    text = re.sub(r"[✓✔☑✅□☐•·]+$", "", text).strip()
    text = re.sub(r"\s+[vV]$", "", text).strip()
    text = re.sub(r"\s{2,}", " ", text)
    return text


def _to_kg(raw_weight: str, unit: str | None, default_unit: str) -> float:
    cleaned = raw_weight.strip()
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(",", "")
    elif re.match(r"^\d{1,3}(?:,\d{3})+$", cleaned):
        cleaned = cleaned.replace(",", "")
    else:
        cleaned = cleaned.replace(",", ".")
    value = float(cleaned)
    effective_unit = (unit or default_unit).lower()
    if effective_unit.startswith("lb"):
        return round(value * LBS_TO_KG, 1)
    return round(value, 2)


def _is_valid_set_values(weight_kg: float, reps: int, *, allow_bodyweight: bool = False) -> bool:
    min_weight = 0.0 if allow_bodyweight else 0.0001
    return weight_kg >= min_weight and 1 <= reps <= 100


def _strip_leading_set_marker(raw: str) -> str:
    cleaned = raw.strip()
    while True:
        updated = LEADING_SET_MARKER_RE.sub("", cleaned, count=1).strip()
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


def _looks_like_exercise_header(line: str) -> bool:
    normalized = re.sub(r"^\d+[.)]\s+", "", line).strip()
    lower = normalized.lower()
    if not normalized or len(normalized) > 60:
        return False
    if lower in IGNORED_HEADERS:
        return False
    if STATUS_BAR_RE.match(normalized) or DURATION_STAT_RE.match(normalized):
        return False
    if SUMMARY_VOLUME_RE.match(normalized):
        return False
    if DATE_ISO_RE.search(normalized) or DATE_MONTH_FIRST_RE.search(normalized) or DATE_DAY_FIRST_RE.search(normalized):
        return False
    if re.search(r"\b\d+\s*sets?\b", lower):
        return False
    # Must contain at least two consecutive letters and not be dominated by digits/punctuation.
    if not re.search(r"[A-Za-z]{2,}", normalized):
        return False
    digit_count = sum(ch.isdigit() for ch in normalized)
    alpha_count = sum(ch.isalpha() for ch in normalized)
    if digit_count > 0 and digit_count >= alpha_count:
        return False
    if re.search(r"[\[\]?]{2,}|glare|blurred|cropped", lower):
        return False
    return True


def _clean_exercise_name(line: str) -> str:
    cleaned = re.sub(r"^(?:\d+[.)]\s+|[•\-*]\s+)", "", line).strip()
    cleaned = re.sub(r"[:–-]+$", "", cleaned).strip()
    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def _detect_table_header_unit(line: str) -> str | None:
    if any(ch.isdigit() for ch in line):
        return None
    tokens = re.findall(r"[A-Za-z#]+", line.lower())
    if not tokens:
        return None
    header_keywords = {
        "set",
        "sets",
        "#",
        "exercise",
        "name",
        "time",
        "duration",
        "rest",
        "previous",
        "prev",
        "kg",
        "kgs",
        "lb",
        "lbs",
        "weight",
        "load",
        "reps",
        "rep",
        "rpe",
        "rir",
        "volume",
        "total",
    }
    if len(tokens) >= 2 and all(t in header_keywords for t in tokens):
        if "lb" in tokens or "lbs" in tokens:
            return "lb"
        if "kg" in tokens or "kgs" in tokens:
            return "kg"
        return "keep"
    return None


def parse_workout_text(ocr_text: str, *, today: date | None = None) -> WorkoutExtraction:
    """Parse OCR text from a strength-training screenshot into structured WorkoutExtraction."""
    raw_lines = [line.strip() for line in ocr_text.splitlines() if line.strip()]
    workout_date = _extract_workout_date(raw_lines, today=today)

    sets: list[SetEntry] = []
    unreadable_regions: list[str] = []
    current_exercise: str | None = None
    active_unit = "kg"
    per_exercise_count: dict[str, int] = {}
    saw_garmin_table = False

    def add_set(
        exercise: str,
        weight_kg: float,
        reps: int,
        set_number: int | None,
        *,
        allow_bodyweight: bool = False,
    ) -> bool:
        if not _is_valid_set_values(weight_kg, reps, allow_bodyweight=allow_bodyweight):
            return False
        next_num = per_exercise_count.get(exercise, 0) + 1
        final_set_num = set_number if (set_number is not None and set_number > 0) else next_num
        per_exercise_count[exercise] = max(next_num, final_set_num)
        sets.append(
            SetEntry(
                exercise=exercise,
                weight_kg=weight_kg,
                reps=reps,
                set_number=final_set_num,
            )
        )
        return True

    for raw_line in raw_lines:
        line = _clean_line(raw_line)
        if not line:
            continue

        # 0. Stop parsing once we hit post-table charts/stats in full-page Garmin screenshots.
        if saw_garmin_table and GARMIN_FOOTER_SECTION_RE.match(line):
            break

        # 1. Table column headers (e.g. "Set  Exercise Name  Time  Rest  Reps  Weight  Volume")
        header_unit = _detect_table_header_unit(line)
        if header_unit is not None:
            if header_unit in {"kg", "lb"}:
                active_unit = header_unit
            continue

        # 1b. Wide desktop table row (Garmin Connect style):
        #     "[marker] Exercise Name  0:37.0  1:11.0  10  59 kg  590 kg"
        m = GARMIN_TABLE_ROW_RE.match(line)
        if m:
            exercise_name = _clean_exercise_name(_strip_leading_set_marker(m.group("exercise")))
            if _looks_like_exercise_header(exercise_name):
                saw_garmin_table = True
                current_exercise = exercise_name
                reps_token = m.group("reps").strip()
                weight_token = m.group("weight").strip()

                if not reps_token.isdigit():
                    unreadable_regions.append(f"{exercise_name}: {line}")
                    continue

                reps = int(reps_token)
                if re.fullmatch(DASH_TOKEN, weight_token) or re.fullmatch(
                    BODYWEIGHT_TOKEN, weight_token, re.IGNORECASE
                ):
                    weight_kg = 0.0
                    is_bodyweight = True
                else:
                    wm = WEIGHT_VALUE_UNIT_RE.match(weight_token)
                    if not wm:
                        unreadable_regions.append(f"{exercise_name}: {line}")
                        continue
                    weight_kg = _to_kg(wm.group(1), wm.group(2), active_unit)
                    is_bodyweight = False

                if not add_set(
                    exercise_name,
                    weight_kg,
                    reps,
                    None,
                    allow_bodyweight=is_bodyweight,
                ):
                    unreadable_regions.append(f"{exercise_name}: {line}")
                continue

        # 2. Shorthand "3 x 8 @ 80 kg"
        m = SETS_BY_REPS_AT_WEIGHT_RE.match(line)
        if m:
            num_sets = int(m.group(1))
            reps = int(m.group(2))
            weight_kg = _to_kg(m.group(3), m.group(4), active_unit)
            exercise_name = current_exercise or "Unknown Exercise"
            if 1 <= num_sets <= 20 and _is_valid_set_values(weight_kg, reps):
                for _ in range(num_sets):
                    add_set(exercise_name, weight_kg, reps, None)
            else:
                unreadable_regions.append(f"Unparseable set line: {line}")
            continue

        # 3. Inline "80 kg x 8" or "Set 1: 80kg x 8"
        m = WEIGHT_BY_REPS_RE.match(line)
        if m:
            set_num_str = m.group(1) or m.group(2)
            set_num = int(set_num_str) if set_num_str else None
            weight_kg = _to_kg(m.group(3), m.group(4), active_unit)
            reps = int(m.group(5))
            exercise_name = current_exercise or "Unknown Exercise"
            if not add_set(exercise_name, weight_kg, reps, set_num):
                unreadable_regions.append(f"Out-of-range set values: {line}")
            continue

        # 4. Tabular row "1  [prev]  80.0 kg  8 reps"
        m = TABULAR_SET_RE.match(line)
        if m:
            set_token = m.group(1)
            rest = m.group(2).strip()
            set_num = int(set_token) if set_token.isdigit() else None

            # Strip optional "PREVIOUS" column (e.g., "75 kg x 8" or "-") before current weight/reps.
            pair_match = WEIGHT_AND_REPS_PAIR_RE.match(rest)
            if not pair_match:
                stripped = PREVIOUS_COL_RE.sub("", rest, count=1).strip()
                pair_match = WEIGHT_AND_REPS_PAIR_RE.match(stripped)

            if pair_match:
                weight_kg = _to_kg(pair_match.group(1), pair_match.group(2), active_unit)
                reps = int(pair_match.group(3))
                exercise_name = current_exercise or "Unknown Exercise"
                if not add_set(exercise_name, weight_kg, reps, set_num):
                    unreadable_regions.append(f"Out-of-range set values: {line}")
                continue
            elif current_exercise is not None and (
                re.search(r"[\d?\[\]]|\b(?:kg|kgs|lb|lbs|reps?|glare|blurred|cropped)\b", rest, re.IGNORECASE)
            ):
                unreadable_regions.append(f"{current_exercise}: {line}")
                continue

        # 5. Same-line exercise + set ("Bench Press 80kg x 8")
        m = EXERCISE_INLINE_SET_RE.match(line)
        if m:
            candidate_name = _clean_exercise_name(m.group(1))
            if _looks_like_exercise_header(candidate_name):
                current_exercise = candidate_name
                weight_kg = _to_kg(m.group(2), m.group(3), active_unit)
                reps = int(m.group(4))
                if not add_set(current_exercise, weight_kg, reps, None):
                    unreadable_regions.append(f"{current_exercise}: {line}")
                continue

        # 6. Exercise heading
        if _looks_like_exercise_header(line):
            current_exercise = _clean_exercise_name(line)
            continue

        # 7. Flag partial/corrupted lines that look like attempted set rows
        if current_exercise is not None and ATTEMPTED_SET_HINT_RE.search(line):
            if not SUMMARY_VOLUME_RE.match(line) and not STATUS_BAR_RE.match(line):
                unreadable_regions.append(f"{current_exercise}: {line}")

    if not sets and not unreadable_regions:
        unreadable_regions.append("No structured sets could be parsed from OCR text.")

    return WorkoutExtraction(
        workout_date=workout_date,
        sets=sets,
        unreadable_regions=unreadable_regions,
    )


def extract_workout_ocr(
    image_bytes: bytes,
    *,
    tesseract_cmd: str = "tesseract",
    lang: str = "eng",
) -> WorkoutExtraction:
    """Run local Tesseract OCR and parse the extracted text into a WorkoutExtraction."""
    ocr_text = run_tesseract_ocr(
        image_bytes,
        tesseract_cmd=tesseract_cmd,
        lang=lang,
    )
    return parse_workout_text(ocr_text)
