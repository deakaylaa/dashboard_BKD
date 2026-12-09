from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db

router = APIRouter()


def _build_context(db: Session, opd_id: int) -> dict | None:
    from app.services.opd_service import compute_perbandingan_opd

    for row in compute_perbandingan_opd(db):
        if row["id"] == opd_id:
            return row
    return None


DASAR_PENSIUN = (
    "PP Nomor 11 Tahun 2017 sebagaimana telah diubah dengan PP Nomor 17 Tahun 2020 "
    "(ketentuan Batas Usia Pensiun dan penetapan pensiun); "
    "Peraturan BKN Nomor 2 Tahun 2019 (masa persiapan pensiun)"
)
DASAR_STRUKTURAL = (
    "UU Nomor 20 Tahun 2023 tentang Aparatur Sipil Negara; "
    "Surat Edaran Kepala BKN Nomor 1/SE/I/2021 (pelaksana harian dan pelaksana tugas); "
    "Permen PANRB Nomor 15 Tahun 2019 (khusus pengisian Jabatan Pimpinan Tinggi)"
)
DASAR_FUNGSIONAL = (
    "PP Nomor 11 Tahun 2017 sebagaimana telah diubah dengan PP Nomor 17 Tahun 2020 "
    "(manajemen PNS); "
    "PP Nomor 49 Tahun 2018 (manajemen PPPK); "
    "Permen PANRB Nomor 18 Tahun 2026 (pengadaan Pegawai ASN)"
)

CATATAN_REGULASI = (
    "Rekomendasi ini disusun dengan mengacu pada peraturan yang berlaku "
    "per 8 Desember 2026."
)

_URUTAN_PRIORITAS = {"segera": 0, "siapkan": 1, "pantau": 2}


def _fmt_int(n: int | float) -> str:
    """12345 -> '12.345' (format Indonesia, sama dengan fmt() di frontend)."""
    return f"{int(n):,}".replace(",", ".")


def _fmt_des(n: int | float) -> str:
    """5.7 -> '5,7' (satu desimal, koma desimal)."""
    return f"{float(n):.1f}".replace(".", ",")


def _jumlah_jabatan(row: dict, rentang: str, badges: tuple[str, ...]) -> int:
    daftar = (row.get("jabatan_berisiko") or {}).get(rentang) or []
    return sum(j["jumlah"] for j in daftar if j.get("badge") in badges)


def susun_rekomendasi(row: dict) -> list[dict]:
    """Rekomendasi tindakan untuk satu OPD dari baris compute_perbandingan_opd().

    Mengembalikan list {"prioritas": segera|siapkan|pantau, "teks", "dasar"},
    sudah terurut dari yang paling mendesak.
    """
    hasil: list[dict] = []

    
    # 1. Jabatan struktural yang pemangkunya akan pensiun
    str_06 = _jumlah_jabatan(row, "0-6", ("Str",))
    str_612 = _jumlah_jabatan(row, "6-12", ("Str",))
    if str_06 + str_612 > 0:
        rincian = ", ".join(
            x
            for x in (
                f"{str_06} pejabat dalam ≤6 bulan" if str_06 > 0 else "",
                f"{str_612} pejabat dalam 6–12 bulan" if str_612 > 0 else "",
            )
            if x
        )
        hasil.append(
            {
                "prioritas": "segera" if str_06 > 0 else "siapkan",
                "teks": (
                    "Terdapat jabatan struktural yang pejabatnya akan memasuki Batas Usia "
                    f"Pensiun ({rincian}). Siapkan pengisian pejabat definitif, atau "
                    "penunjukan Plt jika jabatan sempat kosong."
                ),
                "dasar": DASAR_STRUKTURAL,
            }
        )

    # 2. Pegawai yang akan pensiun
    pensiun_06 = row.get("pensiun_0_6", 0) or 0
    pensiun_612 = row.get("pensiun_6_12", 0) or 0
    if pensiun_06 > 0:
        hasil.append(
            {
                "prioritas": "segera",
                "teks": (
                    f"Terdapat {_fmt_int(pensiun_06)} pegawai yang akan memasuki Batas Usia "
                    "Pensiun dalam 6 bulan ke depan. Untuk pegawai PNS, segera persiapkan "
                    "pengajuan pensiun dan pantau kemungkinan pengajuan masa persiapan pensiun. "
                    "Hal ini perlu diperhatikan karena jabatan dapat kosong sebelum tanggal "
                    "Batas Usia Pensiun."
                ),
                "dasar": DASAR_PENSIUN,
            }
        )
    elif pensiun_612 > 0:
        hasil.append(
            {
                "prioritas": "siapkan",
                "teks": (
                    f"Terdapat {_fmt_int(pensiun_612)} pegawai yang diperkirakan memasuki "
                    "Batas Usia Pensiun dalam 6–12 bulan ke depan. Untuk pegawai PNS, mulai "
                    "persiapkan dokumen pengajuan pensiun dan identifikasi kebutuhan penggantinya."
                ),
                "dasar": DASAR_PENSIUN,
            }
        )

    # 3. Pengganti jabatan fungsional / pelaksana
    fungsional = _jumlah_jabatan(row, "0-6", ("Fun", "Pel")) + _jumlah_jabatan(
        row, "6-12", ("Fun", "Pel")
    )
    if fungsional > 0:
        hasil.append(
            {
                "prioritas": "siapkan",
                "teks": (
                    f"Terdapat {_fmt_int(fungsional)} pegawai pada jabatan fungsional dan "
                    "pelaksana yang akan memasuki Batas Usia Pensiun dalam 12 bulan ke depan. "
                    "OPD perlu mengidentifikasi kebutuhan pengganti dan menyesuaikan usulan "
                    "pengadaan pegawai dengan jenis jabatan serta formasi yang tersedia, "
                    "baik melalui PNS maupun PPPK sesuai ketentuan yang berlaku."
                ),

                "dasar": DASAR_FUNGSIONAL,
            }
        )

    if not hasil:
        hasil.append(
            {
                "prioritas": "pantau",
                "teks": (
                    "Belum terdapat jabatan atau pegawai yang memerlukan tindak lanjut khusus "
                    "dalam 12 bulan ke depan. Kondisi ini tetap perlu dipantau dan dievaluasi "
                    "setiap kali data kepegawaian diperbarui."
                ),
                "dasar": "Data tanggal BUP: tidak ada pensiun dalam 12 bulan ke depan",
            }
        )

    # 4. Proyeksi 5 tahun: informasi perencanaan, ditampilkan untuk semua OPD (tanpa ambang)
    pensiun_5th = (row.get("indikator") or {}).get("pensiun_5th", 0) or 0
    if pensiun_5th > 0:
        hasil.append(
            {
                "prioritas": "pantau",
                "teks": (
                    f"Sebanyak {_fmt_des(pensiun_5th)}% pegawai diperkirakan memasuki "
                    "Batas Usia Pensiun dalam 5 tahun ke depan. Proyeksi ini perlu menjadi "
                    "pertimbangan dalam menyusun perencanaan kebutuhan pegawai dan jabatan "
                    "pada tahun berikutnya."
                ),
                "dasar": (
                    "Data tanggal BUP; PP 11/2017 jo. PP 17/2020 "
                    "(kebutuhan disusun untuk 5 tahun, dirinci per tahun)"
                ),
            }
        )

    return sorted(hasil, key=lambda r: _URUTAN_PRIORITAS[r["prioritas"]])


@router.get("/api/insights/opd/{opd_id}/rekomendasi")
def opd_rekomendasi_aturan(opd_id: int, db: Session = Depends(get_db)):
    """Rekomendasi berbasis aturan (bukan AI) untuk detail satu OPD, kedua tab."""
    context = _build_context(db, opd_id)
    if context is None:
        raise HTTPException(
            status_code=404, detail=f"OPD dengan id {opd_id} tidak ditemukan"
        )
    return {
        "opd_id": opd_id,
        "nama": context["nama"],
        "rekomendasi": susun_rekomendasi(context),
        "catatan_regulasi": CATATAN_REGULASI,
    }