"""
opd_service.py
Logic untuk fitur "Perbandingan Antar OPD" SIAP-ASN.
Dipanggil dari app/routers/opd.py sebagai: compute_perbandingan_opd(db: Session)

=====================================================================
RUMUS SKOR (versi sederhana, semua angka bisa dijelaskan)
=====================================================================
Fitur ini = tahap PRA-PEMROSESAN untuk Simulated Annealing: menghitung
KERAWANAN tiap OPD (r_i) yang dipakai sebagai bobot di formasi_service.py.

4 indikator, semuanya berupa PERSEN MENTAH (tanpa pengali):
  1. Pensiun 1 tahun    = % pegawai dengan tanggal BUP <= 12 bulan dari tanggal acuan
  2. Pensiun 5 tahun    = % pegawai dengan tanggal BUP <= 60 bulan
  3. Struktural pensiun = % pejabat struktural dengan tanggal BUP <= 12 bulan
                          (OPD tanpa pejabat struktural = 0%)
  4. Ketimpangan generasi = sum |komposisi aktual - ideal| / 2
                          (= % pegawai yang harus "bergeser generasi" agar
                          sesuai komposisi ideal mentor BKD: BabyBoom 5%,
                          GenX 10%, Milenial 50%, GenZ 35%)

  KERAWANAN        = rata-rata 4 indikator (bobot sama)
  SKOR KETAHANAN   = 100 - KERAWANAN          (tinggi = aman)

Kenapa dijumlah langsung: keempatnya satuannya sama (persen pegawai yang
terdampak), jadi indikator yang angkanya besar memang berpengaruh besar.
Pensiun 5 tahun sudah memuat pensiun 1 tahun (jangka dekat sengaja lebih
berat). Bobot sama = asumsi netral, belum divalidasi pakar BKD.

KELOMPOK berdasarkan POSISI antar OPD (bukan ambang angka): sepertiga OPD
dengan skor terendah = Kelompok Bawah (kode "Kritis"), sepertiga tengah =
Kelompok Tengah ("Waspada"), sepertiga teratas = Kelompok Atas ("Aman").
Hanya untuk memudahkan membaca peringkat, bukan standar resmi, dan tidak
memengaruhi hasil alokasi di simulator.

KETERBATASAN (sebut sendiri di sidang):
- OPD kecil: persen mudah melonjak (1 dari 2 pejabat = 50%), makanya
  frontend menampilkan "x dari y".
- Tanggal acuan = REFERENCE_DATE; pegawai yang BUP-nya sudah lewat sebelum
  tanggal acuan tidak ikut terhitung (sama seperti versi sebelumnya).
- Sektor Pendidikan/Kesehatan ditentukan dari KATA KUNCI nama OPD
  (sektor_opd()), harus dicek manual ke 56 OPD.

=====================================================================
TEMUAN PENTING (jangan hapus catatan ini tanpa validasi ulang ke data)
=====================================================================
Kolom `opd` di 3 tabel ISI-NYA BUKAN nama OPD induk (56 dinas/badan Jatim),
tapi PATH LENGKAP unit kerja sampai level Seksi/UPT/Sub Bagian. Fix:
grouping pakai UPPER(TRIM(SPLIT_PART(opd, ' - ', 1))).

Asumsi jenis_jabatan = "Struktural"/"Fungsional"/"Pelaksana" SUDAH
DIVALIDASI ke data asli. PPPK TIDAK PERNAH punya jenis_jabatan='Struktural'
(PPPK di Pemprov Jatim belum bisa menduduki jabatan struktural).
"""

import re
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

REFERENCE_DATE = date(2026, 8, 31)

# Komposisi generasi ideal menurut mentor BKD (dalam persen, total 100)
IDEAL_GENERASI = {
    "baby_boom": 5,
    "gen_x": 10,
    "milenial": 50,
    "gen_z": 35,
}

# Sektor prioritas (masukan mentor): Pendidikan dan Kesehatan = layanan dasar.
# Ditentukan dari kata kunci di nama OPD induk (sudah UPPERCASE, lihat SPLIT_PART
# di query). CEK MANUAL ke 56 OPD: kalau ada OPD yang salah masuk/ketinggalan,
# ubah pola di sini saja.
_POLA_PENDIDIKAN = re.compile(r"PENDIDIKAN")
_POLA_KESEHATAN = re.compile(r"KESEHATAN|RUMAH SAKIT|^RS(UD|J|U)?\b")


def sektor_opd(nama: str) -> str:
    """Return 'Pendidikan', 'Kesehatan', atau 'Lainnya'."""
    n = (nama or "").upper().strip()
    if _POLA_PENDIDIKAN.search(n):
        return "Pendidikan"
    if _POLA_KESEHATAN.search(n):
        return "Kesehatan"
    return "Lainnya"


def is_sektor_prioritas(nama: str) -> bool:
    return sektor_opd(nama) != "Lainnya"


def _kategori(skor: float) -> str:
    """DEPRECATED: ambang angka lama (60/75). Tidak dipakai lagi oleh Perbandingan
    OPD (sekarang berbasis posisi, lihat _kategori_posisi). Dibiarkan hanya supaya
    import di modul lain tidak error."""
    if skor < 60:
        return "Kritis"
    if skor < 75:
        return "Waspada"
    return "Aman"


def _kategori_posisi(nilai: list[float]) -> list[str]:
    """Kategori berdasarkan posisi antar OPD (skor tinggi = aman).
    Pakai peringkat persentil dengan nilai kembar dihitung setengah, supaya OPD
    dengan skor sama (mis. banyak OPD skor 100) selalu masuk kategori yang sama.
    p < 1/3 = Kritis, p < 2/3 = Waspada, selebihnya Aman."""
    n = len(nilai)
    hasil = []
    for v in nilai:
        lebih_kecil = sum(1 for x in nilai if x < v)
        sama = sum(1 for x in nilai if x == v)
        p = (lebih_kecil + 0.5 * sama) / n
        hasil.append("Kritis" if p < 1 / 3 else "Waspada" if p < 2 / 3 else "Aman")
    return hasil


# Query gabungan 3 sumber, di-GROUP BY opd_induk (segmen pertama sebelum
# " - "), BUKAN kolom opd mentah yang isinya path unit kerja lengkap.
_AGGREGATE_SQL_V3 = """
    WITH semua_asn AS (
        SELECT
            UPPER(TRIM(SPLIT_PART(opd, ' - ', 1))) AS opd_induk,
            umur::numeric AS usia,
            tmt_bup::date AS tanggal_bup,
            jenis_jabatan
        FROM pns
        WHERE opd IS NOT NULL

        UNION ALL

        SELECT
            UPPER(TRIM(SPLIT_PART(opd, ' - ', 1))) AS opd_induk,
            usia::numeric AS usia,
            bup::date AS tanggal_bup,
            jenis_jabatan
        FROM pppk_full
        WHERE opd IS NOT NULL

        UNION ALL

        SELECT
            UPPER(TRIM(SPLIT_PART(opd, ' - ', 1))) AS opd_induk,
            usia::numeric AS usia,
            tmt_bup::date AS tanggal_bup,
            jenis_jabatan
        FROM pppk_pw
        WHERE opd IS NOT NULL
    )

    SELECT
        s.opd_induk AS opd,
        COUNT(*) AS total_asn,
        ROUND(AVG(s.usia), 1) AS rata_usia,

        COUNT(*) FILTER (
            WHERE s.tanggal_bup IS NOT NULL
              AND s.tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '6 months'
        ) AS pensiun_0_6,

        COUNT(*) FILTER (
            WHERE s.tanggal_bup IS NOT NULL
              AND s.tanggal_bup > :ref_date + INTERVAL '6 months'
              AND s.tanggal_bup <= :ref_date + INTERVAL '12 months'
        ) AS pensiun_6_12,

        COUNT(*) FILTER (
            WHERE s.tanggal_bup IS NOT NULL
              AND s.tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '60 months'
        ) AS pensiun_0_60,

        COUNT(*) FILTER (WHERE s.jenis_jabatan = 'Struktural') AS total_struktural,
        COUNT(*) FILTER (
            WHERE s.jenis_jabatan = 'Struktural'
              AND s.tanggal_bup IS NOT NULL
              AND s.tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '12 months'
        ) AS struktural_pensiun_12bln,

        COUNT(*) FILTER (WHERE s.jenis_jabatan IN ('Fungsional', 'Pelaksana')) AS total_fungsional,
        COUNT(*) FILTER (
            WHERE s.jenis_jabatan IN ('Fungsional', 'Pelaksana')
              AND s.tanggal_bup IS NOT NULL
              AND s.tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '12 months'
        ) AS fungsional_pensiun_12bln,

        -- Breakdown generasi (sama persis klasifikasi dashboard.py Dinda)
        COUNT(*) FILTER (WHERE s.usia >= 61) AS jumlah_baby_boom,
        COUNT(*) FILTER (WHERE s.usia >= 45 AND s.usia < 61) AS jumlah_gen_x,
        COUNT(*) FILTER (WHERE s.usia >= 29 AND s.usia < 45) AS jumlah_milenial,
        COUNT(*) FILTER (WHERE s.usia < 29) AS jumlah_gen_z

    FROM semua_asn s
    WHERE s.opd_induk <> ''
    GROUP BY s.opd_induk
"""

# Jabatan berisiko per rentang waktu, JUGA di-group by opd_induk.
_JABATAN_BERISIKO_SQL = """
    WITH semua_asn AS (
        SELECT UPPER(TRIM(SPLIT_PART(opd, ' - ', 1))) AS opd_induk, tmt_bup::date AS tanggal_bup,
               jenis_jabatan, nama_jabatan AS jabatan
        FROM pns WHERE opd IS NOT NULL

        UNION ALL

        SELECT UPPER(TRIM(SPLIT_PART(opd, ' - ', 1))) AS opd_induk, bup::date AS tanggal_bup,
               jenis_jabatan, jabatan
        FROM pppk_full WHERE opd IS NOT NULL

        UNION ALL

        SELECT UPPER(TRIM(SPLIT_PART(opd, ' - ', 1))) AS opd_induk, tmt_bup::date AS tanggal_bup,
               jenis_jabatan, nama_jabatan AS jabatan
        FROM pppk_pw WHERE opd IS NOT NULL
    )
    SELECT
        opd_induk AS opd,
        jabatan,
        jenis_jabatan,
        CASE
            WHEN tanggal_bup <= :ref_date + INTERVAL '6 months' THEN '0-6'
            ELSE '6-12'
        END AS rentang,
        COUNT(*) AS jumlah
    FROM semua_asn
    WHERE tanggal_bup IS NOT NULL
      AND tanggal_bup BETWEEN :ref_date AND :ref_date + INTERVAL '12 months'
      AND opd_induk <> ''
    GROUP BY opd_induk, jabatan, jenis_jabatan, rentang
    ORDER BY opd_induk, rentang, jumlah DESC, jabatan
"""

BADGE_MAP = {
    "Struktural": "Str",
    "Fungsional": "Fun",
    "Pelaksana": "Pel",
}




def _pct(n, total):
    return round((n / total) * 100, 1) if total else 0.0


def _total_generasi(row, total: int) -> int:
    """Penyebut persen generasi = pegawai yang usianya terisi. Pegawai tanpa data usia
    tidak masuk generasi mana pun, jadi kalau penyebutnya total_asn, komposisi tidak
    pernah mencapai 100% dan ketimpangan ikut membesar tanpa sebab."""
    return (
        (row["jumlah_baby_boom"] or 0)
        + (row["jumlah_gen_x"] or 0)
        + (row["jumlah_milenial"] or 0)
        + (row["jumlah_gen_z"] or 0)
    ) or total


def _ketimpangan_generasi(row, total: int) -> float:
    """Selisih komposisi generasi aktual dari ideal mentor BKD, dalam persen pegawai.
    sum |aktual - ideal| dibagi 2, karena kelebihan di satu generasi selalu sama
    dengan kekurangan di generasi lain (selisih dihitung 2 arah). Rentang 0-100."""
    if not total:
        return 0.0
    total = _total_generasi(row, total)
    actual = {
        "baby_boom": _pct(row["jumlah_baby_boom"], total),
        "gen_x": _pct(row["jumlah_gen_x"], total),
        "milenial": _pct(row["jumlah_milenial"], total),
        "gen_z": _pct(row["jumlah_gen_z"], total),
    }
    return round(sum(abs(actual[k] - IDEAL_GENERASI[k]) for k in IDEAL_GENERASI) / 2, 1)


def _hitung_sub_skor(db: Session) -> list[dict]:
    """Hitung 4 indikator mentah + kerawanan + skor per OPD."""
    rows = db.execute(text(_AGGREGATE_SQL_V3), {"ref_date": REFERENCE_DATE}).mappings().all()

    hasil = []
    for row in rows:
        total = row["total_asn"] or 0
        pensiun_12 = (row["pensiun_0_6"] or 0) + (row["pensiun_6_12"] or 0)
        pensiun_60 = row["pensiun_0_60"] or 0

        struk_total = row["total_struktural"] or 0
        struk_pensiun = row["struktural_pensiun_12bln"] or 0
        fung_total = row["total_fungsional"] or 0
        fung_pensiun = row["fungsional_pensiun_12bln"] or 0

        ind_1th = _pct(pensiun_12, total)
        ind_5th = _pct(pensiun_60, total)
        ind_struk = _pct(struk_pensiun, struk_total) if struk_total else 0.0
        ind_gen = _ketimpangan_generasi(row, total)
        total_gen = _total_generasi(row, total)

        kerawanan = round((ind_1th + ind_5th + ind_struk + ind_gen) / 4, 1)

        hasil.append({
            "opd": row["opd"],
            "total_asn": total,
            "rata_usia": float(row["rata_usia"] or 0),
            "pensiun_0_6": row["pensiun_0_6"] or 0,
            "pensiun_6_12": row["pensiun_6_12"] or 0,
            "pensiun_12_bulan": pensiun_12,

            "indikator": {
                "pensiun_1th": ind_1th,
                "pensiun_5th": ind_5th,
                "struktural": ind_struk,
                "generasi": ind_gen,
            },
            "detail_skor": {
                "pensiun_1th_n": pensiun_12,
                "pensiun_5th_n": pensiun_60,
                "struktural_total": struk_total,
                "struktural_pensiun": struk_pensiun,
                "fungsional_total": fung_total,
                "fungsional_pensiun": fung_pensiun,
            },
            "kerawanan": kerawanan,
            "skor": round(100 - kerawanan, 1),

            # Skor per jenis jabatan (tanpa pengali): 100 - % yang pensiun <= 12 bulan
            "skor_struktural": round(100 - ind_struk, 1),
            "skor_fungsional": round(100 - _pct(fung_pensiun, fung_total), 1) if fung_total else 100.0,
            "jumlah_struktural_kosong_12bln": struk_pensiun,

            "komposisi_generasi": {
                "baby_boom": _pct(row["jumlah_baby_boom"], total_gen),
                "gen_x": _pct(row["jumlah_gen_x"], total_gen),
                "milenial": _pct(row["jumlah_milenial"], total_gen),
                "gen_z": _pct(row["jumlah_gen_z"], total_gen),
            },
        })

    return hasil


def compute_perbandingan_opd(db: Session) -> list[dict]:
    sub_skor = _hitung_sub_skor(db)

    jabatan_rows = db.execute(text(_JABATAN_BERISIKO_SQL), {"ref_date": REFERENCE_DATE}).mappings().all()
    jabatan_by_opd: dict[str, dict[str, list]] = {}
    for jr in jabatan_rows:
        jabatan_by_opd.setdefault(jr["opd"], {"0-6": [], "6-12": []})
        jabatan_by_opd[jr["opd"]][jr["rentang"]].append({
            "badge": BADGE_MAP.get(jr["jenis_jabatan"], "Lainnya"),
            "nama": jr["jabatan"] or "(tanpa nama jabatan)",
            "jumlah": jr["jumlah"],
        })

    # Kategori = posisi antar OPD (sepertiga terendah = Kritis, dst.)
    kat_komposit = _kategori_posisi([s["skor"] for s in sub_skor])
    kat_struk = _kategori_posisi([s["skor_struktural"] for s in sub_skor])
    kat_fung = _kategori_posisi([s["skor_fungsional"] for s in sub_skor])

    result = []
    for s, kk, ks, kf in zip(sub_skor, kat_komposit, kat_struk, kat_fung):
        opd_name = s["opd"]
        result.append({
            "nama": opd_name,
            "total_asn": s["total_asn"],
            "rata_usia": s["rata_usia"],
            "pensiun_0_6": s["pensiun_0_6"],
            "pensiun_6_12": s["pensiun_6_12"],
            "pensiun_12_bulan": s["pensiun_12_bulan"],
            "pensiun_12_bulan_pct": _pct(s["pensiun_12_bulan"], s["total_asn"]),

            "skor_komposit": s["skor"],      # Skor Ketahanan = 100 - kerawanan
            "kerawanan": s["kerawanan"],     # r_i (x100) untuk Simulated Annealing
            "kategori": kk,

            "sektor": sektor_opd(opd_name),
            "sektor_prioritas": is_sektor_prioritas(opd_name),

            "skor_struktural": s["skor_struktural"],
            "kategori_struktural": ks,
            "jumlah_struktural_kosong_12bln": s["jumlah_struktural_kosong_12bln"],

            "skor_fungsional": s["skor_fungsional"],
            "kategori_fungsional": kf,

            # OPD "perlu perhatian" = sepertiga OPD dengan skor terendah
            "perlu_perhatian": kk == "Kritis",

            "indikator": s["indikator"],
            "detail_skor": s["detail_skor"],
            "komposisi_generasi": s["komposisi_generasi"],

            "jabatan_berisiko": jabatan_by_opd.get(opd_name, {"0-6": [], "6-12": []}),
            "tanggal_acuan": REFERENCE_DATE.isoformat(),
        })

    # Tie-break nama supaya urutan dan id stabil antar pemanggilan (urutan baris SQL
    # tidak dijamin), jadi cache insight per OPD tidak ikut berubah tanpa sebab.
    result.sort(key=lambda r: (r["skor_komposit"], r["nama"]))
    for i, r in enumerate(result):
        r["id"] = i + 1

    return result