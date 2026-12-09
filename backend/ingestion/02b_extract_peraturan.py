"""
Langkah 2b: PDF peraturan -> teks bersih, satu file .txt per peraturan.

Dibaca dari data/peraturan/manifest.json. Hasilnya disimpan di data/peraturan_text/<slug>.txt
supaya bisa dicek (dan diperbaiki dengan tangan) sebelum dipotong menjadi chunk di langkah 2c.

    pip install pymupdf
    python ingestion/02b_extract_peraturan.py              # semua peraturan
    python ingestion/02b_extract_peraturan.py --only pp-11-2017

PDF hasil scan (tanpa teks) tidak bisa dibaca langsung. Untuk itu isi "manual_text" di manifest dengan
path file .txt hasil OCR yang sudah kamu cek; skrip ini akan memakai file itu sebagai gantinya.
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "data" / "peraturan"
OUT_DIR = ROOT / "data" / "peraturan_text"

MIN_CHARS_PER_PAGE = 120      # di bawah ini dianggap PDF scan
REPEAT_RATIO = 0.30           # baris pendek yang muncul di >30% halaman = header/footer


def read_pdf(path: Path) -> list[str]:
    with pymupdf.open(path) as doc:
        return [page.get_text("text") for page in doc]


def strip_page_numbers(pages: list[str]) -> list[str]:
    """Nomor halaman polos hanya dibuang di 2 baris pertama/terakhir tiap halaman.
    Angka polos di tengah halaman bisa bagian kalimat (teks rata kiri-kanan sering terpecah per kata)."""
    out = []
    for p in pages:
        lines = p.splitlines()
        idx = [i for i, ln in enumerate(lines) if ln.strip()]
        drop = {i for i in idx[:2] + idx[-2:] if _PAGE_NO.match(lines[i])}
        out.append("\n".join(ln for i, ln in enumerate(lines) if i not in drop))
    return out


def strip_repeated_lines(pages: list[str]) -> list[str]:
    """Buang header/footer yang berulang di banyak halaman (mis. 'PRESIDEN REPUBLIK INDONESIA', 'SALINAN')."""
    if len(pages) < 4:
        return pages
    seen = Counter()
    for p in pages:
        for line in {ln.strip() for ln in p.splitlines()}:
            letters = sum(c.isalpha() for c in line)
            # hanya baris pendek berhuruf cukup banyak; nomor ayat "(2)" dsb. tidak ikut
            if 7 <= letters and len(line) <= 70 and not re.match(r"^(\(|\d|Pasal|BAB)", line):
                seen[line] += 1
    repeated = {ln for ln, c in seen.items() if c >= max(3, REPEAT_RATIO * len(pages))}
    return ["\n".join(ln for ln in p.splitlines() if ln.strip() not in repeated) for p in pages]


_PAGE_NO = re.compile(r"^\s*(?:[-–—]\s*\d{1,3}\s*[-–—]|\d{1,3})\s*$")
_DASH_PAGE_NO = re.compile(r"^\s*[-–—]\s*\d{1,3}\s*[-–—]\s*$")
_MIXED_NUMBER = re.compile(r"\b(?=[0-9OIl]*\d)[0-9OIl]{2,}\b")  # '2O2O', '2Ol4', 'I1' -> angka


def _fix_digits(m: re.Match) -> str:
    return m.group(0).replace("O", "0").replace("I", "1").replace("l", "1")


_PASAL_SPLIT = re.compile(r"^[Pp]asal\s*((?:[0-9OIl]\s?){1,4})([A-Z]?)\s*$")
_STAMP = re.compile(r"^(SK No \d+|REPU\w+ INDONESIA\.?)\s*\w?$")   # cap/stempel yang ikut terbaca


def _fix_pasal(ln: str) -> str:
    """'Pasal I 1' / 'Pasal 1 1' / 'Pasal 2l' -> 'Pasal 11' / 'Pasal 11' / 'Pasal 21' (salah baca OCR)."""
    m = _PASAL_SPLIT.match(ln)
    if not m:
        return ln
    num = m.group(1).replace(" ", "")
    if not any(c.isdigit() for c in num):      # 'II', 'III' = angka romawi, biarkan
        return ln
    return f"Pasal {num.replace('O', '0').replace('I', '1').replace('l', '1')}{m.group(2)}"


def clean(text: str) -> str:
    text = text.replace("\u00ad", "").replace("ﬁ", "fi").replace("ﬂ", "fl").replace("\xa0", " ")
    lines = []
    for ln in text.splitlines():
        if _DASH_PAGE_NO.match(ln):   # '- 3 -'
            continue
        ln = _MIXED_NUMBER.sub(_fix_digits, ln)   # salah baca OCR di lapisan teks PDF
        ln = re.sub(r"[ \t]+", " ", ln).strip()
        if _STAMP.match(ln):
            continue
        lines.append(_fix_pasal(ln))
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip() + "\n"


def process(entry: dict) -> tuple[str, dict]:
    pdf = PDF_DIR / entry["file"]
    info = {"slug": entry["slug"], "pages": 0, "chars": 0, "source": "pdf"}
    manual = entry.get("manual_text")
    if manual:
        text = (ROOT / manual).read_text(encoding="utf-8")
        info.update(source="manual_text", chars=len(text))
        return clean(text), info
    if not pdf.exists():
        raise FileNotFoundError(f"PDF tidak ditemukan: {pdf}")
    pages = read_pdf(pdf)
    info["pages"] = len(pages)
    raw_chars = sum(len(p.strip()) for p in pages)
    if raw_chars / max(1, len(pages)) < MIN_CHARS_PER_PAGE:
        raise RuntimeError(
            f"{entry['file']} tampaknya PDF scan (hampir tanpa teks). OCR dulu (Tesseract bahasa 'ind'), "
            f"simpan hasilnya sebagai .txt, lalu isi \"manual_text\" di manifest.")
    text = clean("\n".join(strip_repeated_lines(strip_page_numbers(pages))))
    info["chars"] = len(text)
    return text, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="slug satu peraturan saja")
    args = ap.parse_args()

    manifest = json.loads((PDF_DIR / "manifest.json").read_text(encoding="utf-8"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    failed = 0
    for entry in manifest:
        if args.only and entry["slug"] != args.only:
            continue
        try:
            text, info = process(entry)
        except (FileNotFoundError, RuntimeError) as e:
            failed += 1
            print(f"[GAGAL] {entry['slug']}: {e}")
            continue
        (OUT_DIR / f"{entry['slug']}.txt").write_text(text, encoding="utf-8")
        print(f"[ok] {entry['slug']:<22} {info['source']:<11} halaman={info['pages']:>3}  karakter={len(text):>7,}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
