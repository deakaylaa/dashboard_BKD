import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session
from groq import Groq

from app.database import get_db

logger = logging.getLogger(__name__)

router = APIRouter()

# strip(): buang spasi/newline/tanda kutip yang sering ikut tersalin ke .env
AI_INSIGHT = (os.getenv("AI_INSIGHT") or "").strip().strip("\"'").strip() or None
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
groq_client = Groq(api_key=AI_INSIGHT) if AI_INSIGHT else None
# Log key yang terbaca (disamarkan) untuk memastikan key baru yang terpakai.
logger.info(
    "AI_INSIGHT terbaca: %s (panjang %d)",
    f"{AI_INSIGHT[:4]}...{AI_INSIGHT[-4:]}" if AI_INSIGHT else "KOSONG",
    len(AI_INSIGHT or ""),
)


def _call_llm(prompt: str) -> str:
    """Panggil Groq dan kembalikan teks mentah balasan model.

    Dicoba sampai 3 kali dengan jeda bertahap (2 dtk, 5 dtk) karena kegagalan
    paling umum adalah rate limit (429) / overload sesaat. Alasan kegagalan
    terakhir dicatat ke log server dan diteruskan ke frontend lewat
    "stale_reason" supaya penyebabnya terlihat.
    """
    last_error = None
    for attempt, delay in enumerate((0, 2, 5), start=1):
        if delay:
            time.sleep(delay)
        try:
            response = groq_client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.4,
            )
            return (response.choices[0].message.content or "").strip()
        except Exception as e:
            last_error = e
            logger.warning("Groq gagal (percobaan %d/3): %s", attempt, e)
            # 401/403 = API key salah/dicabut. Diulang pun hasilnya sama.
            if getattr(e, "status_code", None) in (401, 403):
                raise HTTPException(
                    status_code=502,
                    detail="API key Groq ditolak (401). Periksa AI_INSIGHT di .env, "
                           "buat key baru di console.groq.com, lalu restart backend.",
                )
    raise HTTPException(status_code=502, detail=f"Gagal menghubungi Groq: {last_error}")


# ============================================================
# CACHE TABLE
# ============================================================
# Cache 1 baris (id selalu 1). "fingerprint" adalah hash dari data
# dashboard yang dipakai untuk generate insight. Selama fingerprint
# tidak berubah (artinya data ASN belum berubah), endpoint cukup
# membaca baris ini dari database, tanpa memanggil Groq lagi.

_CACHE_TABLE_DDL = text(r"""
    CREATE TABLE IF NOT EXISTS ai_insights_cache (
        id INTEGER PRIMARY KEY DEFAULT 1,
        fingerprint TEXT NOT NULL,
        insights JSONB NOT NULL,
        generated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ai_insights_cache_single_row CHECK (id = 1)
    )
""")
# Catatan: kolom "insights" sekarang menyimpan objek {"headline": ..., "insights": [...]}
# (sebelumnya array insight saja). Tidak perlu migrasi/ALTER TABLE karena
# kolomnya sudah JSONB — cukup bentuk isinya yang berubah.


def _ensure_cache_table(db: Session) -> None:
    db.execute(_CACHE_TABLE_DDL)
    db.commit()


def _build_context(db: Session) -> dict:
    # Import di dalam fungsi supaya modul router ini ringan saat di-load.
    # (tidak ada circular import lagi sejak dashboard dipisah dari main.py).
    from app.routers.dashboard import dashboard_all

    data = dashboard_all(db)

    # HANYA bagian yang benar-benar tampil di halaman Beranda (kartu ringkasan
    # + tiap grafik) yang dikirim, supaya insight yang dihasilkan sejalan
    # dengan apa yang dilihat pengguna di layar. Sengaja TIDAK menyertakan
    # data per OPD (top_opd, opd_risk dengan skor komposit) karena tidak ada
    # grafiknya di Beranda; kalau ikut dikirim, AI akan membahas skor/OPD yang
    # tidak terlihat pembaca.
    puncak_pensiun = (
        max(data["pensiun"], key=lambda r: r["total"]) if data["pensiun"] else None
    )

    return {
        "summary": data["summary"],
        "status_kepegawaian": data["status"],
        "generasi": data["generasi"],
        "generasi_per_status": data["generasi_by_status"],
        "proyeksi_pensiun_per_tahun": data["pensiun"],
        # Tahun puncak berdasarkan total seluruh ASN, sama dengan penanda
        # "Puncak" di grafik Proyeksi Pensiun per Tahun.
        "puncak_pensiun_total": puncak_pensiun,
        # Jumlah pejabat struktural yang BUP-nya <= 2 tahun (bukan posisi
        # yang sudah kosong).
        "risiko_kekosongan_eselon": data["eselon_risk"],
        # Grafik "Jabatan dengan Proporsi Pensiun Tertinggi (PNS 2026-2030)".
        # Isi: tahun_awal/tahun_akhir, urut ("pct" = diurutkan dari persentase
        # tertinggi), min_pemangku (jabatan dengan pemangku lebih sedikit dari
        # ini tidak diikutkan), total_pensiun (seluruh PNS yang pensiun pada
        # rentang itu, semua jabatan), top_pensiun (jumlah pensiun pada jabatan
        # yang ditampilkan), dan items: per jabatan ada klaster, total pemangku,
        # pensiun, serta pct (persentase pemangku JABATAN ITU yang pensiun).
        # Cakupannya hanya PNS. Menggantikan "sebaran_klaster_jabatan"
        # (ranking klaster hanya mengulang fakta bahwa guru terbesar).
        # Daftar ini diurutkan menurut persen, BUKAN menurut jumlah pensiun,
        # jadi jabatan dengan jumlah pensiun besar tapi persen rendah bisa
        # tidak masuk. Tiap item juga memuat jumlah_opd (berapa OPD induk yang
        # punya jabatan itu) dan opd_terbanyak (OPD induk dengan pensiun
        # terbanyak, beserta opd_terbanyak_pensiun dan opd_terbanyak_total).
        "jabatan_proporsi_pensiun_tertinggi_pns": data["jabatan_pensiun"],
    }


# Naikkan nilai ini tiap prompt/format insight diubah, supaya cache lama
# otomatis dianggap kedaluwarsa dan insight digenerate ulang.
PROMPT_VERSION = "6"  # v6: konteks dan prompt dibatasi ke data yang tampil di Beranda (tanpa skor OPD)


def _fingerprint(context: dict) -> str:
    raw = PROMPT_VERSION + json.dumps(context, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _get_cached_row(db: Session) -> dict | None:
    return (
        db.execute(
            text(
                "SELECT fingerprint, insights, generated_at "
                "FROM ai_insights_cache WHERE id = 1"
            )
        )
        .mappings()
        .first()
    )


# ============================================================
# CACHE TABLE — Proyeksi Pensiun (BUP)
# ============================================================
# Beda dari cache Beranda: insight di halaman ini berubah tergantung
# filter status (SEMUA/PNS/PPPK/PPPK PW), jadi cache-nya keyed per status
# ("status_key"), bukan satu baris tetap seperti ai_insights_cache.

_PENSIUN_CACHE_TABLE_DDL = text(r"""
    CREATE TABLE IF NOT EXISTS ai_insights_pensiun_cache (
        status_key TEXT PRIMARY KEY,
        fingerprint TEXT NOT NULL,
        insights JSONB NOT NULL,
        generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
""")


def _ensure_pensiun_cache_table(db: Session) -> None:
    db.execute(_PENSIUN_CACHE_TABLE_DDL)
    db.commit()


def _pensiun_status_key(status: str | None) -> str:
    return status if status else "SEMUA"


def _get_cached_pensiun_row(db: Session, status_key: str) -> dict | None:
    return (
        db.execute(
            text(
                "SELECT fingerprint, insights, generated_at "
                "FROM ai_insights_pensiun_cache WHERE status_key = :status_key"
            ),
            {"status_key": status_key},
        )
        .mappings()
        .first()
    )


def _build_pensiun_context(status: str | None, db: Session) -> dict:
    # Import di dalam fungsi supaya modul router ini ringan saat di-load.
    # (tidak ada circular import lagi sejak dashboard dipisah dari main.py).
    from app.routers.pensiun_bup import dashboard_pensiun_bup

    data = dashboard_pensiun_bup(status=status, db=db)

    return {
        "filter_status": status or "SEMUA",
        "kpi": data["kpi"],
        "lonjakan": data["lonjakan"],
        # opd_breakdown sudah difilter ke OPD Kritis/Waspada (atau ditambal
        # sampai minimal PENSIUN_BUP_DEFAULT_MIN_OPD) di endpoint aslinya,
        # jadi biasanya sudah cukup ringkas untuk dikirim seluruhnya. Tetap
        # dibatasi 15 baris teratas untuk jaga-jaga.
        "opd_breakdown": data["opd_breakdown"][:15],
        # Dua ranking terpisah (volume vs persentase) supaya AI bisa
        # menyebut eksplisit kalau OPD volume terbesar belum tentu OPD
        # paling berisiko secara persentase, dan sebaliknya.
        "opd_top_volume": data["opd_top_volume"],
        "opd_top_persen": data["opd_top_persen"],
        "total_asn_jatim": data.get("total_asn_jatim"),
    }


def _generate_pensiun_insights(context: dict, status: str | None) -> dict:
    status_label = status or "seluruh ASN (PNS, PPPK, dan PPPK Paruh Waktu)"

    prompt = f"""Kamu adalah analis kepegawaian untuk BKD Provinsi Jawa Timur, menulis
konten untuk kartu "Rekomendasi & Insight Utama" di halaman "Proyeksi Pensiun (BUP)"
dashboard ASN. Data di bawah ini sudah difilter untuk status kepegawaian: {status_label}.
Berikut datanya dalam format JSON — KPI ringkas, lonjakan tahun-ke-tahun terbesar,
tabel breakdown OPD paling genting (diurutkan berdasarkan persentase_opd, yaitu
jumlah pegawai OPD yang pensiun 5 tahun ke depan dibagi total ASN SELURUH Jawa Timur
("total_asn_jatim"), BUKAN dibagi pegawai OPD itu sendiri), serta dua ranking terpisah OPD berdasarkan volume
absolut dan berdasarkan persentase:

{json.dumps(context, ensure_ascii=False, default=str)}

Tulis dua bagian:

1. "headline": satu paragraf pendek (2-4 kalimat) berisi rekomendasi utama —
   OPD dengan urgensi tertinggi (field "urgensi": "Kritis" diprioritaskan di atas
   "Waspada"), sifat risikonya (guru, tenaga kesehatan, atau struktural, dilihat
   dari "klaster_dominan" dan "kategori"), dan langkah prioritas yang disarankan.
2. "insights": 3-5 insight tentang gelombang pensiun dan risiko regenerasi.

Aturan penulisan untuk semua teks:
- Bahasa Indonesia formal, kalimat utuh dan jelas — bukan sekadar menyebut ulang angka mentah.
- Angka ribuan pakai format Indonesia (titik sebagai pemisah, contoh: 7.584).
- Sebut nama OPD secara eksplisit dari data "opd_breakdown", jangan generik ("beberapa OPD").
- "persen_opd" adalah kontribusi OPD terhadap total ASN Jawa Timur (bukan persentase
  dari pegawai OPD itu sendiri). Selalu sebut cakupannya ("dari total ASN Jawa Timur")
  dan jangan menyebut OPD "kehilangan sekian persen pegawainya".
- Urgensi: >=5% total ASN Jatim = Kritis, 2-5% = Waspada, <2% = Aman.
- Kalau "lonjakan" ada dan pct-nya besar, sebutkan sebagai sinyal yang perlu diverifikasi
  (pola demografis klaster usia vs kemungkinan anomali data), bukan fakta pasti.
- "insights" maksimal 2 kalimat masing-masing, setiap insight fokus pada satu temuan berbeda
  (jangan mengulang angka yang sama di insight lain), dan utamakan yang actionable bagi BKD.
- Jangan pakai tanda pisah "–"/"—" untuk menyambung anak kalimat (mis. "...ke depan — perlu...").
  Gunakan kata sambung biasa (sehingga, yang, namun, karena, dst.) atau koma supaya kalimatnya
  mengalir sebagai satu kalimat utuh, bukan potongan-potongan yang disambung tanda baca.
Balas HANYA dalam format JSON object seperti ini, tanpa teks lain, tanpa markdown:
{{"headline": "...", "insights": [{{"level": "critical", "text": "..."}}, {{"level": "warning", "text": "..."}}]}}
Level yang valid hanya: "critical", "warning", "info"."""

    raw_text = _call_llm(prompt)
    raw_text = raw_text.replace("```json", "").replace("```", "").strip()

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError:
        result = {"headline": raw_text, "insights": []}

    if not isinstance(result, dict):
        result = {"headline": "", "insights": []}
    result.setdefault("headline", "")
    result.setdefault("insights", [])

    return result


def _flatten(
    payload: dict,
    generated_at,
    *,
    cached: bool,
    stale: bool = False,
    stale_reason: str | None = None,
) -> dict:
    # "payload" berbentuk {"headline": str, "insights": [...]} (baik yang baru
    # digenerate maupun yang dibaca dari kolom JSONB ai_insights_cache).
    # Diratakan di sini supaya response API-nya flat — headline dan insights
    # jadi field terpisah di top-level, bukan nested — sesuai bentuk yang
    # dibaca frontend (AiInsightsResponse).
    result = {
        "headline": payload.get("headline", ""),
        "insights": payload.get("insights", []),
        "generated_at": generated_at,
        "cached": cached,
        "stale": stale,
    }
    if stale_reason is not None:
        result["stale_reason"] = stale_reason
    return result


def _generate_insights(context: dict) -> dict:
    prompt = f"""Kamu adalah analis kepegawaian untuk BKD Provinsi Jawa Timur, menulis
konten untuk kartu "Rekomendasi & Insight Utama" di halaman Beranda dashboard ASN.
Kartu ini berada tepat di bawah grafik-grafik Beranda, jadi isinya HARUS sejalan dengan
yang dilihat pembaca di halaman itu. Beranda hanya menampilkan: ringkasan kepegawaian,
status kepegawaian, komposisi generasi per status, distribusi generasi (total), proyeksi
pensiun per tahun, jabatan PNS dengan proporsi pensiun tertinggi, dan risiko kekosongan
jabatan struktural. Berikut datanya per Agustus 2026 dalam format JSON:

{json.dumps(context, ensure_ascii=False, default=str)}

Tulis dua bagian:

1. "headline": satu paragraf pendek (2-4 kalimat) berisi rekomendasi utama, berdasarkan
   temuan paling genting dari grafik-grafik Beranda (mis. jabatan dengan proporsi pensiun
   tertinggi, jabatan struktural yang mendekati BUP, atau puncak pensiun) dan langkah
   prioritas yang disarankan.
2. "insights": 3-5 insight tentang gelombang pensiun, jabatan dengan proporsi pensiun
   tertinggi, kekosongan jabatan struktural, dan komposisi generasi.

Aturan penulisan untuk semua teks:
- Bahasa Indonesia formal, kalimat utuh dan jelas — bukan sekadar menyebut ulang angka mentah.
- Angka ribuan pakai format Indonesia (titik sebagai pemisah, contoh: 7.584).
- Wajib ada minimal satu insight yang membahas "jabatan_proporsi_pensiun_tertinggi_pns". Data
  ini HANYA mencakup PNS (bukan PPPK), jadi sebutkan eksplisit "PNS" dan jangan dicampur dengan
  angka gabungan seluruh ASN tanpa keterangan cakupan. Daftar ini diurutkan dari "pct"
  tertinggi (porsi pemangku jabatan itu sendiri yang pensiun), BUKAN dari jumlah pensiun
  terbanyak, dan hanya memuat jabatan dengan pemangku minimal "min_pemangku". Jadi jangan
  menyebutnya "jabatan yang paling banyak kosong", dan jangan menyimpulkan jabatan di luar
  daftar aman atau kecil. "pct" adalah persentase pemangku JABATAN ITU SENDIRI yang pensiun
  pada rentang "tahun_awal" sampai "tahun_akhir", bukan persentase dari total ASN; "pensiun"
  adalah jumlah orangnya. Jabatan dengan "pct" 50 atau lebih berarti separuh lebih
  pemangkunya pensiun, tenaga berpengalaman di jabatan itu berisiko hilang hampir bersamaan.
  Bandingkan jumlah orangnya juga: jabatan dengan "pct" tinggi tapi pemangku sedikit berbeda
  dampaknya dengan jabatan berpemangku ribuan. "top_pensiun" dibanding "total_pensiun" hanya
  menunjukkan porsi pensiun yang berada di jabatan-jabatan pada daftar ini; jangan
  menafsirkannya sebagai pensiun yang terpusat pada sedikit jabatan.
  Tiap jabatan punya "jumlah_opd" dan "opd_terbanyak". Kalau "jumlah_opd" banyak (mis.
  jabatan struktural seperti Kepala Bidang atau Kepala UPT), "pct" adalah rata-rata lintas
  OPD dan kekosongan terjadi di tiap OPD secara terpisah, bukan satu pool yang bisa saling
  menutup. Dalam kasus itu sebut OPD dengan pensiun terbanyak ("opd_terbanyak", dengan
  "opd_terbanyak_pensiun" dari "opd_terbanyak_total" pemangku) dan jangan menyimpulkan
  seluruh OPD sama berisikonya. Kalau "jumlah_opd" 1, cukup sebut jabatannya berada di OPD itu.
- Jangan menyatakan atau menyiratkan bahwa PNS yang pensiun otomatis digantikan oleh PPPK.
  Kebutuhan formasi ditetapkan dari analisis jabatan dan analisis beban kerja, bukan dari
  jumlah pensiun. Rekomendasi yang boleh: kaderisasi, alih pengetahuan (knowledge transfer),
  dan usulan formasi berbasis analisis jabatan. Jabatan struktural tidak dapat diisi PPPK.
- Jangan menjadikan fakta "klaster atau jabatan guru paling banyak" sebagai temuan utama;
  itu sudah jelas bagi pembaca. Utamakan temuan yang tidak kasatmata, misalnya jabatan kecil
  yang porsi pensiunnya sangat tinggi.
- Bahas HANYA yang ada pada data JSON di atas. Jangan menyebut skor komposit, skor atau
  kategori risiko OPD, algoritma genetika, atau meranking OPD sebagai "OPD dengan risiko
  tertinggi", karena itu tidak tampil di Beranda. Nama OPD hanya boleh muncul sebagai
  keterangan sebuah jabatan ("opd_terbanyak"), bukan sebagai temuan utama.
- "summary.akan_pensiun_3_tahun" adalah gabungan SELURUH ASN (PNS, PPPK, dan PPPK Paruh Waktu),
  bukan PNS saja. Tulis "ASN" atau "pegawai", jangan "PNS".
- Untuk tahun puncak pensiun, pakai "puncak_pensiun_total" (total seluruh ASN, sama dengan
  penanda Puncak di grafik). Kalau menyebut angka per tahun dari kolom "pns", "pppk_full",
  atau "pppk_pw", tulis eksplisit statusnya dan jangan dicampur dengan angka total.
- "risiko_kekosongan_eselon" adalah jumlah pejabat struktural yang akan memasuki BUP dalam
  2 tahun, BUKAN posisi yang sudah kosong. Tulis "pejabat ... yang akan memasuki BUP", jangan
  "posisi kosong" atau "jabatan kosong".
- Jangan menulis nama field atau kode teknis (pct, pensiun, jumlah_opd, opd_terbanyak, klaster,
  JF MEDIS, dan sejenisnya). Pakai bahasa biasa, mis. "persentase pemangku yang pensiun".
- Kalau menyebut angka dari "generasi_per_status", sebutkan eksplisit status kepegawaiannya
  (mis. "PNS", "PPPK Penuh Waktu", "PPPK Paruh Waktu"). Kalau dari "generasi" (total), sebutkan
  eksplisit bahwa itu gabungan seluruh ASN — jangan campur dua angka ini tanpa keterangan cakupan,
  supaya tidak terlihat kontradiksi dengan grafik lain di halaman yang cakupannya beda.
- "insights" maksimal 2 kalimat masing-masing, setiap insight fokus pada satu temuan berbeda
  (jangan mengulang angka yang sama di insight lain), dan utamakan yang actionable bagi BKD.
- Tandai informasi terpenting (nama jabatan dan angka kuncinya) dengan **dua bintang**,
  contoh: "**Guru Ahli Madya** memiliki **3.797 PNS** yang memasuki BUP". Maksimal 2 sampai 3 penanda per
  teks, jangan tandai seluruh kalimat. Jangan pakai format markdown lain.
- Jangan pakai tanda pisah "–"/"—" untuk menyambung anak kalimat (mis. "...ke depan — perlu...").
  Gunakan kata sambung biasa (sehingga, yang, namun, karena, dst.) atau koma supaya kalimatnya
  mengalir sebagai satu kalimat utuh, bukan potongan-potongan yang disambung tanda baca.
Balas HANYA dalam format JSON object seperti ini, tanpa teks lain, tanpa markdown:
{{"headline": "...", "insights": [{{"level": "critical", "text": "..."}}, {{"level": "warning", "text": "..."}}]}}
Level yang valid hanya: "critical", "warning", "info"."""

    raw_text = _call_llm(prompt)
    raw_text = raw_text.replace("```json", "").replace("```", "").strip()

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError:
        result = {"headline": raw_text, "insights": []}

    # Jaga-jaga kalau model tidak taat skema (mis. field hilang).
    if not isinstance(result, dict):
        result = {"headline": "", "insights": []}
    result.setdefault("headline", "")
    result.setdefault("insights", [])

    return result


@router.get("/api/insights/pensiun-bup")
def pensiun_bup_ai_insights(
    status: str | None = Query(
        None,
        description="None=semua, 'PNS', 'PPPK', 'PPPK PW' — sama seperti filter di halaman",
    ),
    force_refresh: bool = Query(
        False, description="Lewati cache dan generate ulang meski data belum berubah"
    ),
    db: Session = Depends(get_db),
):
    if not groq_client:
        raise HTTPException(
            status_code=503,
            detail="AI_INSIGHT belum diisi di .env",
        )

    _ensure_pensiun_cache_table(db)

    status_key = _pensiun_status_key(status)
    context = _build_pensiun_context(status, db)

    if context["kpi"] is None:
        # Tidak ada data pensiun untuk filter status ini (mis. data belum
        # lengkap) — tidak ada yang perlu dianalisis, jangan panggil Groq.
        return _flatten(
            {"headline": "", "insights": []}, datetime.now(timezone.utc), cached=False
        )

    fingerprint = _fingerprint(context)

    cached = None
    if not force_refresh:
        cached = _get_cached_pensiun_row(db, status_key)

        if cached and cached["fingerprint"] == fingerprint:
            return _flatten(cached["insights"], cached["generated_at"], cached=True)

    try:
        insights = _generate_pensiun_insights(context, status)
    except HTTPException as exc:
        stale_row = (
            cached if cached is not None else _get_cached_pensiun_row(db, status_key)
        )
        if stale_row:
            return _flatten(
                stale_row["insights"],
                stale_row["generated_at"],
                cached=True,
                stale=True,
                stale_reason=exc.detail,
            )
        raise

    generated_at = datetime.now(timezone.utc)

    db.execute(
        text("""
            INSERT INTO ai_insights_pensiun_cache (status_key, fingerprint, insights, generated_at)
            VALUES (:status_key, :fingerprint, CAST(:insights AS JSONB), :generated_at)
            ON CONFLICT (status_key) DO UPDATE SET
                fingerprint = EXCLUDED.fingerprint,
                insights = EXCLUDED.insights,
                generated_at = EXCLUDED.generated_at
            """),
        {
            "status_key": status_key,
            "fingerprint": fingerprint,
            "insights": json.dumps(insights, ensure_ascii=False),
            "generated_at": generated_at,
        },
    )
    db.commit()

    return _flatten(insights, generated_at, cached=False)


@router.get("/api/insights")
def dashboard_ai_insights(
    force_refresh: bool = Query(
        False, description="Lewati cache dan generate ulang meski data belum berubah"
    ),
    db: Session = Depends(get_db),
):
    if not groq_client:
        raise HTTPException(
            status_code=503,
            detail="AI_INSIGHT belum diisi di .env",
        )

    _ensure_cache_table(db)

    # Fingerprint dihitung dari data yang sama yang dikirim ke model,
    # jadi begitu ada ASN baru/berubah, hash-nya otomatis ikut berubah.
    context = _build_context(db)
    fingerprint = _fingerprint(context)

    cached = None
    if not force_refresh:
        cached = _get_cached_row(db)

        if cached and cached["fingerprint"] == fingerprint:
            return _flatten(cached["insights"], cached["generated_at"], cached=True)

    # Perlu generate baru (data berubah, belum pernah ada cache, atau
    # force_refresh). Kalau Groq gagal (mis. rate limit atau
    # overload) dan ada cache lama di database, tampilkan cache lama itu
    # dulu (ditandai stale=True) daripada langsung gagal total ke
    # frontend dan jatuh ke insight rule-based.
    try:
        insights = _generate_insights(context)
    except HTTPException as exc:
        # cached belum tentu sudah di-query di atas (mis. saat force_refresh),
        # jadi ambil di sini kalau belum ada.
        stale_row = cached if cached is not None else _get_cached_row(db)
        if stale_row:
            return _flatten(
                stale_row["insights"],
                stale_row["generated_at"],
                cached=True,
                stale=True,
                stale_reason=exc.detail,
            )
        raise

    generated_at = datetime.now(timezone.utc)

    db.execute(
        text("""
            INSERT INTO ai_insights_cache (id, fingerprint, insights, generated_at)
            VALUES (1, :fingerprint, CAST(:insights AS JSONB), :generated_at)
            ON CONFLICT (id) DO UPDATE SET
                fingerprint = EXCLUDED.fingerprint,
                insights = EXCLUDED.insights,
                generated_at = EXCLUDED.generated_at
            """),
        {
            "fingerprint": fingerprint,
            "insights": json.dumps(insights, ensure_ascii=False),
            "generated_at": generated_at,
        },
    )
    db.commit()

    return _flatten(insights, generated_at, cached=False)
