"""
RockTranslate — Offline OCR with the PaddleOCR PP-OCRv6 models
Path: src/rocktranslate/core/ocr_local.py

Nothing of this is in the installer. When the user picks an offline model,
it is downloaded with its runtime into the user runtime directory:
    runtime/ocr/site/      numpy and onnxruntime wheels (from PyPI), unpacked
    runtime/ocr/<model>/   det.onnx, rec.onnx, rec.yml (from Hugging Face,
                           PaddlePaddle's official ONNX exports, Apache 2.0)
Three sizes, the user chooses: tiny (about 6 MB), small (about 31 MB),
medium (about 139 MB). Sizes and checksums are read live before download.

Reading a page (grey image, a few thousand pixels high):
    1. detection (DB): probability map of text, binarized, connected
       regions, each one a line box enlarged back to the line's size;
    2. recognition (CTC): each line cut out at full resolution, scaled to
       48 px high, decoded greedily with the model's character list.
No OpenCV or Pillow: the image work is plain numpy.

Author: RockTranslate Contributors
License: MIT License
"""

import hashlib
import json
import os
import platform
import re
import shutil
import sys
import threading
import urllib.request
import zipfile
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from loguru import logger

from .config_manager import config_db

HF_REPO = "PaddlePaddle/PP-OCRv6_{size}_{task}_onnx"
HF_FILE = "https://huggingface.co/{repo}/resolve/main/{name}"
HF_TREE = "https://huggingface.co/api/models/{repo}/tree/main"
PYPI_JSON = "https://pypi.org/pypi/{name}/json"
RUNTIME_PACKAGES = ("numpy", "onnxruntime")

# Model sizes in bytes (Hugging Face, June 2026), shown before the live check
MODEL_BYTES: Dict[str, Dict[str, Tuple[int, int]]] = {
    #          det (onnx, yml)        rec (onnx, yml)
    "tiny": {"det": (1780590, 883), "rec": (4462639, 55571)},
    "small": {"det": (9880512, 885), "rec": (21159378, 150579)},
    "medium": {"det": (62032837, 886), "rec": (76554979, 150580)},
}
SIZES = tuple(MODEL_BYTES)
RUNTIME_BYTES_ESTIMATE = 30 * 1024 * 1024   # numpy + onnxruntime wheels, about

# Detection (PP-OCRv6 det inference.yml) and recognition settings
DET_MEAN = (0.485, 0.456, 0.406)
DET_STD = (0.229, 0.224, 0.225)
DET_THRESH = 0.2
DET_BOX_THRESH = 0.45
DET_UNCLIP = 1.4
DET_MAX_SIDE = 1920
REC_HEIGHT = 48
REC_MIN_WIDTH = 320
REC_MAX_WIDTH = 3200
REC_BATCH = 8
REC_MIN_SCORE = 0.5


class OcrUnavailable(RuntimeError):
    """The offline engine or the chosen model is not downloaded."""


# ─────────────────────────────────────────────────────────────────────────────
# Where things live, what is installed
# ─────────────────────────────────────────────────────────────────────────────

def ocr_dir() -> str:
    return os.path.join(str(config_db.get_runtime_dir()), "ocr")


def site_dir() -> str:
    return os.path.join(ocr_dir(), "site")


def model_dir(size: str) -> str:
    if size not in SIZES:
        raise ValueError(f"unknown model size: {size}")
    return os.path.join(ocr_dir(), size)


def model_installed(size: str) -> bool:
    folder = model_dir(size)
    return all(os.path.isfile(os.path.join(folder, n)) for n in ("det.onnx", "rec.onnx", "rec.yml"))


def _activate_site() -> None:
    site = site_dir()
    if os.path.isdir(site) and site not in sys.path:
        sys.path.append(site)


def runtime_missing() -> List[str]:
    """The runtime packages that cannot be imported (after adding the downloaded ones)."""
    _activate_site()
    import importlib.util
    return [name for name in RUNTIME_PACKAGES if importlib.util.find_spec(name) is None]


def model_bytes(size: str) -> int:
    return sum(sum(pair) for pair in MODEL_BYTES[size].values())


def status() -> Dict[str, Any]:
    """What is installed, and the expected download sizes (no network)."""
    missing = runtime_missing()
    return {
        "runtime": not missing,
        "runtime_bytes": RUNTIME_BYTES_ESTIMATE if missing else 0,
        "models": [{"size": s, "installed": model_installed(s), "bytes": model_bytes(s)} for s in SIZES],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Download plan: exact files, sizes and checksums (PyPI and Hugging Face)
# ─────────────────────────────────────────────────────────────────────────────

def _get_json(url: str, timeout: float = 20.0) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "RockTranslate"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec - fixed https hosts
        return json.loads(response.read().decode("utf-8"))


def _glibc() -> Tuple[int, int]:
    name, version = platform.libc_ver()
    m = re.match(r"(\d+)\.(\d+)", version or "")
    return (int(m.group(1)), int(m.group(2))) if name == "glibc" and m else (0, 0)


def _platform_ok(plat: str) -> bool:
    machine = platform.machine().lower()
    arch = {"amd64": "x86_64", "x86_64": "x86_64", "arm64": "arm64", "aarch64": "aarch64"}.get(machine, machine)
    if sys.platform == "win32":
        return plat == ("win_arm64" if arch == "arm64" else "win_amd64")
    if sys.platform == "darwin":
        m = re.match(r"macosx_(\d+)_(\d+)_(\w+)$", plat)
        if not m:
            return False
        mac = tuple(int(x) for x in (platform.mac_ver()[0] or "0.0").split(".")[:2])
        wanted = {"arm64": ("arm64", "universal2"), "x86_64": ("x86_64", "universal2")}.get(arch, ())
        return m.group(3) in wanted and (int(m.group(1)), int(m.group(2))) <= mac
    m = re.match(r"manylinux_(\d+)_(\d+)_(\w+)$", plat)
    legacy = {"manylinux2014": (2, 17), "manylinux2010": (2, 12), "manylinux1": (2, 5)}
    if not m:
        m2 = re.match(r"(manylinux2014|manylinux2010|manylinux1)_(\w+)$", plat)
        if not m2:
            return False
        need, plat_arch = legacy[m2.group(1)], m2.group(2)
    else:
        need, plat_arch = (int(m.group(1)), int(m.group(2))), m.group(3)
    return plat_arch == ("aarch64" if arch in ("arm64", "aarch64") else arch) and need <= _glibc()


def wheel_rank(filename: str) -> Optional[int]:
    """How well a wheel fits this Python (higher is better), None if it does not run here."""
    parts = filename[:-4].split("-") if filename.endswith(".whl") else []
    if len(parts) < 5:
        return None
    py_tags, abi_tags, plat_tags = (p.split(".") for p in parts[-3:])
    major, minor = sys.version_info[:2]
    exact = f"cp{major}{minor}"
    if not any(_platform_ok(p) for p in plat_tags):
        return None
    if exact in py_tags and (exact in abi_tags or "none" in abi_tags):
        return 3
    if "abi3" in abi_tags:
        versions = [int(t[3:]) for t in py_tags if re.fullmatch(r"cp3\d+", t)]
        if versions and min(versions) <= minor:
            return 2
    if "none" in abi_tags and any(t in ("py3", f"py{major}{minor}") for t in py_tags):
        return 1
    return None


def _pick_wheel(name: str) -> Dict[str, Any]:
    data = _get_json(PYPI_JSON.format(name=name))
    best, best_rank = None, 0
    for item in data.get("urls") or []:
        if item.get("packagetype") != "bdist_wheel" or item.get("yanked"):
            continue
        rank = wheel_rank(item.get("filename", ""))
        if rank and rank > best_rank:
            best, best_rank = item, rank
    if not best:
        raise OcrUnavailable(f"no {name} build for this computer (Python {sys.version_info[0]}.{sys.version_info[1]}, "
                             f"{sys.platform} {platform.machine()})")
    return {"kind": "wheel", "name": name, "file": best["filename"], "url": best["url"],
            "bytes": int(best.get("size") or 0), "sha256": (best.get("digests") or {}).get("sha256")}


def _model_files(size: str) -> List[Dict[str, Any]]:
    files = []
    for task in ("det", "rec"):
        repo = HF_REPO.format(size=size, task=task)
        tree = {e.get("path"): e for e in _get_json(HF_TREE.format(repo=repo)) if isinstance(e, dict)}
        for name, local in (("inference.onnx", f"{task}.onnx"), ("inference.yml", f"{task}.yml")):
            entry = tree.get(name)
            if not entry:
                raise OcrUnavailable(f"{repo}/{name} not found")
            lfs = entry.get("lfs") or {}
            files.append({"kind": "model", "name": f"{size} {task}", "file": local,
                          "url": HF_FILE.format(repo=repo, name=name),
                          "bytes": int(lfs.get("size") or entry.get("size") or 0),
                          "sha256": lfs.get("oid") if lfs else None})
    return files


def download_plan(size: str) -> Dict[str, Any]:
    """The exact files to download for `size` (runtime included when missing) and their total size."""
    model_dir(size)
    files = [] if model_installed(size) else _model_files(size)
    files += [_pick_wheel(name) for name in runtime_missing()]
    return {"size": size, "files": files, "bytes": sum(f["bytes"] for f in files)}


# ─────────────────────────────────────────────────────────────────────────────
# Download, unpack, delete
# ─────────────────────────────────────────────────────────────────────────────

Progress = Callable[[int, int], None]


def _fetch(url: str, dest: str, expected: int, sha256: Optional[str], progress: Progress,
           done_before: int, total: int, cancel: threading.Event) -> int:
    tmp = dest + ".part"
    digest = hashlib.sha256()
    got = 0
    request = urllib.request.Request(url, headers={"User-Agent": "RockTranslate"})
    with urllib.request.urlopen(request, timeout=60) as response, open(tmp, "wb") as out:  # nosec - fixed https hosts
        while True:
            if cancel.is_set():
                raise InterruptedError("cancelled")
            chunk = response.read(256 * 1024)
            if not chunk:
                break
            out.write(chunk)
            digest.update(chunk)
            got += len(chunk)
            progress(done_before + got, total)
    if expected and got != expected:
        os.remove(tmp)
        raise IOError(f"incomplete download of {os.path.basename(dest)} ({got} of {expected} bytes)")
    if sha256 and digest.hexdigest() != sha256.lower():
        os.remove(tmp)
        raise IOError(f"checksum mismatch for {os.path.basename(dest)}")
    os.replace(tmp, dest)
    return got


def _unpack_wheel(path: str, target: str) -> None:
    root = os.path.realpath(target)
    with zipfile.ZipFile(path) as archive:
        for member in archive.namelist():
            out = os.path.realpath(os.path.join(target, member))
            if not (out == root or out.startswith(root + os.sep)):
                raise IOError(f"unsafe path in {os.path.basename(path)}: {member}")
        archive.extractall(target)


def download(size: str, progress: Progress, cancel: Optional[threading.Event] = None,
             plan: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Downloads the model `size` and, if missing, the runtime. Atomic: a failure leaves nothing half-installed."""
    cancel = cancel or threading.Event()
    plan = plan or download_plan(size)
    total = plan["bytes"]
    staging = os.path.join(ocr_dir(), f".download-{size}")
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging, exist_ok=True)
    done = 0
    try:
        for f in plan["files"]:
            done += _fetch(f["url"], os.path.join(staging, f["file"]), f["bytes"], f.get("sha256"),
                           progress, done, total, cancel)
        wheels = [f for f in plan["files"] if f["kind"] == "wheel"]
        if wheels:
            new_site = os.path.join(staging, "site")
            os.makedirs(new_site, exist_ok=True)
            for f in wheels:
                _unpack_wheel(os.path.join(staging, f["file"]), new_site)
            _merge_dir(new_site, site_dir())
        models = [f for f in plan["files"] if f["kind"] == "model"]
        if models:
            folder = model_dir(size)
            os.makedirs(folder, exist_ok=True)
            for f in models:
                os.replace(os.path.join(staging, f["file"]), os.path.join(folder, f["file"]))
        _activate_site()
        return {"status": "success", "size": size, "bytes": done}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _merge_dir(src: str, dest: str) -> None:
    os.makedirs(dest, exist_ok=True)
    for name in os.listdir(src):
        target = os.path.join(dest, name)
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        elif os.path.exists(target):
            os.remove(target)
        os.replace(os.path.join(src, name), target)


def delete_model(size: str) -> bool:
    _ENGINES.pop(size, None)
    folder = model_dir(size)
    if not os.path.isdir(folder):
        return False
    shutil.rmtree(folder, ignore_errors=True)
    if not any(model_installed(s) for s in SIZES):
        shutil.rmtree(site_dir(), ignore_errors=True)   # no model left: the runtime goes too
    return True


# ─────────────────────────────────────────────────────────────────────────────
# Character list of the recognition model
# ─────────────────────────────────────────────────────────────────────────────

def _yaml_scalar(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return json.loads(raw)
    return raw


def character_list(yml_text: str) -> List[str]:
    """The `character_dict` list of a PaddleOCR inference.yml (only that list is read)."""
    chars: List[str] = []
    inside, indent = False, 0
    for line in yml_text.splitlines():
        if not inside:
            m = re.match(r"^(\s*)character_dict:\s*$", line)
            if m:
                inside, indent = True, len(m.group(1))
            continue
        m = re.match(r"^(\s*)- ?(.*)$", line)
        if m and len(m.group(1)) >= indent:
            item = m.group(2)
            chars.append(_yaml_scalar(item) if item.strip() else " ")
            continue
        if line.strip() and len(line) - len(line.lstrip()) <= indent:
            break
    return chars


# ─────────────────────────────────────────────────────────────────────────────
# Image helpers (numpy only)
# ─────────────────────────────────────────────────────────────────────────────

def _resize(img: Any, height: int, width: int) -> Any:
    """Bilinear resize of a float HxW image."""
    import numpy as np
    h, w = img.shape
    ys = np.clip((np.arange(height) + 0.5) * h / height - 0.5, 0, h - 1)
    xs = np.clip((np.arange(width) + 0.5) * w / width - 0.5, 0, w - 1)
    y0 = np.floor(ys).astype(np.int64); x0 = np.floor(xs).astype(np.int64)
    y1 = np.minimum(y0 + 1, h - 1); x1 = np.minimum(x0 + 1, w - 1)
    wy = (ys - y0)[:, None]; wx = (xs - x0)[None, :]
    top = img[y0][:, x0] * (1 - wx) + img[y0][:, x1] * wx
    bottom = img[y1][:, x0] * (1 - wx) + img[y1][:, x1] * wx
    return top * (1 - wy) + bottom * wy


def _shrink(img: Any, factor: int) -> Any:
    """Area average by an integer factor (sharp downscale of a big page before detection)."""
    h, w = img.shape
    h2, w2 = h // factor, w // factor
    return img[:h2 * factor, :w2 * factor].reshape(h2, factor, w2, factor).mean(axis=(1, 3))


def text_regions(prob: Any, thresh: float = DET_THRESH) -> List[Tuple[int, int, int, int, float]]:
    """
    Connected regions of prob > thresh (8-neighbourhood) as (top, bottom,
    left, right, mean probability), found row by row on runs of pixels.
    """
    import numpy as np
    raw = prob > thresh
    mask = raw.copy()
    # dilation by one pixel to the right and down (as PaddleOCR's 2x2 kernel)
    mask[:, 1:] |= raw[:, :-1]
    mask[1:, :] |= mask[:-1, :].copy()
    # the score counts the text pixels only, not the ones added by the dilation
    zero = np.zeros((prob.shape[0], 1))
    csum = np.concatenate([zero, np.cumsum(np.where(raw, prob, 0.0), axis=1)], axis=1)
    ccount = np.concatenate([zero, np.cumsum(raw, axis=1)], axis=1)
    parent: List[int] = []
    boxes: List[List[float]] = []          # top, bottom, left, right, sum, count

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    prev: List[Tuple[int, int, int]] = []  # (start, end, label) of the row above
    for y in range(mask.shape[0]):
        row = mask[y]
        if not row.any():
            prev = []
            continue
        edges = np.flatnonzero(np.diff(np.concatenate([[False], row, [False]]).astype(np.int8)))
        runs: List[Tuple[int, int, int]] = []
        j = 0
        for k in range(0, len(edges), 2):
            s, e = int(edges[k]), int(edges[k + 1]) - 1
            label = -1
            while j < len(prev) and prev[j][1] < s - 1:
                j += 1
            t = j
            while t < len(prev) and prev[t][0] <= e + 1:
                other = find(prev[t][2])
                if label < 0:
                    label = other
                elif other != label:
                    parent[other] = label
                    a, b = boxes[label], boxes[other]
                    boxes[label] = [min(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), max(a[3], b[3]),
                                    a[4] + b[4], a[5] + b[5]]
                t += 1
            if label < 0:
                label = len(parent)
                parent.append(label)
                boxes.append([y, y, s, e, 0.0, 0])
            b = boxes[label]
            b[0], b[1] = min(b[0], y), max(b[1], y)
            b[2], b[3] = min(b[2], s), max(b[3], e)
            b[4] += float(csum[y, e + 1] - csum[y, s])
            b[5] += float(ccount[y, e + 1] - ccount[y, s])
            runs.append((s, e, label))
        prev = runs
    out = []
    for i in range(len(parent)):
        if find(i) == i and boxes[i][5]:
            t, b, l, r, total, count = boxes[i]
            out.append((int(t), int(b), int(l), int(r), total / count))
    return out


def reading_order(boxes: Sequence[Tuple[float, float, float, float]], width: float) -> List[Tuple[float, float, float, float]]:
    """
    Boxes (x0, y0, x1, y1) in reading order for one or two columns: the page
    is cut into bands at the lines that cross the middle; in each band the
    left column is read before the right one, each column row by row (the
    cells of a table row from left to right).
    """
    if not boxes:
        return []
    mid = width / 2.0
    spans = lambda b: b[0] < mid - 0.02 * width and b[2] > mid + 0.02 * width
    heights = sorted(b[3] - b[1] for b in boxes)
    tol = 0.5 * heights[len(heights) // 2]

    def rows(items):
        items = sorted(items, key=lambda b: (b[1] + b[3]) / 2)
        out, row, centre = [], [], None
        for b in items:
            c = (b[1] + b[3]) / 2
            if row and abs(c - centre) > tol:
                out += sorted(row, key=lambda r: r[0]); row = []
            row.append(b); centre = c if len(row) == 1 else centre
        return out + sorted(row, key=lambda r: r[0])

    ordered, band = [], []
    def flush():
        ordered.extend(rows([b for b in band if (b[0] + b[2]) / 2 < mid]))
        ordered.extend(rows([b for b in band if (b[0] + b[2]) / 2 >= mid]))
        band.clear()
    for b in sorted(boxes, key=lambda b: b[1]):
        if spans(b):
            flush(); ordered.append(b)
        else:
            band.append(b)
    flush()
    return ordered


# ─────────────────────────────────────────────────────────────────────────────
# The engine
# ─────────────────────────────────────────────────────────────────────────────

class LocalOcr:
    """PP-OCRv6 detection + recognition on a grey page image."""

    def __init__(self, size: str):
        if not model_installed(size):
            raise OcrUnavailable(f"model {size} is not downloaded")
        missing = runtime_missing()
        if missing:
            raise OcrUnavailable("runtime missing: " + ", ".join(missing))
        import onnxruntime as ort
        folder = model_dir(size)
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, min(8, os.cpu_count() or 1))
        providers = ["CPUExecutionProvider"]
        self.size = size
        self.det = ort.InferenceSession(os.path.join(folder, "det.onnx"), options, providers=providers)
        self.rec = ort.InferenceSession(os.path.join(folder, "rec.onnx"), options, providers=providers)
        with open(os.path.join(folder, "rec.yml"), encoding="utf-8") as f:
            chars = character_list(f.read())
        if not chars:
            meta = self.rec.get_modelmeta().custom_metadata_map.get("character", "")
            chars = meta.split("\n") if meta else []
        self.chars = ["\0"] + chars + [" "]   # CTC blank first, space last (PaddleOCR)

    # detection ---------------------------------------------------------------
    def detect(self, gray: Any) -> List[Tuple[float, float, float, float]]:
        """Line boxes (x0, y0, x1, y1) in pixels of `gray`."""
        import numpy as np
        img = gray.astype(np.float32)
        h, w = img.shape
        factor = 1
        while max(h, w) / (factor + 1) >= DET_MAX_SIDE * 0.75 and max(h, w) / factor > DET_MAX_SIDE:
            factor += 1
        small = _shrink(img, factor) if factor > 1 else img
        sh, sw = small.shape
        scale = min(1.0, DET_MAX_SIDE / max(sh, sw))
        th, tw = (max(32, int(round(sh * scale / 32)) * 32), max(32, int(round(sw * scale / 32)) * 32))
        resized = _resize(small, th, tw) / 255.0
        x = np.stack([(resized - m) / s for m, s in zip(DET_MEAN, DET_STD)])[None].astype(np.float32)
        prob = self.det.run(None, {self.det.get_inputs()[0].name: x})[0][0, 0]
        ky, kx = h / th, w / tw
        boxes = []
        for top, bottom, left, right, score in text_regions(prob):
            bw, bh = right - left + 1, bottom - top + 1
            if min(bw, bh) < 3 or score < DET_BOX_THRESH:
                continue
            d = bw * bh * DET_UNCLIP / (2.0 * (bw + bh))
            x0, x1 = max(0.0, (left - d) * kx), min(float(w), (right + 1 + d) * kx)
            y0, y1 = max(0.0, (top - d) * ky), min(float(h), (bottom + 1 + d) * ky)
            if x1 - x0 >= 4 and y1 - y0 >= 4:
                boxes.append((x0, y0, x1, y1))
        return reading_order(boxes, w)

    # recognition -------------------------------------------------------------
    def recognize(self, gray: Any, boxes: Sequence[Tuple[float, float, float, float]]) -> List[Tuple[str, float]]:
        import numpy as np
        crops = []
        for x0, y0, x1, y1 in boxes:
            crop = gray[int(y0):int(np.ceil(y1)), int(x0):int(np.ceil(x1))].astype(np.float32)
            ch, cw = crop.shape
            width = int(min(REC_MAX_WIDTH, max(8, round(REC_HEIGHT * cw / max(1, ch)))))
            crops.append(_resize(crop, REC_HEIGHT, width) if ch and cw else np.full((REC_HEIGHT, 8), 255.0))
        order = sorted(range(len(crops)), key=lambda i: crops[i].shape[1])
        results: List[Tuple[str, float]] = [("", 0.0)] * len(crops)
        for start in range(0, len(order), REC_BATCH):
            batch = order[start:start + REC_BATCH]
            width = max(REC_MIN_WIDTH, max(crops[i].shape[1] for i in batch))
            x = np.zeros((len(batch), 3, REC_HEIGHT, width), dtype=np.float32)
            for row, i in enumerate(batch):
                norm = (crops[i] / 255.0 - 0.5) / 0.5
                x[row, :, :, :norm.shape[1]] = norm
            probs = self.rec.run(None, {self.rec.get_inputs()[0].name: x})[0]
            for row, i in enumerate(batch):
                results[i] = self._decode(probs[row])
        return results

    def _decode(self, probs: Any) -> Tuple[str, float]:
        import numpy as np
        idx = probs.argmax(axis=-1)
        best = probs.max(axis=-1)
        keep = (idx != 0) & np.concatenate([[True], idx[1:] != idx[:-1]])
        chars = [self.chars[i] if i < len(self.chars) else "" for i in idx[keep]]
        text = "".join(chars).strip()
        return text, float(best[keep].mean()) if keep.any() else 0.0

    # page --------------------------------------------------------------------
    def read(self, gray: Any) -> List[Dict[str, Any]]:
        """The page's lines ({"text", "box": [x, y, w, h] as page fractions, "score"})."""
        h, w = gray.shape
        boxes = self.detect(gray)
        lines = []
        for (x0, y0, x1, y1), (text, score) in zip(boxes, self.recognize(gray, boxes)):
            if text and score >= REC_MIN_SCORE:
                lines.append({"text": text, "box": [x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h],
                              "score": round(score, 3)})
        return lines


_ENGINES: Dict[str, LocalOcr] = {}
_ENGINE_LOCK = threading.Lock()


def engine(size: str) -> LocalOcr:
    with _ENGINE_LOCK:
        if size not in _ENGINES:
            _ENGINES[size] = LocalOcr(size)
            logger.info(f"Offline OCR loaded: PP-OCRv6 {size}")
        return _ENGINES[size]


def read_gray(data: bytes, width: int, height: int, size: str) -> List[Dict[str, Any]]:
    """Reads a page given as raw 8-bit grey pixels (width x height)."""
    if width <= 0 or height <= 0 or len(data) != width * height:
        raise ValueError("bad image size")
    ocr = engine(size)          # raises OcrUnavailable before numpy is needed
    import numpy as np
    gray = np.frombuffer(data, dtype=np.uint8).reshape(height, width)
    return ocr.read(gray)
