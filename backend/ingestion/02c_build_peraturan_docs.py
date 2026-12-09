"""
Langkah 2c: teks peraturan -> chunk per pasal -> data/peraturan.jsonl

Format keluaran sama dengan data/documents.jsonl (key, content, metadata), jadi bisa langsung
di-embed oleh 03_embed_documents.py dan disimpan di tabel `documents` yang sama.

Aturan pemotongan:
- Satu unit = satu Pasal (atau satu Diktum untuk Keputusan). Pasal yang pendek digabung dengan
  tetangganya sampai ~MERGE_CHARS, pasal yang panjang dipecah per ayat sampai ~MAX_CHARS.
- Bagian "Penjelasan" dibuang (isinya hampir semua 'Cukup jelas'), begitu juga tanda tangan/pengesahan.
- Setiap chunk diberi kepala berisi nama peraturan, BAB, dan nomor pasal. Kepala ini ikut di-embed dan
  dibaca LLM, sehingga jawaban bisa menyebut "Pasal X PP Y" dengan benar.

    python ingestion/02c_build_peraturan_docs.py
    python ingestion/02c_build_peraturan_docs.py --only pp-11-2017 --show 5   # lihat contoh chunk
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT_DIR = ROOT / "data" / "peraturan_text"
MANIFEST = ROOT / "data" / "peraturan" / "manifest.json"

MAX_CHARS = 1600     # batas atas satu chunk
MERGE_CHARS = 900    # pasal pendek digabung selama total di bawah ini

PASAL_RE = re.compile(r"^Pasal\s+(\d+[A-Z]?|[IVX]+)$")
BAB_RE = re.compile(r"^BAB\s+([IVXLC]+)$")
BAGIAN_RE = re.compile(r"^Bagian\s+(Kesatu|Kedua|Ketiga|Keempat|Kelima|Keenam|Ketujuh|Kedelapan|Kesembilan|Kesepuluh)$", re.I)
DIKTUM_RE = re.compile(r"^(PERTAMA|KE[A-Z]+(?:\s+(?:BELAS|PULUH)(?:\s+[A-Z]+)?)?)\s*[:,.]")
PARA_START = re.compile(r"^(\(\d+[a-z]?\)\s|[a-z]\.\s|[a-z]\.$|\d+\.\s|\d+\.$|[IVX]+\.\s|[A-Z]\.\s)")
HEADING_RE = re.compile(r"^(?:[IVX]+|[A-Z])\.\s+[A-Z][A-Z0-9 \-/,()&]{3,}$")
NUM_HEADING_RE = re.compile(r"^\d+\.\s+[A-Z][^.;:]{2,70}$")
LEADIN_RE = re.compile(r"^\d+\.\s+(Ketentuan|Di antara|Penjelasan|Judul|Bab|Bagian|Paragraf)\b.*:$")
SIGN_RE = re.compile(r"^(Ditetapkan di|Disahkan di|Diundangkan di|Ditetapkan:)", re.I)


# ---------- teks -> paragraf ----------
def is_caps_title(ln: str) -> bool:
    letters = [c for c in ln if c.isalpha()]
    return len(letters) >= 4 and len(ln) <= 90 and sum(c.isupper() for c in letters) / len(letters) > 0.85


def to_paragraphs(text: str) -> list[str]:
    paras: list[str] = []
    cur: list[str] = []
    prev_title = False
    after_heading = False   # baris sesudah "Pasal N" / "BAB X" selalu memulai paragraf baru

    def flush():
        if cur:
            paras.append(re.sub(r"\s+", " ", " ".join(cur)).strip())
            cur.clear()

    for raw in text.splitlines():
        ln = raw.strip()
        if not ln:
            flush(); prev_title = False; after_heading = False
            continue
        title = is_caps_title(ln)
        starts = bool(PARA_START.match(ln) or PASAL_RE.match(ln) or BAB_RE.match(ln) or BAGIAN_RE.match(ln)
                      or DIKTUM_RE.match(ln) or ln.startswith("LAMPIRAN") or ln == "PENJELASAN")
        if starts or title or prev_title or after_heading:
            # judul huruf kapital yang berurutan (mis. judul BAB dua baris) digabung jadi satu paragraf
            if not (title and prev_title and cur):
                flush()
        cur.append(ln)
        prev_title = title
        after_heading = bool(PASAL_RE.match(ln) or BAB_RE.match(ln) or BAGIAN_RE.match(ln))
    flush()
    return paras


# ---------- pemisahan bagian ----------
def split_sections(paras: list[str], entry: dict) -> tuple[list[str], list[str], list[str]]:
    """Kembalikan (pembuka, isi, lampiran). Penjelasan dan tanda tangan dibuang."""
    cut_pen = next((i for i, p in enumerate(paras) if p == "PENJELASAN"), None)
    if cut_pen is not None:
        paras = paras[:cut_pen]
    lamp_i = next((i for i, p in enumerate(paras) if p.startswith("LAMPIRAN")), None)
    lampiran = [] if lamp_i is None else paras[lamp_i:]
    body = paras if lamp_i is None else paras[:lamp_i]
    sign_i = next((i for i, p in enumerate(body) if SIGN_RE.match(p)), None)
    if sign_i is not None:
        body = body[:sign_i]
    if entry.get("drop_lampiran"):
        lampiran = []
    first = next((i for i, p in enumerate(body) if BAB_RE.match(p) or PASAL_RE.match(p) or DIKTUM_RE.match(p)), len(body))
    return body[:first], body[first:], lampiran


# ---------- pengepakan ----------
def split_long(par: str) -> list[str]:
    if len(par) <= MAX_CHARS:
        return [par]
    parts, cur = [], ""
    for s in re.split(r"(?<=[.;:])\s+", par):
        if cur and len(cur) + len(s) + 1 > MAX_CHARS:
            parts.append(cur); cur = s
        else:
            cur = f"{cur} {s}".strip()
    return parts + [cur] if cur else parts


def pack(paras: list[str]) -> list[str]:
    """Kelompokkan paragraf menjadi potongan <= MAX_CHARS tanpa memotong di tengah paragraf."""
    pieces = [x for p in paras for x in split_long(p)]
    out, cur = [], ""
    for p in pieces:
        if cur and len(cur) + len(p) + 1 > MAX_CHARS:
            out.append(cur); cur = p
        else:
            cur = f"{cur}\n{p}".strip()
    if cur:
        out.append(cur)
    return out


# ---------- unit ----------
def units_pasal(body: list[str], entry: dict) -> list[dict]:
    units, bab, bagian, cur = [], "", "", None
    pending_title = None
    for p in body:
        m_bab, m_bag, m_pas = BAB_RE.match(p), BAGIAN_RE.match(p), PASAL_RE.match(p)
        if m_bab:
            bab, pending_title, bagian = p, "bab", ""
            continue
        if m_bag:
            bagian, pending_title = p, "bagian"
            continue
        if pending_title and is_caps_title(p) or (pending_title == "bagian" and len(p) < 90 and not PASAL_RE.match(p)):
            if pending_title == "bab":
                bab = f"{bab} {p}"
            else:
                bagian = f"{bagian} {p}"
            pending_title = None
            continue
        pending_title = None
        if m_pas:
            lead = []
            if cur and cur["paras"] and LEADIN_RE.match(cur["paras"][-1]):
                lead = [cur["paras"].pop()]          # "Ketentuan Pasal 3 diubah ..." milik pasal berikutnya
            cur = {"no": m_pas.group(1), "bab": bab, "bagian": bagian, "paras": lead}
            units.append(cur)
        elif cur is not None:
            cur["paras"].append(p)
    return [u for u in units if u["paras"]]


def units_diktum(body: list[str]) -> list[dict]:
    units, cur = [], None
    for p in body:
        m = DIKTUM_RE.match(p)
        if m:
            cur = {"no": m.group(1).strip(), "bab": "", "bagian": "", "paras": [p[m.end():].strip()]}
            units.append(cur)
        elif cur is not None:
            cur["paras"].append(p)
    return units


def label_of(u: dict, kind: str) -> str:
    return f"{'Diktum' if kind == 'diktum' else 'Pasal'} {u['no']}"


def merge_small(units: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for u in units:
        size = sum(len(p) for p in u["paras"])
        if groups and groups[-1][0]["bab"] == u["bab"] and group_size(groups[-1]) + size <= MERGE_CHARS:
            groups[-1].append(u)
        else:
            groups.append([u])
    return groups


def group_size(g: list[dict]) -> int:
    return sum(len(p) for u in g for p in u["paras"])


# ---------- pembuat dokumen ----------
def head(entry: dict, extra: list[str]) -> str:
    lines = [entry["judul"]]
    if entry.get("mengubah"):
        lines.append(f"(Peraturan perubahan atas {entry['mengubah']}; ketentuan di bawah ini mengubah/menambah ketentuan lama.)")
    return "\n".join(lines + [x for x in extra if x])


def base_meta(entry: dict, **kw) -> dict:
    meta = {"type": "peraturan", "peraturan": entry["nama_pendek"], "jenis": entry["jenis"],
            "nomor": entry["nomor"], "tahun": entry["tahun"], "fitur": entry["fitur"]}
    if entry.get("mengubah"):
        meta["mengubah"] = entry["mengubah"]
    meta.update({k: v for k, v in kw.items() if v})
    return meta


def unique_key(base: str, used: set[str]) -> str:
    key, i = base, 2
    while key in used:
        key, i = f"{base}-v{i}", i + 1
    used.add(key)
    return key


def build_structured(entry: dict, kind: str, opening: list[str], body: list[str], lampiran: list[str],
                     amend: dict | None = None, replaced: set | None = None, touched: set | None = None) -> list[dict]:
    docs, used = [], set()
    slug = entry["slug"]

    if opening:
        docs += build_pembuka(entry, opening, used)

    units = units_pasal(body, entry) if kind == "pasal" else units_diktum(body)
    if amend:
        # Ketentuan lama TETAP di-embed supaya chatbot bisa menjelaskan "semula" vs "sekarang", tetapi diberi
        # catatan jelas di awal teks dan di metadata (status) agar tidak disajikan sebagai ketentuan yang berlaku.
        a = amend["nama_pendek"]
        for u in units:
            if u["no"] in (replaced or set()):
                u["status"] = "diganti"
                u["paras"].insert(0, f"(Catatan: KETENTUAN LAMA. Pasal ini telah diganti seluruhnya oleh {a} dan tidak "
                                     f"berlaku lagi; ketentuan yang berlaku sekarang ada di {a} Pasal {u['no']}.)")
            elif u["no"] in (touched or set()):
                u["status"] = "diubah_sebagian"
                u["paras"].insert(0, f"(Catatan: sebagian ketentuan pasal ini telah diubah oleh {a}; bagian yang diubah "
                                     f"mengikuti {a}, bagian lainnya masih berlaku.)")
    for g in merge_small(units):
        first, last = g[0], g[-1]
        label = label_of(first, kind) if len(g) == 1 else f"{label_of(first, kind)}–{last['no']}"
        paras = [p for u in g for p in ([f"[{label_of(u, kind)}]"] if len(g) > 1 else []) + u["paras"]]
        pieces = pack(paras)
        for i, piece in enumerate(pieces, 1):
            part = f" (bagian {i} dari {len(pieces)})" if len(pieces) > 1 else ""
            extra = [first["bab"], first["bagian"], label + part]
            content = f"{head(entry, extra)}\n{piece}"
            kslug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") + (f"-p{i}" if len(pieces) > 1 else "")
            sts = {u.get("status") for u in g}
            st = "diganti" if "diganti" in sts else ("diubah_sebagian" if "diubah_sebagian" in sts else None)
            docs.append({"key": unique_key(f"peraturan:{slug}:{kslug}", used), "content": content,
                         "metadata": base_meta(entry, pasal=label, bab=first["bab"], bagian=first["bagian"],
                                               status=st, diubah_oleh=amend["nama_pendek"] if st else None)})

    docs += build_lampiran(entry, lampiran, used)
    return docs


def build_pembuka(entry: dict, opening: list[str], used: set[str]) -> list[dict]:
    """Menimbang (tujuan peraturan) dan Mengingat (dasar hukum). Keduanya sering ditanyakan pengguna
    ('apa dasar hukum ...'), jadi di-embed sebagai chunk tersendiri."""
    txt = re.sub(r"\s+", " ", " ".join(opening))
    i = txt.find("Menimbang")
    txt = txt[i:] if i >= 0 else txt                      # buang judul sampul
    j = txt.find("Mengingat")
    menimbang = (txt[:j] if j >= 0 else txt).strip()
    mengingat = txt[j:].strip() if j >= 0 else ""
    mengingat = re.split(r"\bMEMUTUSKAN\b|\bMenetapkan\s*:", mengingat)[0].strip()
    docs = []
    if len(menimbang) > 150:
        docs.append({"key": unique_key(f"peraturan:{entry['slug']}:menimbang", used),
                     "content": f"{head(entry, [])}\nMenimbang (latar belakang dan tujuan peraturan)\n{menimbang[:MAX_CHARS]}",
                     "metadata": base_meta(entry, pasal="Menimbang")})
    if len(mengingat) > 100:
        pieces = pack([mengingat])
        for n, piece in enumerate(pieces, 1):
            part = f" (bagian {n} dari {len(pieces)})" if len(pieces) > 1 else ""
            docs.append({"key": unique_key(f"peraturan:{entry['slug']}:mengingat" + (f"-p{n}" if len(pieces) > 1 else ""), used),
                         "content": f"{head(entry, [])}\nMengingat (dasar hukum penetapan peraturan ini){part}\n"
                                f"[Daftar peraturan yang dirujuk oleh {entry['nama_pendek']} sebagai dasar hukumnya; bukan daftar milik peraturan lain.]\n{piece}",
                         "metadata": base_meta(entry, pasal="Mengingat (dasar hukum)")})
    return docs


FITUR_NAMA = {"beranda": "Beranda", "proyeksi_pensiun": "Proyeksi Pensiun BUP", "perbandingan_opd": "Perbandingan Antar OPD",
              "kualitas_data": "Kualitas Data", "simulator_formasi": "Simulator Alokasi Formasi",
              "optimasi_bobot": "Simulator Optimasi Bobot", "manajemen_talenta": "manajemen talenta", "umum": "umum"}


def build_kartu(manifest: list[dict]) -> list[dict]:
    """Satu kartu ringkas per peraturan + satu daftar seluruh peraturan di sistem."""
    docs, daftar = [], []
    for e in manifest:
        fitur = ", ".join(FITUR_NAMA.get(f, f) for f in e["fitur"])
        ubah = f" Peraturan ini mengubah {e['mengubah']}." if e.get("mengubah") else ""
        line = f"{e['judul']} ({e['jenis']} Nomor {e['nomor']} Tahun {e['tahun']}).{ubah}"
        daftar.append(f"- {e['nama_pendek']}: {line}")
        docs.append({"key": f"peraturan:{e['slug']}:kartu",
                     "content": f"Kartu peraturan: {line}\nTersedia di sistem; relevan untuk fitur dashboard: {fitur}.",
                     "metadata": base_meta(e, pasal="Kartu peraturan")})
    docs.append({"key": "peraturan:_daftar-peraturan",
                 "content": "Daftar peraturan kepegawaian yang tersedia di sistem asisten (dasar hukum yang dapat dirujuk):\n" + "\n".join(daftar),
                 "metadata": {"type": "peraturan", "peraturan": "Daftar peraturan", "pasal": "Daftar peraturan"}})
    return docs


def build_lampiran(entry: dict, paras: list[str], used: set[str]) -> list[dict]:
    """Lampiran (mis. metode ABK di Permenpan RB 1/2020): dipotong per judul bagian, lalu dipak per ukuran."""
    if not paras:
        return []
    sections, cur = [], {"title": "Lampiran", "paras": []}
    for p in paras:
        if HEADING_RE.match(p) or (NUM_HEADING_RE.match(p) and len(p) < 70):
            if cur["paras"]:
                sections.append(cur)
            cur = {"title": f"Lampiran — {p}", "paras": []}
        else:
            cur["paras"].append(p)
    if cur["paras"]:
        sections.append(cur)
    docs = []
    for s in sections:
        pieces = pack(s["paras"])
        for i, piece in enumerate(pieces, 1):
            part = f" (bagian {i} dari {len(pieces)})" if len(pieces) > 1 else ""
            if len(piece) < 120:
                continue
            content = f"{head(entry, [s['title'] + part])}\n{piece}"
            kslug = re.sub(r"[^a-z0-9]+", "-", s["title"].lower()).strip("-")[:60] + f"-p{i}"
            docs.append({"key": unique_key(f"peraturan:{entry['slug']}:lampiran-{kslug}", used), "content": content,
                         "metadata": base_meta(entry, pasal=s["title"])})
    return docs


def build_paragraf(entry: dict, paras: list[str], lampiran: list[str]) -> list[dict]:
    """Surat edaran tanpa pasal: potong per judul bernomor ('1. Latar Belakang')."""
    used: set[str] = set()
    body = [p for p in paras if not p.startswith("Yth.")]
    start = next((i for i, p in enumerate(body) if NUM_HEADING_RE.match(p)), 0)
    sections, cur = [], {"title": "Pembuka", "paras": []}
    for p in body[start:]:
        if NUM_HEADING_RE.match(p) and len(p) < 70:
            if cur["paras"]:
                sections.append(cur)
            cur = {"title": p, "paras": []}
        else:
            cur["paras"].append(p)
    if cur["paras"]:
        sections.append(cur)
    docs = []
    for s in sections:
        pieces = pack(s["paras"])
        for i, piece in enumerate(pieces, 1):
            part = f" (bagian {i} dari {len(pieces)})" if len(pieces) > 1 else ""
            owner = (f"[Daftar peraturan yang dirujuk oleh {entry['nama_pendek']} sebagai dasar hukumnya; "
                     f"bukan daftar milik peraturan lain.]\n") if "dasar hukum" in s["title"].lower() else ""
            content = f"{head(entry, ['Bagian ' + s['title'] + part])}\n{owner}{piece}"
            kslug = re.sub(r"[^a-z0-9]+", "-", s["title"].lower()).strip("-")[:50] + (f"-p{i}" if len(pieces) > 1 else "")
            docs.append({"key": unique_key(f"peraturan:{entry['slug']}:{kslug}", used), "content": content,
                         "metadata": base_meta(entry, pasal=f"Bagian {s['title']}")})
    return docs + build_lampiran(entry, lampiran, used)


def _num(tok: str) -> str:
    """Salah baca OCR pada nomor pasal: 'tO7' -> 107, 'L78' -> 178, '2L7' -> 217."""
    return re.sub(r"[tLlI]", "1", tok).replace("O", "0")


def amendment_effects(amend: dict) -> tuple[set[str], set[str]]:
    """Dari teks peraturan perubahan: (pasal yang dirumuskan ulang seluruhnya, pasal yang diubah sebagian)."""
    text = re.sub(r"\s+", " ", (TEXT_DIR / f"{amend['slug']}.txt").read_text(encoding="utf-8"))
    text = text.split(" PENJELASAN ")[0]
    full = {_num(m) for m in re.findall(r"Ketentuan Pasal ([0-9OIlLt]+[A-Z]?) diubah, sehingga berbunyi", text)}
    part = set()
    for m in re.finditer(r"Ketentuan ([^.]{0,90}?) (?:diubah|ditambah|dihapus)", text):
        part |= {_num(n) for n in re.findall(r"Pasal ([0-9OIlLt]+[A-Z]?)", m.group(1))}
    return full, part - full


def build(entry: dict, manifest: list[dict] | None = None) -> list[dict]:
    text = (TEXT_DIR / f"{entry['slug']}.txt").read_text(encoding="utf-8")
    paras = to_paragraphs(text)
    opening, body, lampiran = split_sections(paras, entry)
    mode = entry.get("mode", "pasal")
    if mode == "paragraf":
        return build_paragraf(entry, opening + body, lampiran)
    amend = next((e for e in (manifest or []) if e.get("mengubah") == entry["nama_pendek"]), None)
    replaced, touched = amendment_effects(amend) if amend else (set(), set())
    return build_structured(entry, mode, opening, body, lampiran, amend, replaced, touched)


def check_numbering(entry: dict) -> list[str]:
    """Peringatan bila nomor pasal melompat/mundur: biasanya tanda salah baca OCR."""
    if entry.get("mode", "pasal") != "pasal" or entry.get("mengubah"):
        return []
    text = (TEXT_DIR / f"{entry['slug']}.txt").read_text(encoding="utf-8")
    paras = to_paragraphs(text)
    _, body, _ = split_sections(paras, entry)
    nums = [int(re.match(r"\d+", p.split()[1]).group()) for p in body if re.match(r"^Pasal \d+", p)]
    warn = []
    for a, b in zip(nums, nums[1:]):
        if b != a + 1 and b != a:
            warn.append(f"Pasal {a} diikuti Pasal {b}")
    return warn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/peraturan.jsonl")
    ap.add_argument("--only", help="slug satu peraturan saja")
    ap.add_argument("--show", type=int, default=0, help="cetak N contoh chunk")
    args = ap.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    all_docs, keys = [], set()
    for entry in manifest:
        if args.only and entry["slug"] != args.only:
            continue
        if not (TEXT_DIR / f"{entry['slug']}.txt").exists():
            print(f"[lewati] {entry['slug']}: jalankan 02b_extract_peraturan.py dulu")
            continue
        docs = build(entry, manifest)
        for d in docs:
            assert d["key"] not in keys, f"key ganda: {d['key']}"
            keys.add(d["key"])
        lens = [len(d["content"]) for d in docs]
        warn = check_numbering(entry)
        amend = next((e for e in manifest if e.get("mengubah") == entry["nama_pendek"]), None)
        if amend:
            r, t = amendment_effects(amend)
            ks = sorted(r, key=lambda x: int(re.sub(r"\D", "", x) or 0))
            print(f"   -> {len(r)} pasal diganti total oleh {amend['nama_pendek']} (ditandai KETENTUAN LAMA): {', '.join(ks)}; "
                  f"{len(t)} pasal diubah sebagian (diberi catatan)")
        print(f"{entry['slug']:<22} {len(docs):>4} chunk   panjang median {sorted(lens)[len(lens)//2] if lens else 0:>5}  maks {max(lens, default=0):>5}"
              + (f"   ⚠ {len(warn)} lompatan nomor: {'; '.join(warn[:4])}" if warn else ""))
        if args.show:
            for d in docs[:args.show]:
                print("-" * 70, f"\n[{d['key']}]\n{d['content']}")
        all_docs += docs

    if not args.only:
        all_docs += build_kartu(manifest)

    if args.only:
        return
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for d in all_docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"\n{len(all_docs)} chunk ditulis ke {out}")


if __name__ == "__main__":
    main()
