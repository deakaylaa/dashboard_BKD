"""
Langkah 2d: panduan fitur dashboard (data/panduan/*.md) -> data/panduan.jsonl

Setiap file markdown = satu fitur/halaman. Setiap judul "## ..." menjadi satu dokumen, jadi satu
topik per dokumen dan mudah diperbarui. Edit file .md bila fitur berubah, lalu jalankan ulang
langkah ini dan 03_embed_documents.py (dokumen yang isinya tidak berubah dilewati).

    python ingestion/02d_build_panduan_docs.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "panduan"
OUT = ROOT / "data" / "panduan.jsonl"


def parse(path: Path) -> tuple[dict, list[tuple[str, str]]]:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, flags=re.S)
    if not m:
        raise ValueError(f"{path.name}: front matter (--- ... ---) tidak ditemukan")
    meta = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    sections = re.findall(r"^## (.+?)\n(.*?)(?=^## |\Z)", m.group(2), flags=re.S | re.M)
    return meta, [(h.strip(), b.strip()) for h, b in sections]


def main():
    docs = []
    for path in sorted(SRC.glob("*.md")):
        meta, sections = parse(path)
        for heading, body in sections:
            slug = re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")
            docs.append({
                "key": f"panduan:{meta['fitur']}:{slug}",
                "content": f"Panduan fitur dashboard SIAP-ASN BKD Jatim: {meta['judul']}\n{heading}\n{body}",
                "metadata": {"type": "panduan_fitur", "fitur": meta["fitur"], "halaman": meta["judul"], "topik": heading},
            })
    keys = [d["key"] for d in docs]
    assert len(keys) == len(set(keys)), "key dokumen ganda"
    with open(OUT, "w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"{len(docs)} dokumen panduan ditulis ke {OUT}")


if __name__ == "__main__":
    main()
