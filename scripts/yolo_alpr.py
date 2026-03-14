#!/usr/bin/env python3

import argparse
import json
import logging
import os
import re
import sys
from collections import defaultdict
from contextlib import redirect_stdout
from io import StringIO

import cv2
import numpy as np


def _clean_plate(s: str) -> str:
    s = s.upper()
    s = re.sub(r"[^A-Z0-9]", "", s)
    return s


def _plate_validity_bonus(text: str) -> float:
    if not text:
        return -0.25
    b = 0.0
    if len(text) == 7:
        b += 0.05
    elif len(text) < 6:
        b -= 0.25
    if re.match(r"^[0-9][A-Z]{3}[0-9]{3}$", text):
        b += 0.12
    if re.match(r"^[A-Z0-9]{6,8}$", text):
        b += 0.02
    return b


def _ca_positional_hint_bonus(text: str) -> float:
    # Common CA sequential format hint: 1ABC234
    if not text:
        return -0.15
    if len(text) != 7:
        return -0.08

    bonus = 0.0
    for i, ch in enumerate(text):
        expect_digit = i == 0 or i >= 4
        if expect_digit:
            if ch.isdigit():
                bonus += 0.02
            elif ch in {"O", "Q", "D", "I", "L", "Z", "S", "G", "T", "B"}:
                # Plausible OCR confusion for a digit position.
                bonus -= 0.015
            else:
                bonus -= 0.05
        else:
            if ch.isalpha():
                bonus += 0.02
                if ch in {"I", "O", "Q"}:
                    # Rare/ambiguous letters for many serial-style plates.
                    bonus -= 0.02
            elif ch in {"0", "1", "2", "5", "6", "7", "8"}:
                # Digit in alpha slot that could be OCR-confused.
                bonus -= 0.015
            else:
                bonus -= 0.05
    return bonus


def _ca_confusion_variants(text: str):
    text = _clean_plate(text)
    if len(text) < 6 or len(text) > 8:
        return [text] if text else []

    digit_to_alpha = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "7": "T", "8": "B", "9": "P"}
    alpha_to_digit = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "G": "6", "T": "7", "B": "8", "P": "9"}

    if len(text) == 7:
        target_digit_pos = {0, 4, 5, 6}
    else:
        target_digit_pos = {0, len(text) - 3, len(text) - 2, len(text) - 1}

    alpha_to_alpha = {
        "H": "M",
        "M": "H",
    }

    variants = {text}
    chars = list(text)
    per_pos_alts = []
    for i, ch in enumerate(chars):
        expect_digit = i in target_digit_pos
        alts = []
        if expect_digit and ch in alpha_to_digit:
            alts.append(alpha_to_digit[ch])
        elif (not expect_digit) and ch in digit_to_alpha:
            alts.append(digit_to_alpha[ch])
        if (not expect_digit) and ch in alpha_to_alpha:
            alts.append(alpha_to_alpha[ch])
        if alts:
            uniq = sorted(set(a for a in alts if a != ch))
            if uniq:
                per_pos_alts.append((i, uniq))

    for i, alts in per_pos_alts:
        for a in alts:
            v = chars.copy()
            v[i] = a
            variants.add("".join(v))

    # Allow up to two substitutions to recover common compound OCR confusions.
    for a_idx in range(len(per_pos_alts)):
        i, alts_i = per_pos_alts[a_idx]
        for b_idx in range(a_idx + 1, len(per_pos_alts)):
            j, alts_j = per_pos_alts[b_idx]
            for ai in alts_i:
                for bj in alts_j:
                    v = chars.copy()
                    v[i] = ai
                    v[j] = bj
                    variants.add("".join(v))

    return sorted(v for v in variants if v)


def _normalize_ca_char(ch: str, digit_pos: bool) -> str:
    if not ch:
        return ""
    m_digit = {
        "O": "0", "Q": "0", "D": "0",
        "I": "1", "L": "1",
        "Z": "2",
        "S": "5",
        "G": "6",
        "T": "7",
        "B": "8",
        "P": "9",
    }
    m_alpha = {
        "0": "O",
        "1": "I",
        "2": "Z",
        "5": "S",
        "6": "G",
        "7": "T",
        "8": "B",
        "9": "P",
    }
    if digit_pos:
        return m_digit.get(ch, ch)
    return m_alpha.get(ch, ch)


def _consensus_ca_plate(weighted_text_scores: dict) -> str:
    pool = [(t, float(s)) for t, s in weighted_text_scores.items() if len(t) == 7 and s > 0]
    if not pool:
        return ""
    pos_votes = [defaultdict(float) for _ in range(7)]
    for text, w in pool:
        for i, ch in enumerate(text):
            digit_pos = i == 0 or i >= 4
            norm = _normalize_ca_char(ch, digit_pos=digit_pos)
            if digit_pos and not norm.isdigit():
                continue
            if not digit_pos and not norm.isalpha():
                continue
            pos_votes[i][norm] += w
    out = []
    for i, votes in enumerate(pos_votes):
        if not votes:
            return ""
        out.append(max(votes.items(), key=lambda kv: kv[1])[0])
    plate = "".join(out)
    if re.match(r"^[0-9][A-Z]{3}[0-9]{3}$", plate):
        return plate
    return ""


def _bbox_iou(a: dict, b: dict) -> float:
    ax1, ay1 = float(a["x"]), float(a["y"])
    ax2, ay2 = ax1 + float(a["w"]), ay1 + float(a["h"])
    bx1, by1 = float(b["x"]), float(b["y"])
    bx2, by2 = bx1 + float(b["w"]), by1 + float(b["h"])

    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)
    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    a_area = max(0.0, (ax2 - ax1) * (ay2 - ay1))
    b_area = max(0.0, (bx2 - bx1) * (by2 - by1))
    union = a_area + b_area - inter
    if union <= 0:
        return 0.0
    return inter / union


def _safe_name(s: str) -> str:
    s = re.sub(r"[^A-Z0-9_-]", "", s.upper())
    return s or "PLATE"


def _order_quad_points(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype=np.float32)
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]
    d = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(d)]
    rect[3] = pts[np.argmax(d)]
    return rect


def _rectify_plate_crop(crop):
    if crop is None or crop.size == 0:
        return crop
    h, w = crop.shape[:2]
    if h < 8 or w < 8:
        return crop

    try:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        blur = cv2.GaussianBlur(gray, (3, 3), 0)
        edges = cv2.Canny(blur, 60, 160)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

        best_quad = None
        best_area = 0.0
        min_area = float(h * w) * 0.15
        for c in contours:
            peri = cv2.arcLength(c, True)
            if peri <= 0:
                continue
            approx = cv2.approxPolyDP(c, 0.02 * peri, True)
            if len(approx) != 4:
                continue
            quad = approx.reshape(4, 2).astype(np.float32)
            area = abs(float(cv2.contourArea(quad)))
            if area < min_area:
                continue
            if area > best_area:
                best_area = area
                best_quad = quad

        if best_quad is None:
            return crop

        rect = _order_quad_points(best_quad)
        (tl, tr, br, bl) = rect
        width_a = float(np.linalg.norm(br - bl))
        width_b = float(np.linalg.norm(tr - tl))
        max_w = int(max(width_a, width_b))
        height_a = float(np.linalg.norm(tr - br))
        height_b = float(np.linalg.norm(tl - bl))
        max_h = int(max(height_a, height_b))
        if max_w < 8 or max_h < 8:
            return crop

        dst = np.array(
            [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
            dtype=np.float32,
        )
        m = cv2.getPerspectiveTransform(rect, dst)
        warped = cv2.warpPerspective(crop, m, (max_w, max_h))
        if warped is None or warped.size == 0:
            return crop
        return warped
    except Exception:
        return crop


def _sharpness_score(img) -> float:
    try:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())
    except Exception:
        return 0.0


def _prepare_ocr_input(crop):
    # Rectify + enhance low-res plates before OCR.
    plate_img = _rectify_plate_crop(crop)
    gray = cv2.cvtColor(plate_img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray = clahe.apply(gray)
    gray = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, thr = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return thr


def _prepare_ocr_inputs(crop):
    plate_img = _rectify_plate_crop(crop)
    gray = cv2.cvtColor(plate_img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    base = clahe.apply(gray)
    base = cv2.resize(base, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    base = cv2.GaussianBlur(base, (3, 3), 0)

    _, otsu = cv2.threshold(base, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    adapt = cv2.adaptiveThreshold(
        base,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        3,
    )
    _, trunc = cv2.threshold(base, 170, 255, cv2.THRESH_TRUNC)

    return [
        (otsu, 1.00),
        (adapt, 0.95),
        (trunc, 0.85),
    ]


def _ocr_hypotheses(reader, crop, max_per_input: int = 3, max_total: int = 6):
    hyps = {}
    try:
        prepared = _prepare_ocr_inputs(crop)
    except Exception:
        prepared = [(crop, 1.0)]

    for ocr_in, prep_w in prepared:
        with redirect_stdout(StringIO()):
            ocr = reader.readtext(
                ocr_in,
                allowlist="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
                paragraph=False,
            )
        if not ocr:
            continue

        ranked = sorted(ocr, key=lambda x: float(x[2]) if len(x) > 2 else 0.0, reverse=True)
        for rank, token in enumerate(ranked[: max(1, int(max_per_input))]):
            text = _clean_plate(token[1] if len(token) > 1 else "")
            conf = float(token[2]) if len(token) > 2 else 0.0
            if not text:
                continue
            rank_w = 1.0 if rank == 0 else (0.78 if rank == 1 else 0.62)
            weight = prep_w * rank_w
            score = conf * weight
            cur = hyps.get(text)
            if cur is None or score > cur["score"]:
                hyps[text] = {
                    "text": text,
                    "ocr_conf": conf,
                    "weight": weight,
                    "score": score,
                }

    out = sorted(hyps.values(), key=lambda h: -float(h.get("score", 0.0)))
    return out[: max(1, int(max_total))]


def _maybe_save_crop(crop, save_crops: bool, crop_dir: str, crop_prefix: str, frame_idx: int, text: str, det_conf: float) -> str:
    if not save_crops or not crop_dir:
        return ""
    try:
        os.makedirs(crop_dir, exist_ok=True)
        fn = f"{crop_prefix}_f{int(frame_idx):06d}_{_safe_name(text)}_{int(round(det_conf * 1000)):04d}.jpg"
        out_path = os.path.join(crop_dir, fn)
        cv2.imwrite(out_path, crop)
        return out_path
    except Exception:
        return ""


def _track_add_top_sample(track: dict, sample: dict, top_k: int):
    arr = track["top_samples"]
    arr.append(sample)
    arr.sort(
        key=lambda s: -(
            float(s.get("det_conf", 0.0))
            * (1.0 + (float(s.get("sharpness", 0.0)) / 500.0))
        )
    )
    if len(arr) > top_k:
        del arr[top_k:]


def _track_add_fallback_sample(track: dict, sample: dict, top_k: int):
    arr = track["fallback_samples"]
    arr.append(sample)
    arr.sort(key=lambda s: -float(s.get("det_conf", 0.0)))
    if len(arr) > top_k:
        del arr[top_k:]


def _track_add_top_conf_sample(track: dict, sample: dict, top_k: int):
    arr = track["top_conf_samples"]
    arr.append(sample)
    arr.sort(
        key=lambda s: (
            -float(s.get("det_conf", 0.0)),
            -float(s.get("sharpness", 0.0)),
        )
    )
    if len(arr) > top_k:
        del arr[top_k:]


def _detect_plate_boxes(img, model, allow_non_plate: bool):
    h, w = img.shape[:2]
    with redirect_stdout(StringIO()):
        res = model.predict(source=img, verbose=False)
    if not res:
        return []

    r0 = res[0]
    boxes = getattr(r0, "boxes", None)
    if boxes is None or len(boxes) == 0:
        return []

    names = getattr(r0, "names", None)
    if names is None:
        names = getattr(model, "names", None)

    out = []
    for b in boxes:
        if not allow_non_plate and names is not None:
            try:
                cls_idx = int(b.cls[0].item())
                label = str(names.get(cls_idx, "")) if isinstance(names, dict) else str(names[cls_idx])
                if "plate" not in label.lower():
                    continue
            except Exception:
                pass

        xyxy = b.xyxy[0].tolist()
        x1, y1, x2, y2 = [int(round(v)) for v in xyxy]
        x1 = max(0, min(x1, w - 1))
        x2 = max(0, min(x2, w))
        y1 = max(0, min(y1, h - 1))
        y2 = max(0, min(y2, h))
        if x2 <= x1 or y2 <= y1:
            continue

        crop = img[y1:y2, x1:x2]
        if crop is None or crop.size == 0:
            continue
        det_conf = float(b.conf[0].item()) if getattr(b, "conf", None) is not None else 0.0
        out.append(
            {
                "bbox": {
                    "x": float(x1) / float(w),
                    "y": float(y1) / float(h),
                    "w": float(x2 - x1) / float(w),
                    "h": float(y2 - y1) / float(h),
                },
                "det_conf": det_conf,
                "crop": crop,
                "sharpness": _sharpness_score(crop),
            }
        )
    return out


def _detect_in_frame(
    img,
    model,
    reader,
    allow_non_plate: bool,
    save_crops: bool = False,
    crop_dir: str = "",
    crop_prefix: str = "",
    frame_idx: int = 0,
):
    h, w = img.shape[:2]
    with redirect_stdout(StringIO()):
        res = model.predict(source=img, verbose=False)
    if not res:
        return []

    r0 = res[0]
    boxes = getattr(r0, "boxes", None)
    if boxes is None or len(boxes) == 0:
        return []

    names = getattr(r0, "names", None)
    if names is None:
        names = getattr(model, "names", None)

    cands = []
    for b in boxes:
        if not allow_non_plate and names is not None:
            try:
                cls_idx = int(b.cls[0].item())
                label = str(names.get(cls_idx, "")) if isinstance(names, dict) else str(names[cls_idx])
                if "plate" not in label.lower():
                    continue
            except Exception:
                pass

        xyxy = b.xyxy[0].tolist()
        x1, y1, x2, y2 = [int(round(v)) for v in xyxy]
        x1 = max(0, min(x1, w - 1))
        x2 = max(0, min(x2, w))
        y1 = max(0, min(y1, h - 1))
        y2 = max(0, min(y2, h))
        if x2 <= x1 or y2 <= y1:
            continue

        crop = img[y1:y2, x1:x2]
        det_conf = float(b.conf[0].item()) if getattr(b, "conf", None) is not None else 0.0

        ocr_hyps = _ocr_hypotheses(reader, crop, max_per_input=3, max_total=5)
        if not ocr_hyps:
            continue

        best = max(
            ocr_hyps,
            key=lambda h: float(h.get("ocr_conf", 0.0))
            * float(h.get("weight", 1.0))
            * max(
                0.0,
                1.0
                + _plate_validity_bonus(str(h.get("text", "")))
                + _ca_positional_hint_bonus(str(h.get("text", ""))),
            ),
        )
        text = _clean_plate(str(best.get("text", "")))
        ocr_conf = float(best.get("ocr_conf", 0.0))
        if not text:
            continue

        cand = {
            "plate": text,
            "confidence": det_conf * ocr_conf,
            "bbox": {
                "x": float(x1) / float(w),
                "y": float(y1) / float(h),
                "w": float(x2 - x1) / float(w),
                "h": float(y2 - y1) / float(h),
            },
        }
        if save_crops and crop_dir:
            out_path = _maybe_save_crop(crop, save_crops, crop_dir, crop_prefix, frame_idx, text, det_conf)
            if out_path:
                cand["crop_path"] = out_path
        cands.append(cand)
    return cands


def _infer(
    model,
    reader,
    *,
    image=None,
    video=None,
    frame_stride=1,
    allow_non_plate=False,
    save_crops=False,
    crop_dir="./clips/crops",
    crop_prefix="",
    top=5,
):
    if image:
        img = cv2.imread(image)
        if img is None:
            return [], "failed to read image"
        cands = _detect_in_frame(
            img,
            model,
            reader,
            allow_non_plate,
            save_crops=save_crops,
            crop_dir=crop_dir,
            crop_prefix=(crop_prefix or "image"),
            frame_idx=0,
        )
    else:
        cap = cv2.VideoCapture(video)
        if not cap.isOpened():
            return [], "failed to open video"
        stride = max(1, int(frame_stride))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if fps <= 0.0:
            fps = 30.0
        prefix = crop_prefix or os.path.splitext(os.path.basename(video))[0]
        idx = 0
        tracks = []
        max_gap = max(10, 3 * stride)
        top_k_samples = 24
        top_k_conf_samples = 12
        top_k_fallback_samples = 60

        def ensure_track(det):
            best_i = -1
            best_iou = 0.0
            for i, t in enumerate(tracks):
                if idx - t["last_frame"] > max_gap:
                    continue
                iou = _bbox_iou(det["bbox"], t["last_bbox"])
                if iou > best_iou:
                    best_iou = iou
                    best_i = i
            if best_i >= 0 and best_iou >= 0.2:
                return tracks[best_i]
            t = {
                "last_bbox": det["bbox"],
                "last_frame": idx,
                "text_scores": defaultdict(float),
                "raw_text_scores": defaultdict(float),
                "best_by_text": {},
                "best_raw_by_text": {},
                "best_any": None,
                "best_raw_any": None,
                "top_samples": [],
                "top_conf_samples": [],
                "fallback_samples": [],
            }
            tracks.append(t)
            return t

        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if idx % stride == 0:
                dets = _detect_plate_boxes(frame, model, allow_non_plate)
                for det in dets:
                    t = ensure_track(det)
                    t["last_bbox"] = det["bbox"]
                    t["last_frame"] = idx

                    _track_add_top_sample(
                        t,
                        {
                            "crop": det["crop"],
                            "bbox": det["bbox"],
                            "det_conf": float(det.get("det_conf", 0.0)),
                            "sharpness": float(det.get("sharpness", 0.0)),
                            "time_sec": float(idx) / fps,
                            "frame_idx": idx,
                        },
                        top_k_samples,
                    )
                    _track_add_top_conf_sample(
                        t,
                        {
                            "crop": det["crop"],
                            "bbox": det["bbox"],
                            "det_conf": float(det.get("det_conf", 0.0)),
                            "sharpness": float(det.get("sharpness", 0.0)),
                            "time_sec": float(idx) / fps,
                            "frame_idx": idx,
                        },
                        top_k_conf_samples,
                    )
                    _track_add_fallback_sample(
                        t,
                        {
                            "crop": det["crop"],
                            "bbox": det["bbox"],
                            "det_conf": float(det.get("det_conf", 0.0)),
                            "sharpness": float(det.get("sharpness", 0.0)),
                            "time_sec": float(idx) / fps,
                            "frame_idx": idx,
                        },
                        top_k_fallback_samples,
                    )
            idx += 1
        cap.release()

        for t in tracks:
            sample_map = {}
            for s in t.get("top_samples", []):
                key = (
                    int(s.get("frame_idx", 0)),
                    round(float(s.get("bbox", {}).get("x", 0.0)), 4),
                    round(float(s.get("bbox", {}).get("y", 0.0)), 4),
                    round(float(s.get("bbox", {}).get("w", 0.0)), 4),
                    round(float(s.get("bbox", {}).get("h", 0.0)), 4),
                )
                sample_map[key] = s
            for s in t.get("top_conf_samples", []):
                key = (
                    int(s.get("frame_idx", 0)),
                    round(float(s.get("bbox", {}).get("x", 0.0)), 4),
                    round(float(s.get("bbox", {}).get("y", 0.0)), 4),
                    round(float(s.get("bbox", {}).get("w", 0.0)), 4),
                    round(float(s.get("bbox", {}).get("h", 0.0)), 4),
                )
                sample_map[key] = s
            if len(sample_map) < 18:
                for s in t.get("fallback_samples", []):
                    key = (
                        int(s.get("frame_idx", 0)),
                        round(float(s.get("bbox", {}).get("x", 0.0)), 4),
                        round(float(s.get("bbox", {}).get("y", 0.0)), 4),
                        round(float(s.get("bbox", {}).get("w", 0.0)), 4),
                        round(float(s.get("bbox", {}).get("h", 0.0)), 4),
                    )
                    sample_map[key] = s
                    if len(sample_map) >= 18:
                        break
            samples = list(sample_map.values())
            for s in samples:
                ocr_hyps = _ocr_hypotheses(reader, s["crop"], max_per_input=3, max_total=6)
                if not ocr_hyps:
                    continue
                crop_path_cache = None
                for hyp in ocr_hyps:
                    text = _clean_plate(str(hyp.get("text", "")))
                    ocr_conf = float(hyp.get("ocr_conf", 0.0))
                    hyp_w = float(hyp.get("weight", 1.0))
                    if not text:
                        continue

                    sharp_w = min(1.5, 1.0 + (float(s.get("sharpness", 0.0)) / 1200.0))
                    raw_conf = float(s.get("det_conf", 0.0)) * ocr_conf
                    score = raw_conf * max(
                        0.0,
                        1.0 + _plate_validity_bonus(text) + _ca_positional_hint_bonus(text),
                    ) * sharp_w * hyp_w
                    weighted_raw_conf = raw_conf * hyp_w
                    t["raw_text_scores"][text] += weighted_raw_conf

                    variants = _ca_confusion_variants(text)
                    if not variants:
                        variants = [text]
                    for v in variants:
                        v_w = 1.0 if v == text else 0.82
                        t["text_scores"][v] += score * v_w

                    if crop_path_cache is None:
                        crop_path_cache = _maybe_save_crop(
                            s["crop"],
                            save_crops,
                            crop_dir,
                            prefix,
                            int(s.get("frame_idx", 0)),
                            text,
                            float(s.get("det_conf", 0.0)),
                        )
                    obs = {
                        "plate": text,
                        "confidence": raw_conf,
                        "bbox": s.get("bbox"),
                        "time_sec": float(s.get("time_sec", 0.0)),
                        "crop_path": crop_path_cache,
                    }
                    cur_t = t["best_by_text"].get(text)
                    if cur_t is None or float(obs["confidence"]) > float(cur_t.get("confidence", 0.0)):
                        t["best_by_text"][text] = obs
                    for v in variants:
                        cur_v = t["best_by_text"].get(v)
                        if cur_v is None or float(obs["confidence"]) > float(cur_v.get("confidence", 0.0)):
                            t["best_by_text"][v] = {
                                "plate": v,
                                "confidence": raw_conf,
                                "bbox": s.get("bbox"),
                                "time_sec": float(s.get("time_sec", 0.0)),
                                "crop_path": crop_path_cache,
                            }
                    cur_raw_t = t["best_raw_by_text"].get(text)
                    if cur_raw_t is None or float(obs["confidence"]) > float(cur_raw_t.get("confidence", 0.0)):
                        t["best_raw_by_text"][text] = obs
                    cur_any = t["best_any"]
                    if cur_any is None or float(obs["confidence"]) > float(cur_any.get("confidence", 0.0)):
                        t["best_any"] = obs
                    cur_raw_any = t["best_raw_any"]
                    if cur_raw_any is None or float(obs["confidence"]) > float(cur_raw_any.get("confidence", 0.0)):
                        t["best_raw_any"] = obs

        cands = []
        for t in tracks:
            if not t["text_scores"]:
                continue
            winner = _consensus_ca_plate(t["text_scores"])
            if not winner:
                winner = max(t["text_scores"].items(), key=lambda kv: kv[1])[0]
            raw_winner = ""
            if t["raw_text_scores"]:
                raw_winner = max(t["raw_text_scores"].items(), key=lambda kv: kv[1])[0]
            if raw_winner and len(raw_winner) >= 6:
                winner_score = float(t["text_scores"].get(winner, 0.0))
                raw_score = float(t["raw_text_scores"].get(raw_winner, 0.0))
                winner_ca = bool(re.match(r"^[0-9][A-Z]{3}[0-9]{3}$", winner))
                raw_ca = bool(re.match(r"^[0-9][A-Z]{3}[0-9]{3}$", raw_winner))
                if winner_score <= 0.0:
                    winner = raw_winner
                elif raw_ca and not winner_ca and raw_score >= (winner_score * 0.75):
                    winner = raw_winner
                elif raw_ca == winner_ca and raw_score >= (winner_score * 1.35):
                    winner = raw_winner
            if len(winner) < 6:
                continue
            obs = t["best_by_text"].get(winner) or t["best_raw_by_text"].get(winner) or t["best_any"] or t["best_raw_any"]
            if not obs:
                continue
            rank_score = float(t["text_scores"].get(winner, 0.0))
            cands.append(
                {
                    "plate": winner,
                    "confidence": float(obs.get("confidence", 0.0)),
                    "bbox": obs.get("bbox"),
                    "time_sec": float(obs.get("time_sec", 0.0)),
                    "crop_path": obs.get("crop_path", ""),
                    "_rank_score": rank_score,
                }
            )

    if not cands:
        return [], "no detections"

    cands.sort(
        key=lambda c: (
            -float(c.get("_rank_score", 0.0)),
            -float(c.get("confidence", 0.0)),
            c.get("plate", ""),
        )
    )
    for c in cands:
        c.pop("_rank_score", None)
    return cands[: max(1, int(top))], ""


def main() -> int:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=False)
    src.add_argument("--image")
    src.add_argument("--video")
    ap.add_argument("--model", default="yolov8n.pt")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--frame-stride", type=int, default=1)
    ap.add_argument("--save-crops", action="store_true")
    ap.add_argument("--crop-dir", default="./clips/crops")
    ap.add_argument("--crop-prefix", default="")
    ap.add_argument("--worker", action="store_true")
    ap.add_argument("--allow-non-plate", action="store_true")
    args = ap.parse_args()

    try:
        # Some libraries (ultralytics/easyocr) can emit progress/info messages to stdout,
        # which would break our JSON contract with the Go wrapper.
        # Ensure the only stdout we emit is the final JSON payload.
        os.environ.setdefault("ULTRALYTICS_VERBOSE", "False")

        with redirect_stdout(StringIO()):
            from ultralytics import YOLO
            from ultralytics.utils import LOGGER
            import easyocr

        try:
            LOGGER.setLevel(logging.ERROR)
        except Exception:
            pass

        with redirect_stdout(StringIO()):
            model = YOLO(args.model)

        with redirect_stdout(StringIO()):
            reader = easyocr.Reader(["en"], gpu=True)

        if args.worker:
            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                    cands, err_msg = _infer(
                        model,
                        reader,
                        image=req.get("image") or None,
                        video=req.get("video") or None,
                        frame_stride=int(req.get("frame_stride", args.frame_stride)),
                        allow_non_plate=bool(req.get("allow_non_plate", args.allow_non_plate)),
                        save_crops=bool(req.get("save_crops", args.save_crops)),
                        crop_dir=str(req.get("crop_dir", args.crop_dir)),
                        crop_prefix=str(req.get("crop_prefix", "")),
                        top=int(req.get("top", args.top)),
                    )
                    sys.stdout.write(json.dumps({"candidates": cands, "error": err_msg}) + "\n")
                    sys.stdout.flush()
                except Exception as e:
                    sys.stdout.write(json.dumps({"candidates": [], "error": str(e)}) + "\n")
                    sys.stdout.flush()
            return 0

        if bool(args.image) == bool(args.video):
            sys.stdout.write(json.dumps({"candidates": [], "error": "exactly one of --image or --video is required"}) + "\n")
            return 0

        cands, err_msg = _infer(
            model,
            reader,
            image=args.image,
            video=args.video,
            frame_stride=args.frame_stride,
            allow_non_plate=args.allow_non_plate,
            save_crops=args.save_crops,
            crop_dir=args.crop_dir,
            crop_prefix=args.crop_prefix,
            top=args.top,
        )
        if err_msg:
            sys.stdout.write(json.dumps({"candidates": cands, "error": err_msg}) + "\n")
            return 0
        sys.stdout.write(json.dumps({"candidates": cands}) + "\n")
        return 0

    except Exception as e:
        sys.stdout.write(json.dumps({"candidates": [], "error": str(e)}) + "\n")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
