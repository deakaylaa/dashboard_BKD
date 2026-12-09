from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import REFERENCE_DATE
from app.database import get_db
from app.routers.pensiun_bup import dashboard_pensiun_bup

router = APIRouter(tags=["Dashboard"])


# ============================================================
# 1. SUMMARY DASHBOARD
# ============================================================


@router.get("/api/dashboard/summary")
def dashboard_summary(db: Session = Depends(get_db)):

    query = text(r"""
        WITH semua_asn AS (
            SELECT umur::numeric AS usia, safe_to_date(tmt_bup) AS tanggal_bup
            FROM pns

            UNION ALL

            SELECT usia::numeric AS usia, safe_to_date(bup) AS tanggal_bup
            FROM pppk_full

            UNION ALL

            SELECT usia::numeric AS usia, safe_to_date(tmt_bup) AS tanggal_bup
            FROM pppk_pw
        )

        SELECT
            (SELECT COUNT(*) FROM pns) AS total_pns,
            (SELECT COUNT(*) FROM pppk_full) AS total_pppk_full,
            (SELECT COUNT(*) FROM pppk_pw) AS total_pppk_pw,
            (SELECT COUNT(*) FROM semua_asn) AS total_asn,
            (SELECT COUNT(DISTINCT opd_induk) FROM (
                SELECT TRIM(split_part(opd, ' - ', 1)) AS opd_induk FROM pns WHERE opd IS NOT NULL
                UNION
                SELECT TRIM(split_part(opd, ' - ', 1)) FROM pppk_full WHERE opd IS NOT NULL
                UNION
                SELECT TRIM(split_part(opd, ' - ', 1)) FROM pppk_pw WHERE opd IS NOT NULL
            ) x WHERE opd_induk <> '') AS total_opd,
            (SELECT ROUND(AVG(usia), 1) FROM semua_asn WHERE usia IS NOT NULL) AS avg_usia,
            (SELECT COUNT(*) FROM semua_asn
                WHERE tanggal_bup IS NOT NULL
                  AND tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '3 years'
            ) AS akan_pensiun_3_tahun
    """)

    result = db.execute(query, {"ref_date": REFERENCE_DATE}).mappings().first()

    total_asn = result["total_asn"] or 0
    total_pns = result["total_pns"] or 0
    total_pppk_full = result["total_pppk_full"] or 0
    total_pppk_pw = result["total_pppk_pw"] or 0

    def pct(n):
        return round((n * 100.0 / total_asn), 1) if total_asn else 0

    return {
        "total_asn": total_asn,
        "total_opd": result["total_opd"] or 0,
        "avg_usia": float(result["avg_usia"] or 0),
        "akan_pensiun_3_tahun": result["akan_pensiun_3_tahun"] or 0,
        "pns": {"total": total_pns, "pct": pct(total_pns)},
        "pppk_full": {"total": total_pppk_full, "pct": pct(total_pppk_full)},
        "pppk_pw": {"total": total_pppk_pw, "pct": pct(total_pppk_pw)},
    }


# ============================================================
# 2. STATUS KEPEGAWAIAN
# ============================================================


@router.get("/api/dashboard/status")
def dashboard_status(db: Session = Depends(get_db)):

    query = text(r"""
        WITH semua_asn AS (

            SELECT
                id,
                status_kepegawaian
            FROM pns

            UNION ALL

            SELECT
                id,
                status_kepegawaian
            FROM pppk_full

            UNION ALL

            SELECT
                id,
                status_kepegawaian
            FROM pppk_pw
        ),

        total AS (
            SELECT COUNT(*) AS total
            FROM semua_asn
        )

        SELECT
            status_kepegawaian AS name,
            COUNT(*) AS value,
            ROUND(
                COUNT(*) * 100.0 /
                NULLIF((SELECT total FROM total), 0),
                1
            ) AS pct
        FROM semua_asn
        GROUP BY status_kepegawaian
        ORDER BY value DESC
    """)

    rows = db.execute(query).mappings().all()

    return [
        {
            "name": row["name"],
            "value": row["value"],
            "pct": float(row["pct"] or 0),
        }
        for row in rows
    ]


# ============================================================
# 3. KOMPOSISI GENERASI
# ============================================================


@router.get("/api/dashboard/generasi")
def dashboard_generasi(db: Session = Depends(get_db)):

    query = text(r"""
        WITH semua_asn AS (

            SELECT usia_data AS usia, status_kepegawaian
            FROM (
                SELECT
                    umur AS usia_data,
                    status_kepegawaian
                FROM pns

                UNION ALL

                SELECT
                    usia AS usia_data,
                    status_kepegawaian
                FROM pppk_full

                UNION ALL

                SELECT
                    usia AS usia_data,
                    status_kepegawaian
                FROM pppk_pw
            ) x
            WHERE usia_data IS NOT NULL
        ),

        klasifikasi AS (
            SELECT
                status_kepegawaian,
                CASE
                    WHEN usia >= 61 THEN 'BabyBoom'
                    WHEN usia >= 45 THEN 'GenX'
                    WHEN usia >= 29 THEN 'Milenial'
                    ELSE 'GenZ'
                END AS generasi
            FROM semua_asn
        )

        SELECT
            generasi,
            COUNT(*) AS value
        FROM klasifikasi
        GROUP BY generasi
        ORDER BY
            CASE generasi
                WHEN 'BabyBoom' THEN 1
                WHEN 'GenX' THEN 2
                WHEN 'Milenial' THEN 3
                WHEN 'GenZ' THEN 4
            END
    """)

    rows = db.execute(query).mappings().all()

    return [
        {
            "name": row["generasi"],
            "value": row["value"],
        }
        for row in rows
    ]


# ============================================================
# 4. GENERASI BERDASARKAN STATUS
# ============================================================


@router.get("/api/dashboard/generasi-by-status")
def dashboard_generasi_by_status(
    db: Session = Depends(get_db),
):

    query = text(r"""
        WITH semua_asn AS (

            SELECT
                status_kepegawaian,
                umur AS usia
            FROM pns

            UNION ALL

            SELECT
                status_kepegawaian,
                usia
            FROM pppk_full

            UNION ALL

            SELECT
                status_kepegawaian,
                usia
            FROM pppk_pw
        ),

        klasifikasi AS (
            SELECT
                status_kepegawaian,

                CASE
                    WHEN usia >= 61 THEN 'BabyBoom'
                    WHEN usia >= 45 THEN 'GenX'
                    WHEN usia >= 29 THEN 'Milenial'
                    ELSE 'GenZ'
                END AS generasi

            FROM semua_asn
            WHERE usia IS NOT NULL
        )

        SELECT
            status_kepegawaian AS status,

            COUNT(*) FILTER (
                WHERE generasi = 'BabyBoom'
            ) AS "BabyBoom",

            COUNT(*) FILTER (
                WHERE generasi = 'GenX'
            ) AS "GenX",

            COUNT(*) FILTER (
                WHERE generasi = 'Milenial'
            ) AS "Milenial",

            COUNT(*) FILTER (
                WHERE generasi = 'GenZ'
            ) AS "GenZ"

        FROM klasifikasi
        GROUP BY status_kepegawaian
        ORDER BY status_kepegawaian
    """)

    rows = db.execute(query).mappings().all()

    return [
        {
            "status": row["status"],
            "BabyBoom": row["BabyBoom"],
            "GenX": row["GenX"],
            "Milenial": row["Milenial"],
            "GenZ": row["GenZ"],
        }
        for row in rows
    ]


# ============================================================
# 5. PROYEKSI PENSIUN
# ============================================================


@router.get("/api/dashboard/pensiun")
def dashboard_pensiun(db: Session = Depends(get_db)):

    query = text(r"""
        WITH semua_asn AS (

            SELECT
                'pns' AS jenis,
                safe_to_date(tmt_bup) AS tanggal_bup
            FROM pns
            WHERE tmt_bup IS NOT NULL

            UNION ALL

            SELECT
                'pppk_full' AS jenis,
                safe_to_date(bup) AS tanggal_bup
            FROM pppk_full
            WHERE bup IS NOT NULL

            UNION ALL

            SELECT
                'pppk_pw' AS jenis,
                safe_to_date(tmt_bup) AS tanggal_bup
            FROM pppk_pw
            WHERE tmt_bup IS NOT NULL
        )

        SELECT
            EXTRACT(YEAR FROM tanggal_bup)::int AS year,
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE jenis = 'pns') AS pns,
            COUNT(*) FILTER (WHERE jenis = 'pppk_full') AS pppk_full,
            COUNT(*) FILTER (WHERE jenis = 'pppk_pw') AS pppk_pw
        FROM semua_asn
        WHERE tanggal_bup IS NOT NULL
          AND EXTRACT(YEAR FROM tanggal_bup)
              BETWEEN 2026 AND 2031
        GROUP BY EXTRACT(YEAR FROM tanggal_bup)
        ORDER BY year
    """)

    rows = db.execute(query).mappings().all()

    return [
        {
            "year": str(row["year"]),
            "total": row["total"],
            # rincian per jenis kepegawaian (total = pns + pppk_full + pppk_pw)
            "pns": row["pns"],
            "pppk_full": row["pppk_full"],
            "pppk_pw": row["pppk_pw"],
        }
        for row in rows
    ]


# ============================================================
# 5c. SEBARAN KLASTER JABATAN + EKSPOSUR PENSIUN  (LEGACY)
# ============================================================
# CATATAN: tidak lagi dipakai grafik Beranda (digantikan 5d di bawah, karena
# ranking klaster kurang memberi insight: guru selalu yang terbesar).
# Endpoint dan key "klaster" di /api/dashboard sengaja dipertahankan supaya
# konsumen lain (mis. /api/insights atau halaman lain) tidak rusak. Kalau
# sudah dipastikan tidak ada yang memakai, fungsi ini dan key-nya di
# dashboard_all() aman dihapus.
#
# Komposisi ASN menurut klaster jabatan (guru, kesehatan, dst.) dan berapa
# yang pensiun 2026-2030. Klaster di luar 7 terbesar digabung ke "Lainnya".

KLASTER_TOP_N = 7


@router.get("/api/dashboard/klaster")
def dashboard_klaster(db: Session = Depends(get_db)):
    query = text(r"""
        WITH semua_asn AS (
            SELECT klaster, safe_to_date(tmt_bup) AS tanggal_bup
            FROM pns WHERE opd IS NOT NULL

            UNION ALL

            SELECT klaster, safe_to_date(bup) AS tanggal_bup
            FROM pppk_full WHERE opd IS NOT NULL

            UNION ALL

            SELECT klaster, safe_to_date(tmt_bup) AS tanggal_bup
            FROM pppk_pw WHERE opd IS NOT NULL
        )
        SELECT
            COALESCE(NULLIF(TRIM(klaster), ''), 'Tidak diketahui') AS klaster,
            COUNT(*) AS total,
            COUNT(*) FILTER (
                WHERE tanggal_bup IS NOT NULL
                  AND EXTRACT(YEAR FROM tanggal_bup) BETWEEN 2026 AND 2030
            ) AS pensiun_5_tahun
        FROM semua_asn
        GROUP BY 1
        ORDER BY total DESC
    """)
    rows = [dict(r) for r in db.execute(query).mappings().all()]

    # "Tidak diketahui" tidak informatif sebagai baris sendiri -> ikut "Lainnya"
    utama = [r for r in rows if r["klaster"] != "Tidak diketahui"][:KLASTER_TOP_N]
    nama_utama = {r["klaster"] for r in utama}
    sisa = [r for r in rows if r["klaster"] not in nama_utama]

    hasil = [
        {
            "klaster": r["klaster"],
            "total": int(r["total"]),
            "pensiun": int(r["pensiun_5_tahun"]),
        }
        for r in utama
    ]
    if sisa:
        hasil.append(
            {
                "klaster": "Lainnya",
                "total": int(sum(r["total"] for r in sisa)),
                "pensiun": int(sum(r["pensiun_5_tahun"] for r in sisa)),
            }
        )

    for h in hasil:
        h["aktif"] = h["total"] - h["pensiun"]
        h["pct"] = round(h["pensiun"] * 100.0 / h["total"], 1) if h["total"] else 0.0
    return hasil


# ============================================================
# 5d. JABATAN DENGAN PROPORSI PENSIUN TERTINGGI (PENSIUN PNS)
# ============================================================
# Pengganti grafik "Sebaran Klaster Jabatan". Ranking klaster atau ranking
# jumlah absolut hampir selalu menampilkan hal yang sama (guru terbesar),
# sehingga jabatan kecil yang nyaris habis pemangkunya tidak terlihat.
# Default sekarang meranking JABATAN spesifik berdasarkan PERSENTASE pemangku
# yang memasuki BUP pada 2026-2030, dengan batas minimal jumlah pemangku
# supaya jabatan yang hanya diisi beberapa orang tidak mendistorsi ranking.
# Jumlah orangnya tetap dikirim untuk label dan tooltip.
#
# Parameter:
#   urut          "pct" (default, proporsi tertinggi) atau "jumlah"
#                 (perilaku lama: jumlah pensiun terbanyak)
#   min_pemangku  batas minimal pemangku jabatan, hanya berlaku untuk urut=pct
#   limit         jumlah jabatan yang dikembalikan
#
# Ruang lingkup: hanya PNS. Pensiun PPPK sangat kecil (sekitar 3-4%) dan
# nama jabatan PPPK ditulis dengan format berbeda, sehingga menggabungkannya
# justru mengaburkan gambaran.
#
# Penafsiran: angka ini = jabatan yang akan ditinggalkan pemangkunya, BUKAN
# jumlah formasi yang otomatis dibuka atau otomatis digantikan PPPK. Formasi
# ditetapkan lewat analisis jabatan dan analisis beban kerja (UU 20/2023).
#
# Jendela waktu 2026-2030 sama dengan halaman Proyeksi Pensiun.

PENSIUN_TAHUN_AWAL = 2026
PENSIUN_TAHUN_AKHIR = 2030
JABATAN_PENSIUN_DEFAULT_LIMIT = 8
JABATAN_PENSIUN_MIN_PEMANGKU = 50


@router.get("/api/dashboard/jabatan-pensiun")
def dashboard_jabatan_pensiun(
    db: Session = Depends(get_db),
    limit: int = JABATAN_PENSIUN_DEFAULT_LIMIT,
    urut: str = "pct",
    min_pemangku: int = JABATAN_PENSIUN_MIN_PEMANGKU,
):
    limit = min(max(limit, 1), 50)
    urut = urut if urut in ("pct", "jumlah") else "pct"

    # Batas minimal pemangku hanya dipakai saat meranking berdasarkan persen.
    syarat_min = max(min_pemangku, 1) if urut == "pct" else 1

    # Nilai di bawah ini berasal dari whitelist di atas (bukan input mentah),
    # jadi aman disisipkan ke teks SQL.
    order_by = (
        "(pensiun::numeric / total) DESC, pensiun DESC, jabatan"
        if urut == "pct"
        else "pensiun DESC, total DESC, jabatan"
    )

    query = text(r"""
        WITH pns_jabatan AS (
            SELECT
                -- kunci case-insensitive supaya "KEPALA SEKSI" dan
                -- "Kepala Seksi" dihitung sebagai satu jabatan
                UPPER(TRIM(nama_jabatan)) AS kunci,
                TRIM(nama_jabatan) AS jabatan,
                COALESCE(NULLIF(TRIM(klaster), ''), 'Tidak diketahui') AS klaster,
                TRIM(split_part(opd, ' - ', 1)) AS opd_induk,
                safe_to_date(tmt_bup) AS tanggal_bup
            FROM pns
            WHERE opd IS NOT NULL
              AND NULLIF(TRIM(nama_jabatan), '') IS NOT NULL
        ),

        -- rincian per OPD induk untuk tiap jabatan, dipakai mencari OPD yang
        -- paling banyak kehilangan pemangku (penting untuk jabatan yang ada di
        -- banyak OPD, mis. Kepala Bidang / Kepala UPT)
        per_opd AS (
            SELECT
                kunci,
                opd_induk,
                COUNT(*) AS total_opd,
                COUNT(*) FILTER (
                    WHERE tanggal_bup IS NOT NULL
                      AND EXTRACT(YEAR FROM tanggal_bup)
                          BETWEEN :tahun_awal AND :tahun_akhir
                ) AS pensiun_opd
            FROM pns_jabatan
            GROUP BY kunci, opd_induk
        ),

        opd_teratas AS (
            SELECT DISTINCT ON (kunci)
                kunci,
                opd_induk AS opd_terbanyak,
                pensiun_opd AS opd_terbanyak_pensiun,
                total_opd AS opd_terbanyak_total,
                -- jumlah OPD yang punya jabatan ini (dihitung sebelum DISTINCT ON)
                COUNT(*) OVER (PARTITION BY kunci) AS jumlah_opd
            FROM per_opd
            ORDER BY kunci, pensiun_opd DESC, total_opd DESC, opd_induk
        ),

        per_jabatan AS (
            SELECT
                kunci,
                -- tampilkan penulisan yang paling sering dipakai
                MODE() WITHIN GROUP (ORDER BY jabatan) AS jabatan,
                MODE() WITHIN GROUP (ORDER BY klaster) AS klaster,
                COUNT(*) AS total,
                COUNT(*) FILTER (
                    WHERE tanggal_bup IS NOT NULL
                      AND EXTRACT(YEAR FROM tanggal_bup)
                          BETWEEN :tahun_awal AND :tahun_akhir
                ) AS pensiun
            FROM pns_jabatan
            GROUP BY kunci
        ),

        berpensiun AS (
            SELECT
                pj.jabatan,
                pj.klaster,
                pj.total,
                pj.pensiun,
                ot.opd_terbanyak,
                ot.opd_terbanyak_pensiun,
                ot.opd_terbanyak_total,
                ot.jumlah_opd,
                -- total seluruh PNS yang pensiun (semua jabatan, termasuk yang
                -- terkena batas minimal pemangku). Dihitung di CTE ini, sebelum
                -- filter dan LIMIT di query akhir, sehingga angkanya tetap
                -- total sebenarnya.
                SUM(pj.pensiun) OVER () AS total_pensiun
            FROM per_jabatan pj
            LEFT JOIN opd_teratas ot ON ot.kunci = pj.kunci
            WHERE pj.pensiun > 0
        )

        SELECT
            jabatan, klaster, total, pensiun,
            opd_terbanyak, opd_terbanyak_pensiun, opd_terbanyak_total, jumlah_opd,
            total_pensiun
        FROM berpensiun
        WHERE total >= :min_pemangku
        ORDER BY __ORDER_BY__
        LIMIT :limit
    """.replace("__ORDER_BY__", order_by))

    rows = db.execute(
        query,
        {
            "tahun_awal": PENSIUN_TAHUN_AWAL,
            "tahun_akhir": PENSIUN_TAHUN_AKHIR,
            "min_pemangku": syarat_min,
            "limit": limit,
        },
    ).mappings().all()

    items = [
        {
            "jabatan": row["jabatan"],
            "klaster": row["klaster"],
            "total": int(row["total"]),
            "pensiun": int(row["pensiun"]),
            "pct": (
                round(row["pensiun"] * 100.0 / row["total"], 1)
                if row["total"]
                else 0.0
            ),
            # OPD induk dengan pensiun terbanyak untuk jabatan ini, jumlah OPD
            # yang punya jabatan ini, dan angka OPD tersebut (pensiun dari total
            # pemangku di OPD itu).
            "jumlah_opd": int(row["jumlah_opd"] or 0),
            "opd_terbanyak": row["opd_terbanyak"],
            "opd_terbanyak_pensiun": int(row["opd_terbanyak_pensiun"] or 0),
            "opd_terbanyak_total": int(row["opd_terbanyak_total"] or 0),
        }
        for row in rows
    ]

    return {
        "tahun_awal": PENSIUN_TAHUN_AWAL,
        "tahun_akhir": PENSIUN_TAHUN_AKHIR,
        "urut": urut,
        "min_pemangku": syarat_min,
        "total_pensiun": int(rows[0]["total_pensiun"]) if rows else 0,
        "top_pensiun": sum(i["pensiun"] for i in items),
        "items": items,
    }


# ============================================================
# 6. TOP 10 OPD
# ============================================================


@router.get("/api/dashboard/top-opd")
def dashboard_top_opd(db: Session = Depends(get_db)):

    query = text(r"""
        WITH semua_asn AS (

            SELECT
                TRIM(opd) AS opd
            FROM pns
            WHERE opd IS NOT NULL

            UNION ALL

            SELECT
                TRIM(opd) AS opd
            FROM pppk_full
            WHERE opd IS NOT NULL

            UNION ALL

            SELECT
                TRIM(opd) AS opd
            FROM pppk_pw
            WHERE opd IS NOT NULL
        )

        SELECT
            opd,
            COUNT(*) AS total
        FROM semua_asn
        WHERE opd <> ''
        GROUP BY opd
        ORDER BY total DESC
        LIMIT 10
    """)

    rows = db.execute(query).mappings().all()

    return [
        {
            "opd": row["opd"],
            "total": row["total"],
        }
        for row in rows
    ]


# ============================================================
# 7. RISIKO ESELON
# ============================================================


@router.get("/api/dashboard/eselon-risk")
def dashboard_eselon_risk(db: Session = Depends(get_db)):

    query = text(r"""
        WITH semua_asn AS (

            SELECT
                eselon,
                safe_to_date(tmt_bup) AS tanggal_bup
            FROM pns
            WHERE eselon IS NOT NULL
              AND tmt_bup IS NOT NULL
        )

        SELECT
            eselon,
            COUNT(*) AS jumlah
        FROM semua_asn
        WHERE tanggal_bup <= (
            DATE '2026-08-31' + INTERVAL '2 years'
        )
        GROUP BY eselon
        ORDER BY jumlah DESC
    """)

    rows = db.execute(query).mappings().all()

    label_map = {
        "I": "JPT Madya",
        "II": "JPT Pratama",
        "III": "Administrator",
        "IV": "Pengawas",
    }

    # Nilai eselon di data berbentuk "IV.a", "III.b", "II.a", dst. (ada
    # sub-tingkat), sedangkan label_map hanya mengenal "I".."IV". Ambil bagian
    # sebelum titik supaya "IV.a" -> "IV" -> "Pengawas". Tanpa ini semua
    # baris jatuh ke "Lainnya" (dan ikut terbawa ke insight otomatis + AI).
    def _eselon_tingkat(nilai) -> str:
        return str(nilai).split(".")[0].strip().upper()

    return [
        {
            "eselon": f"Eselon {row['eselon']}",
            "jumlah": row["jumlah"],
            "label": label_map.get(
                _eselon_tingkat(row["eselon"]),
                "Lainnya",
            ),
        }
        for row in rows
    ]


# ============================================================
# 6b. OPD DENGAN PERSENTASE PENSIUN TERTINGGI (3 TAHUN)
# ============================================================
# Dinas Pendidikan (guru) mendominasi jumlah absolut pegawai, sehingga
# ranking jumlah tidak informatif. Endpoint ini meranking OPD induk
# berdasarkan PROPORSI pegawai yang memasuki BUP dalam 3 tahun, dengan
# batas minimal jumlah pegawai agar OPD kecil tidak mendistorsi ranking.


@router.get("/api/dashboard/opd-pensiun")
def dashboard_opd_pensiun(db: Session = Depends(get_db), min_pegawai: int = 100, limit: int = 8):

    query = text(r"""
        WITH semua_asn AS (

            SELECT
                TRIM(split_part(opd, ' - ', 1)) AS opd,
                safe_to_date(tmt_bup) AS tanggal_bup
            FROM pns
            WHERE opd IS NOT NULL

            UNION ALL

            SELECT
                TRIM(split_part(opd, ' - ', 1)) AS opd,
                safe_to_date(bup) AS tanggal_bup
            FROM pppk_full
            WHERE opd IS NOT NULL

            UNION ALL

            SELECT
                TRIM(split_part(opd, ' - ', 1)) AS opd,
                safe_to_date(tmt_bup) AS tanggal_bup
            FROM pppk_pw
            WHERE opd IS NOT NULL
        )

        SELECT
            opd,
            COUNT(*) AS total,
            COUNT(*) FILTER (
                WHERE tanggal_bup IS NOT NULL
                  AND tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '3 years'
            ) AS pensiun_3_tahun,
            ROUND(
                COUNT(*) FILTER (
                    WHERE tanggal_bup IS NOT NULL
                      AND tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '3 years'
                ) * 100.0 / NULLIF(COUNT(*), 0),
                1
            ) AS pct_pensiun
        FROM semua_asn
        WHERE opd <> ''
        GROUP BY opd
        HAVING COUNT(*) >= :min_pegawai
        ORDER BY pct_pensiun DESC, pensiun_3_tahun DESC
        LIMIT :limit
    """)

    rows = db.execute(
        query,
        {"ref_date": REFERENCE_DATE, "min_pegawai": min_pegawai, "limit": limit},
    ).mappings().all()

    return [
        {
            "opd": row["opd"],
            "total": row["total"],
            "pensiun3Tahun": row["pensiun_3_tahun"],
            "pctPensiun": float(row["pct_pensiun"] or 0),
        }
        for row in rows
    ]



# ============================================================
# 8. DATA OPD + RISIKO
# ============================================================


@router.get("/api/dashboard/opd-risk")
def dashboard_opd_risk(db: Session = Depends(get_db)):

    query = text(r"""
        WITH semua_asn AS (

            SELECT
                TRIM(opd) AS opd,
                umur::numeric AS usia,
                pendidikan
            FROM pns
            WHERE opd IS NOT NULL

            UNION ALL

            SELECT
                TRIM(opd) AS opd,
                usia::numeric AS usia,
                pendidikan
            FROM pppk_full
            WHERE opd IS NOT NULL

            UNION ALL

            SELECT
                TRIM(opd) AS opd,
                usia::numeric AS usia,
                pendidikan
            FROM pppk_pw
            WHERE opd IS NOT NULL
        )

        SELECT
            opd,
            COUNT(*) AS total,
            ROUND(AVG(usia), 1) AS rata_usia,

            ROUND(
                COUNT(*) FILTER (
                    WHERE usia > 50
                ) * 100.0 /
                NULLIF(COUNT(*), 0),
                1
            ) AS pct_tua,

            -- NOTE: asumsi nilai kolom pendidikan diawali 'S1'/'S2'/'S3'.
            -- Sesuaikan pola ini jika format datamu berbeda.
            ROUND(
                COUNT(*) FILTER (
                    WHERE pendidikan ~* '^S[1-3]'
                ) * 100.0 /
                NULLIF(COUNT(*), 0),
                1
            ) AS pct_s1

        FROM semua_asn

        WHERE opd <> ''

        GROUP BY opd

        ORDER BY pct_tua DESC, rata_usia DESC
        LIMIT 56
    """)

    rows = db.execute(query).mappings().all()

    result = []

    for index, row in enumerate(rows):

        total = row["total"]
        rata_usia = float(row["rata_usia"] or 0)
        pct_tua = float(row["pct_tua"] or 0)
        pct_s1 = float(row["pct_s1"] or 0)

        # Skor risiko sederhana berbasis usia.
        # 70% proporsi usia >50 + 30% usia rata-rata.
        skor = (pct_tua * 0.7) + ((rata_usia / 60) * 100 * 0.3)

        skor = min(round(skor, 1), 100)

        if skor >= 60:
            kategori = "Tinggi"
        elif skor >= 40:
            kategori = "Sedang"
        else:
            kategori = "Rendah"

        result.append(
            {
                "id": index + 1,
                "nama": row["opd"],
                "total": total,
                "rataUsia": rata_usia,
                "pctTua": pct_tua,
                "pctS1": pct_s1,
                "skor": skor,
                "kategori": kategori,
                "detail": (
                    f"Rata-rata usia {rata_usia} tahun, "
                    f"dengan {pct_tua}% pegawai berusia di atas 50 tahun."
                ),
            }
        )

    return result


# ============================================================
# 9. DATA PEGAWAI
# ============================================================


@router.get("/api/pegawai")
def get_pegawai(
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
):

    # Batasi supaya API tidak mengirim puluhan ribu row sekaligus.
    limit = min(max(limit, 1), 1000)
    offset = max(offset, 0)

    query = text(r"""
        SELECT
            id,
            'PNS' AS status_kepegawaian,
            jenis_kelamin,
            umur,
            umur_detail,
            tmt_bup,
            pendidikan,
            klaster,
            pangkat,
            gol,
            jenis_jabatan,
            eselon,
            nama_jabatan,
            opd,
            masa_kerja
        FROM pns

        UNION ALL

        SELECT
            id,
            'PPPK' AS status_kepegawaian,
            jenis_kelamin,
            usia AS umur,
            umur AS umur_detail,
            bup AS tmt_bup,
            pendidikan,
            klaster,
            NULL AS pangkat,
            gol,
            jenis_jabatan,
            NULL AS eselon,
            jabatan AS nama_jabatan,
            opd,
            NULL AS masa_kerja
        FROM pppk_full

        UNION ALL

        SELECT
            id,
            'PPPK PW' AS status_kepegawaian,
            jenis_kelamin,
            usia AS umur,
            umur AS umur_detail,
            tmt_bup,
            pendidikan,
            klaster,
            NULL AS pangkat,
            NULL AS gol,
            jenis_jabatan,
            NULL AS eselon,
            nama_jabatan,
            opd,
            NULL AS masa_kerja
        FROM pppk_pw

        ORDER BY id

        LIMIT :limit
        OFFSET :offset
    """)

    rows = (
        db.execute(
            query,
            {
                "limit": limit,
                "offset": offset,
            },
        )
        .mappings()
        .all()
    )

    return [dict(row) for row in rows]


# ============================================================
# 10. DATA DASHBOARD SEKALIGUS
# ============================================================


@router.get("/api/dashboard")
def dashboard_all(db: Session = Depends(get_db)):

    return {
        "summary": dashboard_summary(db),
        "status": dashboard_status(db),
        "generasi": dashboard_generasi(db),
        "generasi_by_status": dashboard_generasi_by_status(db),
        "pensiun": dashboard_pensiun(db),
        "pensiun_bup": dashboard_pensiun_bup(status=None, db=db),
        "top_opd": dashboard_top_opd(db),
        "opd_pensiun": dashboard_opd_pensiun(db),
        "klaster": dashboard_klaster(db),  # legacy, lihat catatan 5c
        "jabatan_pensiun": dashboard_jabatan_pensiun(db),
        "eselon_risk": dashboard_eselon_risk(db),
        "opd_risk": dashboard_opd_risk(db),
    }
