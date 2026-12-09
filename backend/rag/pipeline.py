"""Orkestrasi chatbot: perencanaan -> (statistik SQL terstruktur) + (pencarian dokumen) -> jawaban."""
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar

from groq import BadRequestError

from . import llm, prompts, retriever, stats
from .config import ANSWER_CACHE_TTL, GROQ_PLANNER_MODEL, MIN_SIMILARITY, NO_ANSWER_SIM

log = logging.getLogger(__name__)

# Sumber data disembunyikan secara default. Set SHOW_SOURCES=1 untuk menampilkannya lagi.
SHOW_SOURCES = os.getenv("SHOW_SOURCES", "0") == "1"

# ID sesi anonim dari header X-Session-Id (diisi middleware di app/main.py), hanya untuk log.
session_id_var: ContextVar[str] = ContextVar("session_id", default="-")

MAX_QUERIES = 3
HISTORY_TURNS = 6
HISTORY_CHARS = {"user": 500, "assistant": 1500}  # jawaban asisten sering berisi daftar, jangan dipotong terlalu pendek
ALLOWED_FILTER_KEYS = {"sumber", "type"}
TEXT_TYPES = {"peraturan", "panduan_fitur"}  # dokumen teks panjang: ambil lebih banyak, beri label khusus
K_DEFAULT, K_TEXT = 5, 6
K_ALL = 8          # jumlah dokumen per pencarian ke SELURUH dokumen (tanpa filter tipe)
MAX_DOCS = 10      # batas dokumen yang masuk ke konteks jawaban
# MIN_SIMILARITY dan NO_ANSWER_SIM dibaca dari rag/config.py (atur lewat .env).
VALUE_COLS = {"nilai", "jumlah", "total"}  # kolom hasil (bukan kolom pengelompokan)

# Kata kunci pertanyaan hukum/organisasi. Dipakai sebagai jaring pengaman bila planner salah memilih filter.
_LEGAL_HINT = re.compile(
    r"susunan organisasi|struktur organisasi|kedudukan|tugas dan fungsi|tupoksi|uraian tugas|tata kerja|"
    r"dasar hukum|\bpasal\b|peraturan|pergub|perda\b|undang-undang|\buu\b|\bpp\s*\d|permen|"
    r"\bupt\b|subbagian|sekretariat|\bbidang\b",
    re.IGNORECASE,
)


# ---------- util ----------
def _fmt(v) -> str:
    if isinstance(v, int):
        return f"{v:,}".replace(",", ".")
    if isinstance(v, float):
        return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(v)


def _trim_history(history: list[dict] | None) -> list[dict]:
    out = []
    for m in (history or [])[-HISTORY_TURNS:]:
        role = m.get("role")
        if role in HISTORY_CHARS and m.get("content"):
            out.append({"role": role, "content": str(m["content"])[:HISTORY_CHARS[role]]})
    return out


def _parse_json(s: str) -> dict:
    s = re.sub(r"^```(?:json)?|```$", "", s.strip(), flags=re.M).strip()
    a, b = s.find("{"), s.rfind("}")
    if a == -1 or b == -1:
        raise ValueError("tidak ada objek JSON")
    obj = json.loads(s[a:b + 1])
    if not isinstance(obj, dict):
        raise ValueError("JSON bukan objek")
    return obj


def _normalize_plan(obj: dict) -> dict:
    queries = obj.get("queries") or []
    queries = [q for q in queries if isinstance(q, dict)][:MAX_QUERIES]
    search = obj.get("search")
    search = search.strip() if isinstance(search, str) and search.strip() else None
    flt = obj.get("search_filter")
    flt = ({k: v for k, v in flt.items() if k in ALLOWED_FILTER_KEYS and isinstance(v, str)}
           if isinstance(flt, dict) else None) or None
    return {"queries": queries, "search": search, "search_filter": flt}


# ---------- perencanaan ----------
def _ask_planner(messages: list[dict]) -> tuple[dict | None, str]:
    try:
        raw = llm.chat(messages, json_mode=True, max_tokens=1200, temperature=0,
                       model=GROQ_PLANNER_MODEL)
    except BadRequestError:
        # 400 selain json_validate_failed (mis. konteks terlalu panjang): jangan jatuhkan chat,
        # biarkan pemanggil memakai rencana cadangan.
        log.exception("planner ditolak Groq (400)")
        return None, ""
    try:
        return _parse_json(raw), raw
    except (ValueError, json.JSONDecodeError):
        return None, raw


def _history_text(history: list[dict]) -> str:
    """Riwayat sebagai teks biasa, BUKAN sebagai giliran chat. Bila jawaban asisten sebelumnya
    (prosa/markdown) dimasukkan sebagai giliran `assistant`, model perencana meniru polanya dan
    membalas dengan prosa, bukan JSON."""
    if not history:
        return ""
    lines = [("Pengguna" if m["role"] == "user" else "Asisten") + ": " + m["content"].replace("\n", " ")
             for m in history]
    return "RIWAYAT PERCAKAPAN (hanya sebagai konteks; JANGAN dijawab):\n" + "\n".join(lines) + "\n\n"


def plan(question: str, history: list[dict]) -> tuple[dict, list[dict]]:
    """Kembalikan (rencana, pesan perencana) agar bisa dipakai untuk perbaikan."""
    user = (f"{_history_text(history)}Pertanyaan: {question}\n\n"
            "Balas HANYA dengan satu objek JSON rencana kueri. Jangan menjawab pertanyaan itu sendiri.")
    messages = [{"role": "system", "content": prompts.planner_system()},
                {"role": "user", "content": user}]
    obj, raw = _ask_planner(messages)
    if obj is None:  # coba sekali lagi, lalu menyerah ke pencarian dokumen biasa
        messages += [{"role": "assistant", "content": raw[:1500] or "(kosong)"},
                     {"role": "user", "content": "Balasanmu bukan JSON yang valid. Kirim ulang HANYA objek JSON."}]
        obj, raw = _ask_planner(messages)
    if obj is None:
        return {"queries": [], "search": question, "search_filter": None}, messages
    messages.append({"role": "assistant", "content": raw})
    return _normalize_plan(obj), messages


def run_stats(queries: list[dict]) -> tuple[list[dict], list[str], int]:
    """Kembalikan (hasil, pesan error yang bisa diperbaiki planner, jumlah kegagalan teknis)."""
    results, errors, failures = [], [], 0
    for spec in queries:
        try:
            results.append(stats.run_query(spec))
        except (stats.StatsError, ValueError, TypeError) as e:
            errors.append(str(e))
        except Exception:  # gangguan database dsb.: jangan jatuhkan seluruh jawaban
            log.exception("perhitungan gagal")
            failures += 1
    return results, errors, failures


def _unordered_truncated(r: dict) -> bool:
    """Hasil terpotong dan diurutkan menurut nama kelompok, sehingga tidak bisa dipakai untuk peringkat."""
    if not r["truncated"] or r.get("order") != "group_asc":
        return False
    return any(c not in VALUE_COLS and c not in stats.NUMERIC for c in r["columns"])


def _issues(results: list[dict], errors: list[str]) -> list[str]:
    issues = list(errors)
    for r in results:
        if _unordered_truncated(r):
            issues.append(
                f"Hasil terpotong dan hanya diurutkan menurut nama kelompok: {r['description']}. "
                "Untuk peringkat pakai order metric_desc dengan limit 10; untuk daftar lengkap naikkan limit.")
    return issues


# ---------- konteks ----------
def _row_value(r: dict, row: dict) -> str:
    if r.get("metric") == "ratio":
        return f"{_fmt(row['nilai'])}% ({_fmt(row['jumlah'])} dari {_fmt(row['total'])} pegawai)"
    return _fmt(row["nilai"])


def _truncation_note(r: dict) -> str:
    shown, groups = len(r["rows"]), r.get("total_groups")
    cakupan = f"{shown} dari {groups} kelompok" if groups else f"{shown} kelompok pertama"
    order = r.get("order")
    if order == "metric_desc":
        isi = (f"yang tampil adalah {cakupan}, diurutkan dari nilai terbesar. Kelompok lain nilainya "
               "lebih kecil, jadi peringkat teratas di atas valid. Sebut sebagai daftar teratas, bukan data tidak lengkap.")
    elif order == "metric_asc":
        isi = (f"yang tampil adalah {cakupan}, diurutkan dari nilai terkecil. Kelompok lain nilainya "
               "lebih besar, jadi peringkat terbawah di atas valid, tetapi bukan peringkat teratas.")
    else:
        isi = (f"yang tampil adalah {cakupan}, diurutkan menurut nama/angka kelompok, BUKAN menurut nilai. "
               "Jangan menyimpulkan peringkat atau 'paling' dari daftar ini; katakan baru sebagian data yang dapat ditampilkan.")
    return f"  CATATAN INTERNAL (jangan disebut ke pengguna): {isi}"


def stats_block(r: dict) -> str:
    lines = [f"[Perhitungan] {r['description']}"]
    group_cols = [c for c in r["columns"] if c not in VALUE_COLS]
    if not r["rows"]:
        lines.append("  hasil: tidak ada pegawai yang cocok")
    for row in r["rows"]:
        label = " / ".join(str(row[c]) for c in group_cols) or "hasil"
        lines.append(f"  - {label}: {_row_value(r, row)}")
    if r.get("total") is not None and (len(r["rows"]) > 1 or r["truncated"]):
        extra = " (termasuk yang tidak ditampilkan)" if r["truncated"] else ""
        lines.append(f"  - TOTAL seluruh kelompok{extra}: {_fmt(r['total'])}")
    if r["truncated"]:
        lines.append(_truncation_note(r))
    cb = r.get("catatan_bup")
    if cb:
        lines.append(
            f"  - Tidak ikut terhitung (pada populasi yang sama): {_fmt(cb['tanpa_bup'])} pegawai tanpa batas usia "
            f"pensiun yang dapat dihitung, dan {_fmt(cb['sebelum_periode'])} pegawai dengan batas usia pensiun "
            f"sebelum {cb['mulai']} (sudah lewat atau data tidak wajar)")
    return "\n".join(lines)


def _doc_label(d: dict) -> str:
    t = (d.get("metadata") or {}).get("type")
    if t == "peraturan":
        return "Kutipan peraturan"
    if t == "panduan_fitur":
        return "Panduan fitur"
    return f"Dokumen {d['key']}"


def build_context(stat_results: list[dict], stat_errors: list[str], failures: int, docs: list[dict]) -> str:
    parts = [stats_block(r) for r in stat_results]
    parts += [f"[Perhitungan GAGAL] {e}" for e in stat_errors]
    if failures:
        parts.append("[Perhitungan GAGAL] terjadi gangguan saat mengambil sebagian data; angkanya tidak tersedia.")
    for d in docs:
        parts.append(f"[{_doc_label(d)}]\n{d['content']}")
    return "\n\n".join(parts) if parts else "(tidak ada konteks)"


# ---------- pencarian dokumen ----------
def _is_peraturan(d: dict) -> bool:
    return (d.get("metadata") or {}).get("type") == "peraturan"


def _search_docs(query: str, flt: dict | None) -> list[dict]:
    k = K_TEXT if (flt or {}).get("type") in TEXT_TYPES else K_DEFAULT
    docs = retriever.search(query, k=k, filter=flt)
    if not docs and flt:
        docs = retriever.search(query, k=k, filter=None)
    return docs


def _merge_docs(first: list[dict], second: list[dict], limit: int) -> list[dict]:
    seen, out = set(), []
    for d in first + second:
        if d["key"] not in seen:
            seen.add(d["key"])
            out.append(d)
    return out[:limit]


_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="rag")


def _prefetch(question: str) -> list[dict] | None:
    """Pencarian ke seluruh dokumen dengan pertanyaan asli. Dijalankan SELAGI perencana berpikir,
    jadi waktu embedding dan database tidak menambah lama jawaban."""
    try:
        return retriever.search(question, k=K_ALL, filter=None)
    except Exception:
        log.exception("pencarian awal gagal")
        return None


def find_docs(question: str, p: dict, base: list[dict] | None = None) -> tuple[list[dict], dict, bool]:
    """Cari dokumen di SEMUA dokumen yang sudah di-embed (peraturan, panduan fitur, ringkasan, glosarium).

    1. Dokumen dari filter planner (bila ada) diprioritaskan di urutan awal.
    2. Pencarian TANPA filter untuk kalimat pencarian planner dan untuk pertanyaan asli
       (`base`, sudah dicari lebih dulu selagi perencana bekerja).
    3. Jaring pengaman: pertanyaan berbau hukum/organisasi yang tidak mendapat satu pun
       kutipan peraturan akan ditambah pencarian khusus peraturan.
    Pencarian yang saling lepas dijalankan paralel. Dokumen digabung tanpa duplikat, yang di bawah
    MIN_SIMILARITY dibuang, dan dibatasi MAX_DOCS.
    Kembalikan (dokumen, rencana yang disesuaikan, apakah pencarian berhasil).
    """
    flt = p["search_filter"]
    planned = p["search"]
    legal = bool(_LEGAL_HINT.search(question))
    try:
        jobs = {}
        if flt:
            jobs["priority"] = _pool.submit(_search_docs, planned or question, flt)
        if base is None:
            jobs["base"] = _pool.submit(retriever.search, question, K_ALL, None)
        if planned and planned != question:
            jobs["plan"] = _pool.submit(retriever.search, planned, K_ALL, None)

        priority = jobs["priority"].result() if "priority" in jobs else []
        hits = list(base or [])
        for name in ("base", "plan"):
            if name in jobs:
                hits += jobs[name].result()

        pool: dict[str, dict] = {}
        for d in hits:
            old = pool.get(d["key"])
            if old is None or (d.get("similarity") or 0) > (old.get("similarity") or 0):
                pool[d["key"]] = d
        taken = {d["key"] for d in priority}
        extras = [d for d in pool.values()
                  if d["key"] not in taken and (d.get("similarity") or 0) >= MIN_SIMILARITY]
        extras.sort(key=lambda d: d.get("similarity") or 0, reverse=True)
        docs = (priority + extras)[:MAX_DOCS]

        if legal and not any(_is_peraturan(d) for d in docs):
            extra = retriever.search(question, k=K_TEXT, filter={"type": "peraturan"})
            docs = _merge_docs(extra, docs, MAX_DOCS)
        ok = True
    except Exception:  # angka dari perhitungan tetap bisa dijawab walau pencarian dokumen bermasalah
        log.exception("pencarian dokumen gagal")
        docs, ok = [], False
    return docs, {**p, "search": planned or question}, ok


# ---------- jawaban cepat ----------
NO_DATA_ANSWER = (
    "Maaf, saya tidak menemukan informasi tentang itu di data kepegawaian, peraturan, atau panduan "
    "fitur dashboard ini. Silakan coba pertanyaan lain, misalnya jumlah ASN, proyeksi pensiun, "
    "tugas dan fungsi perangkat daerah, dasar hukum kepegawaian, atau cara kerja fitur dashboard."
)

_cache: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()
_CACHE_MAX = 200


def _cache_key(question: str) -> str:
    return re.sub(r"\s+", " ", question.strip().lower())


def _cache_get(key: str) -> dict | None:
    if ANSWER_CACHE_TTL <= 0:
        return None
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] <= ANSWER_CACHE_TTL:
            return hit[1]
        _cache.pop(key, None)
    return None


def _cache_put(key: str, result: dict) -> None:
    if ANSWER_CACHE_TTL <= 0:
        return
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
        _cache[key] = (time.time(), result)


# ---------- utama ----------
def answer(question: str, history: list[dict] | None = None) -> dict:
    t0 = time.perf_counter()
    history = _trim_history(history)

    # Pertanyaan tanpa riwayat (mis. tombol topik cepat) tidak perlu dihitung ulang tiap kali.
    key = _cache_key(question)
    if not history and (hit := _cache_get(key)):
        log.info("chat session=%s q=%r cache=hit", session_id_var.get(), question[:300])
        return hit

    prefetch = _pool.submit(_prefetch, question)  # jalan paralel dengan perencana
    p, planner_msgs = plan(question, history)
    t_plan = time.perf_counter()

    stat_results, stat_errors, failures = run_stats(p["queries"])

    # Satu kali kesempatan memperbaiki rencana: kueri ditolak, atau hasil terpotong tanpa urutan nilai.
    issues = _issues(stat_results, stat_errors)
    if issues:
        fix = ("Beberapa kueri bermasalah:\n- " + "\n- ".join(issues) +
               "\nPerbaiki dan kirim ulang objek JSON lengkap.")
        obj, _ = _ask_planner(planner_msgs + [{"role": "user", "content": fix}])
        if obj is not None:
            p2 = _normalize_plan(obj)
            r2, e2, f2 = run_stats(p2["queries"])
            if len(_issues(r2, e2)) < len(issues):
                p, stat_results, stat_errors, failures = p2, r2, e2, f2
    t_stats = time.perf_counter()

    planner_wants_docs = bool(p["search"] or p["search_filter"])
    docs, p, search_ok = find_docs(question, p, prefetch.result())
    t_docs = time.perf_counter()

    top_sim = max((d.get("similarity") or 0 for d in docs), default=0.0)
    has_numbers = bool(stat_results or stat_errors or failures)

    if not has_numbers and not search_ok:
        # Jangan menjawab "tidak ada data" bila sebenarnya pencarian yang rusak.
        raise RuntimeError("pencarian dokumen gagal dan tidak ada hasil hitungan")

    # Tidak ada angka dan tidak ada dokumen yang cukup mirip: jawab "tidak ada data" tanpa memanggil
    # LLM lagi. Pada pertanyaan lanjutan yang perencananya tidak meminta pencarian, biarkan LLM
    # memutuskan karena pertanyaannya bergantung pada riwayat.
    gate = not has_numbers and top_sim < NO_ANSWER_SIM and (not history or planner_wants_docs)
    if gate:
        text, sources, context = NO_DATA_ANSWER, [], "(tidak ada konteks)"
    else:
        context = build_context(stat_results, stat_errors, failures, docs)
        messages = ([{"role": "system", "content": prompts.ANSWER_SYSTEM}] + history +
                    [{"role": "user", "content": f"KONTEKS:\n{context}\n\nPERTANYAAN: {question}"}])
        text = llm.chat(messages, max_tokens=1500, temperature=0.1)
        sources = []
        if SHOW_SOURCES:
            sources = [f"Perhitungan: {r['description']}" for r in stat_results]
            sources += [f"Dokumen: {d['key']}" for d in docs]
            sources = list(dict.fromkeys(sources))  # buang duplikat, urutan tetap
    t_end = time.perf_counter()

    log.info(
        "chat session=%s q=%r stat_queries=%d stat_errors=%d docs=%d peraturan=%d filter=%s "
        "top_sim=%.3f no_data=%s | plan=%.1fs stats=%.1fs docs=%.1fs answer=%.1fs total=%.1fs",
        session_id_var.get(), question[:300], len(stat_results), len(stat_errors), len(docs),
        sum(_is_peraturan(d) for d in docs), p.get("search_filter"), top_sim, gate,
        t_plan - t0, t_stats - t_plan, t_docs - t_stats, t_end - t_docs, t_end - t0,
    )
    result = {"answer": text, "sources": sources, "plan": p, "context": context}
    if not history and not failures:
        _cache_put(key, result)
    return result
