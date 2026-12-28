"""Reads the FM27 squad table from a screenshot. Runs locally: OCR for text, colour for stars/icons."""
import colorsys
import difflib
import os
import pickle
import re
import subprocess
import sys
import threading
import unicodedata
from datetime import date
from pathlib import Path

import cv2
import numpy as np

_engine = None
_lock = threading.Lock()

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
HEADERS = {
    "picked": "Picked", "inf": "Inf", "player": "Player", "position": "Position", "age": "Age",
    "nation": "Nation", "ability": "Ability", "potential": "Potential", "apps": "Apps", "gls": "Gls",
    "ast": "Ast", "avg": "Avg.", "form": "Form", "con": "CON", "shp": "Shp", "fatigue": "Fatigue",
    "mor": "Mor", "effectiveness": "Effectiveness", "value": "Transfer Value", "wage": "Wage",
    "expires": "Expires",
}
REQUIRED = ("player", "position", "ability")
ICONS = ("con", "shp", "fatigue", "mor", "mor2")
BADGES = ("Inj", "Yth", "Loa", "Lst", "FtT", "Sus", "Int", "Wnt", "Unh", "Ill", "Trn", "Cup", "Ine", "Bid", "Lmp", "Rst")


class ReadError(Exception):
    pass


class Helper:
    """Runs this module's functions in a process of its own, so that closing it hands all of the text reader's memory back to Windows."""

    def __init__(self):
        self.lock, self.process = threading.Lock(), None

    def ask(self, name, *args):
        with self.lock:
            if not self.process or self.process.poll() is not None:
                self.process = subprocess.Popen([sys.executable.replace("pythonw", "python"), "-c", "import reader; reader.serve()"], cwd=Path(__file__).parent,
                                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=os.environ | {"OPENBLAS_NUM_THREADS": "1"},
                                                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
            try:
                pickle.dump((name, args), self.process.stdin, pickle.HIGHEST_PROTOCOL)
                self.process.stdin.flush()
                ok, result = pickle.load(self.process.stdout)
            except (OSError, EOFError, pickle.UnpicklingError):
                self._stop()
                raise ReadError("The text reader stopped unexpectedly. Try again.")
        if not ok:
            raise ReadError(result)
        return result

    def _stop(self):
        p, self.process = self.process, None
        if p:
            for end in (p.stdin, p.stdout):  # it leaves by itself once nobody is asking
                try:
                    end.close()
                except OSError:
                    pass

    def close(self):
        """-> False if it is busy, so try again later"""
        if not self.lock.acquire(blocking=False):
            return False
        try:
            self._stop()
        finally:
            self.lock.release()
        return True


def serve():
    """The helper's side: answer until the overlay closes the line."""
    lines, out = sys.stdin.buffer, os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)  # anything a library prints must not end up among the answers
    cv2.setNumThreads(2)
    while True:
        try:
            name, args = pickle.load(lines)
        except EOFError:
            return
        try:
            answer = True, globals()[name](*args)
        except ReadError as e:
            answer = False, str(e)
        except Exception as e:
            answer = False, f"Unexpected problem: {type(e).__name__}: {e}"
        pickle.dump(answer, out, pickle.HIGHEST_PROTOCOL)
        out.flush()


def engine():
    global _engine
    if _engine is None:
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
        from rapidocr.inference_engine.onnxruntime.main import OrtInferSession
        plain = OrtInferSession._init_sess_opts

        def calm(cfg):
            opts = plain(cfg)
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")  # otherwise idle threads run flat out while they wait
            return opts
        OrtInferSession._init_sess_opts = staticmethod(calm)
        _engine = RapidOCR(params={
            "Global.log_level": "warning",
            "Rec.lang_type": LangRec.LATIN, "Rec.ocr_version": OCRVersion.PPOCRV5,
            "Rec.model_type": ModelType.MOBILE,
            "EngineConfig.onnxruntime.intra_op_num_threads": 4})
    return _engine


def _norm(s):
    return re.sub(r"[^a-z]", "", s.lower())


def _match_header(text):
    t = _norm(text)
    if len(t) < 2:
        return None
    best, score = None, 0
    for key, label in HEADERS.items():
        r = difflib.SequenceMatcher(None, t, _norm(label)).ratio()
        if r > score:
            best, score = key, r
    return best if score >= 0.8 else None


def recognise(cells):
    """Read a list of single-line crops -> [(text, confidence)]"""
    if not cells:
        return []
    from rapidocr.ch_ppocr_rec.typings import TextRecInput
    with _lock:
        e = engine()
        if getattr(e, "text_rec", None) is None:
            e._load_rec_model()
        out = e.text_rec(TextRecInput(img=cells))
    return [(unicodedata.normalize("NFKC", t).strip(), float(c)) for t, c in zip(out.txts, out.scores)]


def ocr_words(img, scale):
    """Read everything: [(x0, y0, x1, y1, text)] in source pixels."""
    boxes = _boxes(img, scale)
    texts = recognise([_fit(img[int(y0):int(y1) + 1, int(x0):int(x1) + 1]) for x0, y0, x1, y1 in boxes])
    return [(*b, t) for b, (t, _c) in zip(boxes, texts)]


def _boxes(img, scale):
    big = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    with _lock:
        res = engine()(big, use_det=True, use_cls=False, use_rec=False)
    out = []
    for box in (res.boxes if res.boxes is not None else []):
        xs, ys = [p[0] / scale for p in box], [p[1] / scale for p in box]
        out.append((max(0, min(xs)), max(0, min(ys)), max(xs), max(ys)))
    return out


def _fit(c):
    f = 48 / c.shape[0]
    return cv2.resize(c, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)


def _find_table(img, scale):
    """Read lines of text from the top down until the column headings turn up."""
    lines = []
    for b in sorted(_boxes(img, scale), key=lambda b: b[1] + b[3]):
        cy = (b[1] + b[3]) / 2
        if lines and cy - lines[-1][0] < (b[3] - b[1]) * .5:
            lines[-1][1].append(b)
        else:
            lines.append((cy, [b]))
    seen = []
    for _, boxes in lines:
        texts = recognise([_fit(img[int(y0):int(y1) + 1, int(x0):int(x1) + 1]) for x0, y0, x1, y1 in boxes])
        words = [(*b, t) for b, (t, _c) in zip(boxes, texts)]
        seen += words
        cols = _find_header(words)
        if all(k in cols for k in REQUIRED):
            return cols, seen
    return _find_header(seen), seen


def _find_header(words):
    hits = [(w, _match_header(w[4])) for w in words]
    hits = [(w, k) for w, k in hits if k]
    best = []
    for w, _ in hits:
        cy, h = (w[1] + w[3]) / 2, w[3] - w[1]
        line = [(v, k) for v, k in hits if abs((v[1] + v[3]) / 2 - cy) < h * 0.6]
        if len({k for _, k in line}) > len({k for _, k in best}):
            best = line
    cols = {}
    for w, k in sorted(best, key=lambda t: t[0][0]):
        if k == "mor" and "mor" in cols:
            k = "mor2"
        cols.setdefault(k, w)
    return cols


def _rows(img, x0, x1, y0):
    """Row centres, from the gold/white/outline stars in the Ability column."""
    strip = img[y0:, x0:x1].astype(int)
    bright = strip.max(axis=2)
    bg = np.median(bright, axis=1, keepdims=True)
    on = ((bright - bg) > 60).sum(axis=1) >= 4
    runs, start = [], None
    for i, v in enumerate(list(on) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i))
            start = None
    merged = []
    for a, b in runs:
        if merged and a - merged[-1][1] <= 2:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    if not merged:
        return [], 0
    tall = np.median([b - a for a, b in merged])
    cent = [(a + b) / 2 + y0 for a, b in merged if b - a >= tall * 0.6]
    if len(cent) < 2:
        return cent, tall * 2
    pitch = float(np.median(np.diff(cent)))
    keep = [cent[0]]
    for c in cent[1:]:
        if c - keep[-1] > pitch * 1.6:
            break
        if c - keep[-1] > pitch * 0.6:
            keep.append(c)
    return keep, pitch


def _star_grid(img, rows, pitch, x0, x1):
    """x extent of the five-star strip, agreed across rows."""
    prof = []
    for y in rows:
        c = img[int(y - pitch * .3):int(y + pitch * .3) + 1, x0:x1].astype(int).max(axis=2)
        prof.append((c - np.median(c)).max(axis=0) > 45)
    xs = np.where(np.mean(prof, axis=0) > 0.5)[0]
    return (x0 + xs[0], x0 + xs[-1] + 1) if len(xs) else (x0, x1)


def _stars(img, y, pitch, sx0, sx1):
    """(gold, white). White stars are FM's 'might be this good' range."""
    w = (sx1 - sx0) / 5
    c = img[int(y - w * .6):int(y + w * .6) + 1, int(sx0):int(sx1)]
    c = cv2.resize(c, (200, 48), interpolation=cv2.INTER_CUBIC).astype(int)
    val, warm = c.max(axis=2), c[:, :, 2] - c[:, :, 0]
    is_gold, is_white = (val > 150) & (warm > 45), (val > 160) & (warm <= 45)
    gold = white = 0.0
    for i in range(5):
        # Cutoffs sit midway between filled and empty halves, measured at four screen scales.
        for x, cut in ((i * 40 + 8, .15), (i * 40 + 21, (.15, .2, .25, .35, .45)[i])):
            g, wh = is_gold[10:40, x:x + 11].mean(), is_white[10:40, x:x + 11].mean()
            if g + wh < cut:
                continue
            if g >= wh:
                gold += .5
            else:
                white += .5
    return gold, white


def _icon(img, y, pitch, x0, x1):
    """Icon colour as 0 (red) to 1 (green). None if grey or absent."""
    c = img[int(y - pitch * .4):int(y + pitch * .4) + 1, int(x0):int(x1)].reshape(-1, 3).astype(int)
    sat = c[(c.max(axis=1) - c.min(axis=1) > 90) & (c.max(axis=1) > 120)]
    if len(sat) < max(4, pitch * .2):
        return None
    b, g, r = np.median(sat, axis=0) / 255
    hue = colorsys.rgb_to_hsv(r, g, b)[0] * 360
    if hue > 300:
        hue = 0
    return round(min(hue / 120, 1), 2)


def _cell(img, y, pitch, x0, x1, half=.32, flat=False):
    """Crop a table cell tightly to its text. Loose crops make the recogniser drop letters."""
    c = img[max(0, int(round(y - pitch * half))):int(round(y + pitch * half)) + 1, max(0, int(x0)):int(x1)]
    lum = c.astype(int).max(axis=2)
    on = np.where((abs(lum - np.median(lum)) > 55).any(axis=0))[0]
    if not len(on):
        return None
    m = max(2, int(pitch * .15))
    c = c[:, max(0, on[0] - m):on[-1] + m + 1]
    if flat:  # text on a coloured background: redraw as white on black
        d = abs(c.astype(int) - np.median(c.reshape(-1, 3), axis=0)).max(axis=2)
        d = np.clip(d * 255 / max(np.percentile(d, 98), 1), 0, 255).astype(np.uint8)
        c = cv2.cvtColor(d, cv2.COLOR_GRAY2BGR)
    return _fit(c)


def _badge_cell(img, y, pitch, x0, x1):
    """Crop inside the coloured badge, so its edges aren't read as letters."""
    c = img[int(y), int(x0):int(x1)].astype(int)
    on = np.where(c.max(axis=1) - c.min(axis=1) > 90)[0]
    if len(on) < pitch * .3:
        return None
    return _cell(img, y, pitch, x0 + on[0] + 1, x0 + on[-1], flat=True)


def _clean_position(s):
    s = s.upper().replace(" ", "").replace("|", "/").replace("0", "D")
    s = re.sub(r"\(([RLC]+)(?=,|$)", r"(\1)", s)
    return re.sub(r"\(", " (", s.replace(",", ", ")).strip()


def _badge(s):
    m = difflib.get_close_matches(s.strip(), BADGES, 1, 0.5)
    return m[0] if m else s.strip()


def _picked(s):
    s = s.upper().replace(" ", "").replace("®", "R").replace("©", "C")
    m = re.match(r"^(GK|DM|D|WB|M|AM|ST)(?:\(?([RLC])\)?)?$", s)
    if m:
        return m[1] + (f" ({m[2]})" if m[2] else "")
    m = re.match(r"^S(\d{1,2})$", s.replace("I", "1").replace("O", "0"))
    return f"S{m[1]}" if m else ""


def read_squad(img):
    """BGR image -> {'players': [...], 'warnings': [...], 'game_date': str|None}"""
    H, W = img.shape[:2]
    top = img[:int(H * .4)]
    cols, words = _find_table(top, max(1.0, min(2.0, 4000 / W)))
    missing = [HEADERS[k] for k in REQUIRED if k not in cols]
    if missing:
        raise ReadError("This doesn't look like the squad list. Missing columns: " + ", ".join(missing))

    order = sorted(cols, key=lambda k: cols[k][0])
    left = {k: cols[k][0] for k in order}
    right = {k: (left[order[i + 1]] if i + 1 < len(order) else W) for i, k in enumerate(order)}
    hy = int(max(w[3] for w in cols.values())) + 1

    rows, pitch = _rows(img, int(left["ability"]) - 3, int(right["ability"]) - 3, hy)
    if not rows:
        raise ReadError("Found the squad list headings but no player rows.")

    spans = {"player": (1.52, None), "position": (-.15, None), "age": (-.15, 1.6), "wage": (-.15, None),
             "expires": (.55, 4.2), "picked": (.85, 4.5), "inf": (-.3, 1.4)}
    jobs = []
    for i, y in enumerate(rows):
        for k, (a, b) in spans.items():
            if k == "inf" and k not in cols:
                # The tiny "Inf" heading is often missed. By default it sits just left of Player.
                x0, x1 = left["player"] - 3.1 * pitch, left["player"] - .9 * pitch
                if _icon(img, y, pitch, x0, x1) is not None and (c := _badge_cell(img, y, pitch, x0, x1)) is not None:
                    jobs.append((i, k, c))
                continue
            if k not in cols:
                continue
            x0 = left[k] + a * pitch
            x1 = left[k] + b * pitch if b else right[k] - pitch * .2
            if k == "inf":
                if _icon(img, y, pitch, x0, x1) is not None and (c := _badge_cell(img, y, pitch, x0, x1)) is not None:
                    jobs.append((i, k, c))
                continue
            cell = _cell(img, y, pitch, x0, min(x1, W), flat=k == "picked")
            if cell is not None:
                jobs.append((i, k, cell))
    texts = recognise([j[2] for j in jobs])
    raw = [{} for _ in rows]
    for (i, k, _), t in zip(jobs, texts):
        raw[i][k] = t

    grids = {k: _star_grid(img, rows, pitch, int(left[k]) - 3, int(min(right[k] - 3, left[k] + pitch * 4)))
             for k in ("ability", "potential") if k in cols}
    players, warnings = [], []
    for i, y in enumerate(rows):
        r = raw[i]
        get = lambda k: r.get(k, ("", 1.0))[0]
        name = re.sub(r"^[^A-Za-zÀ-ÿ]+", "", get("player"))
        name = re.sub(r"^[a-z] (?=[A-ZÀ-Þ])", "", name)  # the person icon can read as a stray letter
        name = re.sub(r"(?<=[a-z])(?=[A-Z][a-z])", " ", name) if " " not in name else name
        p = {"name": name, "position": _clean_position(get("position")), "picked": _picked(get("picked")),
             "badge": _badge(get("inf")) if "inf" in r else "", "wage": get("wage"), "expires": get("expires")}
        m = re.search(r"\d{2}", get("age"))
        p["age"] = int(m[0]) if m else None
        for k in ("ability", "potential"):
            p[k], p[k + "_maybe"] = _stars(img, y, pitch, *grids[k]) if k in grids else (None, None)
        for k in ICONS:
            p[k] = _icon(img, y, pitch, left[k] - pitch * .3, left[k] + pitch * 1.6) if k in cols else None
        if len(name) < 3:
            warnings.append(f"Row {i + 1}: couldn't read the name")
        elif r["player"][1] < .8:
            warnings.append(f"{name}: name may be misread")
        if not parse_positions(p["position"]):
            warnings.append(f"{name}: couldn't read position '{p['position']}'")
        players.append(p)

    date = game_date([w for w in words if w[3] < H * .06])
    return {"players": players, "warnings": warnings, "game_date": date}


def game_date(words):
    """In-game date from the top bar, e.g. 'SUN 19/7/2026' -> '19 Jul 2026'"""
    for w in words:
        m = re.search(r"(\d{1,2})/(\d{1,2})/(20\d\d)", w[4])
        if m and 1 <= int(m[2]) <= 12:
            return f"{int(m[1])} {MONTHS[int(m[2]) - 1]} {m[3]}"
    return None


def clock(img, part=1.0):
    """The strip of FM27's top bar that holds its date. part: how much of the window's height the picture covers"""
    H, W = img.shape[0] / part, img.shape[1]
    return img[:int(H * .045), int(W * .6):int(W * .95)].copy()  # a copy, so the rest of the picture can be forgotten


def _square(strip):
    """On a square, so the text finder doesn't enlarge it."""
    square = np.zeros((strip.shape[1], strip.shape[1], 3), np.uint8)
    y = (square.shape[0] - strip.shape[0]) // 2
    square[y:y + strip.shape[0]] = strip
    return square


def banner(img, part=1.0):
    """The top middle of the screen, where the match page shows its big score."""
    H, W = img.shape[0] / part, img.shape[1]
    return img[:int(H * .22), int(W * .3):int(W * .7)].copy()


def has_score(strip):
    """Quick test for the match page, before spending several seconds reading all of it."""
    square = _square(strip)
    return any(re.fullmatch(r"\W*\d{1,2}\s*[-–]\s*\d{1,2}\W*", w[4]) for w in ocr_words(square, min(1.0, 600 / square.shape[1])))


_clock_spot = None  # (strip size, box) where the date was last found


def read_clock(strip):
    """In-game date from clock(), or None. Once it knows where the date is, it reads only that spot."""
    global _clock_spot
    if _clock_spot and _clock_spot[0] == strip.shape:
        x0, y0, x1, y1 = _clock_spot[1]
        pad = (y1 - y0) * 1.2  # room for a longer date
        spot = strip[int(y0):int(y1) + 1, max(0, int(x0 - pad)):int(x1 + pad) + 1]
        text, sure = recognise([_fit(spot)])[0]
        got = game_date([(0, 0, 0, 0, text)])
        if got and sure > .85 and _weekday_agrees(text):
            return got
    square = _square(strip)
    top = (square.shape[0] - strip.shape[0]) // 2
    words = ocr_words(square, min(1.0, 600 / square.shape[1]))
    here = next((w for w in words if game_date([w])), None)
    _clock_spot = (strip.shape, (here[0], max(0, here[1] - top), here[2], here[3] - top)) if here else None
    return game_date(words)


def _weekday_agrees(text):
    """FM27 shows 'SUN 19/7/2026'. If a digit was cut off or misread, the day of the week almost always gives it away."""
    m = re.search(r"([A-Z]{3})\W*(\d{1,2})/(\d{1,2})/(20\d\d)", text.upper())
    try:
        return bool(m) and date(int(m[4]), int(m[3]), int(m[2])).strftime("%a").upper() == m[1]
    except ValueError:
        return False


def read_live(img, search=False):
    """The match being played, if there is one."""
    import live
    return live.read(img, search)


def read_bar(strip):
    import live
    return live.read_bar(strip)


def read_other(img):
    """Any other screen: work out what it is and keep all its text, for structured reading later."""
    H, W = img.shape[:2]
    words = ocr_words(img, max(1.0, min(2.0, 4000 / W)))
    text = " ".join(w[4] for w in words).lower()
    kind = "other"
    for name, marks in (("match", ("match momentum", "match events", "xg graph")),
                        ("tactics", ("team shape", "team instructions")),
                        ("training", ("training load", "intensity", "session", "coaches"))):
        if sum(m in text for m in marks) >= 2:
            kind = name
            break
    import match
    detail = match.read_match(img, words) if kind == "match" else match.read_tactics(words) if kind == "tactics" else None
    return {"kind": kind, "detail": detail, "game_date": game_date([w for w in words if w[3] < H * .06]),
            "words": [[round(v) for v in w[:4]] + [w[4]] for w in words]}


def parse_positions(s):
    """'D/WB (R), M (C)' -> {'DR','WBR','MC'}"""
    out = set()
    for part in s.upper().split(","):
        m = re.match(r"^\s*([A-Z/]+)\s*(?:\(([RLC]+)\))?\s*$", part)
        if not m:
            continue
        for line in m[1].split("/"):
            if line == "GK":
                out.add("GK")
            elif line == "DM":
                out.add("DM")
            elif line in ("D", "WB", "M", "AM", "ST") and m[2]:
                out |= {line + side for side in m[2]}
    return out
