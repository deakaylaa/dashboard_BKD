"""
formasi_service.py
Logic "Simulator Alokasi Formasi" SIAP-ASN.

=====================================================================
MODEL OPTIMASI
=====================================================================
Notasi
  k_i : kekurangan pegawai (ABK) OPD ke-i
  r_i : kerawanan OPD ke-i, skala 0-1 (dari Perbandingan OPD, = kerawanan/100)
  K   : kuota formasi
  S   : himpunan OPD sektor prioritas (Pendidikan + Kesehatan)
  a_i : formasi untuk OPD ke-i  (yang dicari, bilangan bulat)

Tujuan (maksimalkan)
  F(a) = sum_i  r_i * k_i * sqrt(a_i / k_i)  =  sum_i  r_i * sqrt(k_i) * sqrt(a_i)
  Manfaat OPD = kerawanan x kebutuhan x akar(porsi kebutuhan yang terpenuhi).
  Akar dipakai supaya formasi pertama di sebuah OPD lebih bernilai daripada
  formasi ke-sekian (diminishing returns) sehingga alokasi menyebar.
  INI ASUMSI MODEL, bukan fakta; sebut sebagai asumsi.

Batas (hard constraint)
  (1) sum_i a_i = min(K, sum_i k_i)         seluruh kuota terpakai
  (2) 0 <= a_i <= k_i                       tidak melebihi kekurangan OPD
  (3) sum_{i in S} a_i >= m                 minimal m formasi ke Pendidikan + Kesehatan
      m = porsi kebutuhan S x jumlah formasi
        = (sum_S k_i / sum k_i) x min(K, sum k_i)  (dibulatkan ke atas)
      Artinya: dua sektor ini tidak boleh dapat lebih sedikit daripada
      porsi kebutuhannya. Ini ATURAN KEBIJAKAN, bukan pengali bobot (polanya sama
      dengan kuota minimum 20% golongan I+II+KIPK pada Proyek Akhir UKT).

=====================================================================
ATURAN PERBANDINGAN (sama untuk SA, ACO, dan GA)
=====================================================================
Mengikuti protokol uji di Barakbah dkk., "Reinforced Optimization", JACIII
Vol.30 No.3, 2026: batas waktu sama, 10 kali jalan independen, hasil dirata-rata.
  1. Data, fungsi tujuan, dan batas (1)-(3) sama.
  2. Tiap jalan mendapat BATAS_WAKTU_DETIK yang sama, termasuk waktu inisialisasi.
     Hasil yang baru jadi setelah batas waktu tidak dihitung (_Pencatat).
  3. JUMLAH_JALAN kali; jalan ke-r memakai benih acak yang sama (SEED_ACAK + r).
     Di "Bandingkan Semua" giliran jalan diselang-seling (SA, ACO, GA, SA, ...)
     supaya naik-turunnya kecepatan komputer terbagi rata.
  4. Pencarian ketiganya kasar di awal dan halus di akhir, mengikuti waktu
     (SA: jarak pindah; GA: besar mutasi; ACO: ukuran blok).
  5. Pemenang = rata-rata fitness tertinggi. Selisih <= SELISIH_SERI_PERSEN
     dianggap seri, lalu dipilih yang lebih cepat mencapai hasilnya.
Ukuran koloni/populasi mengikuti eksperimen jurnal itu: ACO 10 semut, GA 10 individu.
Karena dibatasi waktu, angka bisa sedikit berbeda antar komputer atau antar run.

=====================================================================
TIGA METODE
=====================================================================
SA: Simulated Annealing.
  1. Mulai dari alokasi acak yang memenuhi semua batas.
  2. Usulan: pindahkan j formasi dari OPD p ke OPD q. Ditolak kalau
     melanggar batas (2) atau (3).
  3. Delta = F(baru) - F(lama). Delta >= 0: terima. Delta < 0: terima
     dengan peluang exp(Delta / T).
  4. Suhu turun bertingkat, T <- alpha * T, dari T0 sampai T0/1000. Waktu
     dibagi rata ke semua tingkat suhu.
  5. Solusi terbaik yang pernah ditemukan dikembalikan.
  Parameter: T0 dikalibrasi dari data supaya sekitar 80% usulan buruk
  diterima di awal: T0 = rata-rata |Delta buruk| / (-ln 0,8). alpha = 0,95.

ACO: Ant Colony Optimization.
  1. Sekelompok semut membangun solusi sendiri-sendiri, per blok formasi.
  2. Peluang memilih OPD i ~ tau_i^alfa * eta_i^beta.
  3. Batas (2) dan (3) dijaga SAAT membangun solusi.
  4. Feromon menguap (x (1 - rho)), lalu diperkuat oleh semut terbaik.
  5. Ulangi sampai waktu habis. Ukuran blok: target/100 -> target/600.

GA: Genetic Algorithm.
  Populasi alokasi, seleksi turnamen, crossover blend, mutasi acak, elitisme.
  Individu diperbaiki (_perbaiki) supaya selalu memenuhi batas. Ulangi sampai
  waktu habis.
"""

import logging
import math
import random
import re
import threading
import time

import numpy as np
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.opd_service import compute_perbandingan_opd

log = logging.getLogger(__name__)
KUOTA_MIN = 50

# Aturan uji: sama untuk SA, ACO, dan GA
BATAS_WAKTU_DETIK = 2.0      # jatah waktu tiap jalan (1 algoritma x 10 jalan = 20 dtk; bandingkan = 60 dtk)
JUMLAH_JALAN = 10            # jalan independen per algoritma
SELISIH_SERI_PERSEN = 0.1    # beda rata-rata fitness <= ini dianggap seri
AMBANG_CAPAI = 0.999         # "waktu capai" = saat pertama menyentuh 99,9% hasil akhir jalan itu
TITIK_KURVA = 40             # jumlah titik waktu pada grafik pencarian
SEED_ACAK = 42               # jalan ke-r memakai benih SEED_ACAK + r

# Parameter khusus algoritma
LANGKAH_ACO_AWAL = 100       # ukuran blok awal = target / 100 (kasar)
LANGKAH_ACO_AKHIR = 600      # ukuran blok akhir = target / 600 (halus)
PELUANG_AWAL_SA = 0.8        # target peluang menerima usulan buruk di suhu awal
SUHU_MIN_RASIO = 1 / 1000    # suhu akhir = T0 / 1000
USULAN_PER_CEK_SA = 200      # SA melihat jam tiap 200 usulan

# Satu pengujian pada satu waktu: dua request bersamaan akan berebut CPU dan merusak jatah waktu
_KUNCI_UJI = threading.Lock()


# ---------------------------------------------------------------------
# 1. Data
# ---------------------------------------------------------------------
def _norm(nama: str) -> str:
    """Samakan format nama OPD antar sumber (kunci pencocokan saja):
    hapus koma, rapikan spasi, UPPERCASE."""
    return re.sub(r"\s+", " ", nama.replace(",", " ")).upper().strip()


_CACHE_TTL_DETIK = 300
_cache: dict = {"waktu": 0.0, "data": None}


def _ambil_data_gabungan(db: Session) -> list[dict]:
    """Data gabungan dengan cache 5 menit (query skor paling berat dan hasilnya
    sama untuk semua request). Kalau data DB berubah, tampilan ikut berubah
    maksimal 5 menit kemudian."""
    sekarang = time.time()
    if _cache["data"] is not None and sekarang - _cache["waktu"] < _CACHE_TTL_DETIK:
        return _cache["data"]
    data = _query_data_gabungan(db)
    if data:
        _cache["data"], _cache["waktu"] = data, sekarang
    return data


def _query_data_gabungan(db: Session) -> list[dict]:
    """Kerawanan + skor ketahanan (opd_service) + kekurangan ABK (abk_per_opd).
    Field "skor_risiko" berisi SKOR KETAHANAN (tinggi = aman); nama dipertahankan
    supaya frontend tidak rusak. "kerawanan" (0-100) dipakai sebagai r_i x 100."""
    skor_list = compute_perbandingan_opd(db)
    rows = db.execute(text("SELECT opd, kekurangan FROM abk_per_opd")).mappings().all()
    abk_map = {_norm(r["opd"]): int(r["kekurangan"]) for r in rows}

    hasil, tidak_ketemu = [], []
    for s in skor_list:
        kekurangan = abk_map.get(_norm(s["nama"]))
        if kekurangan is None:
            tidak_ketemu.append(s["nama"])
            continue
        hasil.append({
            "nama": s["nama"],
            "skor_risiko": float(s["skor_komposit"]),
            "kerawanan": float(s["kerawanan"]),
            "kategori": s["kategori"],
            "sektor": s["sektor"],
            "kekurangan_abk": kekurangan,
        })
    if tidak_ketemu:
        log.warning("OPD tidak ketemu di abk_per_opd: %s", tidak_ketemu)
    return hasil


def _buat_model(data: list[dict], kuota: int) -> dict:
    """Siapkan array numpy dan batas-batas sekali saja supaya perhitungan cepat."""
    k = np.array([d["kekurangan_abk"] for d in data], dtype=float)
    # r_i dibatasi minimal 0,001 supaya OPD dengan kerawanan 0 tetap bisa kebagian
    # (tanpa ini koefisien 0 membuat kuota bisa tidak habis).
    r = np.maximum(np.array([d["kerawanan"] for d in data]) / 100, 0.001)
    kritis = np.array([d["kategori"] == "Kritis" for d in data])
    prioritas = np.array([d.get("sektor", "Lainnya") != "Lainnya" for d in data])

    target = int(min(kuota, k.sum()))
    # batas (3): minimal m formasi ke sektor prioritas = porsi kebutuhan x target
    kebutuhan_S = float(k[prioritas].sum())
    porsi_kebutuhan = kebutuhan_S / float(k.sum()) if k.sum() > 0 else 0.0
    m_min = int(math.ceil(porsi_kebutuhan * target - 1e-9))
    m_min = min(m_min, int(kebutuhan_S), target)                      # tidak mungkin > kapasitas S
    m_min = max(m_min, target - int(k[~prioritas].sum()))             # sisanya harus muat di non-S
    m_min = max(m_min, 0)

    return {"data": data, "k": k, "r": r, "koef": r * np.sqrt(k),
            "kritis": kritis, "prioritas": prioritas,
            "kuota": int(kuota), "target": target,
            "min_prioritas": m_min, "porsi_kebutuhan": porsi_kebutuhan}


def _nilai(m: dict, a: np.ndarray) -> float:
    """Fitness F(a) = sum koef_i * sqrt(a_i)."""
    return float(np.dot(m["koef"], np.sqrt(a)))


# ---------------------------------------------------------------------
# 2. Perbaikan kandidat GA/SA (hanya menjaga kelayakan)
# ---------------------------------------------------------------------
def _penuhi_minimum(m: dict, a: np.ndarray) -> np.ndarray:
    """Kalau sektor prioritas kurang dari m, geser formasi dari OPD non-prioritas
    (yang terbesar) ke OPD prioritas (yang masih punya ruang). Total tetap."""
    P, k = m["prioritas"], m["k"]
    kurang = int(math.ceil(m["min_prioritas"] - a[P].sum()))
    if kurang <= 0:
        return a
    a = a.copy()
    ambil = 0
    for i in np.argsort(-a):
        if ambil >= kurang:
            break
        if P[i] or a[i] <= 0:
            continue
        t = min(a[i], kurang - ambil)
        a[i] -= t
        ambil += t
    sisa = ambil
    for i in np.argsort(-(k - a)):
        if sisa <= 0:
            break
        if not P[i]:
            continue
        t = min(k[i] - a[i], sisa)
        a[i] += t
        sisa -= t
    return a


def _perbaiki(m: dict, mentah: np.ndarray) -> np.ndarray:
    """
    Ubah vektor mentah jadi alokasi valid:
      1. clip ke [0, kekurangan]
      2. skala naik/turun sampai total = target (tetap <= kekurangan tiap OPD)
      3. bulatkan ke bawah, sisa dibagi ke OPD dengan pecahan terbesar
      4. penuhi batas minimum sektor prioritas
    """
    k = m["k"]
    target = float(m["target"])
    a = np.clip(mentah, 0, k)
    for _ in range(40):
        total = a.sum()
        if abs(total - target) < 0.5:
            break
        if total <= 1e-9:
            a = k * (target / k.sum())
            break
        a = np.minimum(a * (target / total), k)

    bawah = np.floor(a)
    sisa = int(round(target - bawah.sum()))
    while sisa > 0:
        diberi = False
        for i in np.argsort(-(a - bawah)):
            if sisa <= 0:
                break
            if bawah[i] < k[i]:
                bawah[i] += 1
                sisa -= 1
                diberi = True
        if not diberi:
            break
    return _penuhi_minimum(m, bawah)


def _vektor_acak(m: dict, nrng=np.random) -> np.ndarray:
    proporsi = nrng.dirichlet(np.ones(len(m["k"])))
    return _perbaiki(m, proporsi * m["target"])


# ---------------------------------------------------------------------
# 3. Ukuran hasil
# ---------------------------------------------------------------------
def _porsi(m: dict, a: np.ndarray, mask_key: str) -> float:
    total = float(a.sum())
    return round(float(a[m[mask_key]].sum()) / total * 100, 1) if total > 0 else 0.0


def _memenuhi(m: dict, a: np.ndarray) -> bool:
    return bool(a[m["prioritas"]].sum() >= m["min_prioritas"] - 1e-9)


def _alokasi_merata(m: dict) -> np.ndarray:
    """Garis dasar: formasi dibagi sebanding kekurangan, tanpa kerawanan dan tanpa batas sektor."""
    k = m["k"]
    return np.minimum(k, np.round(k / k.sum() * m["target"]))


def _ukuran_langkah(awal: float, progres: float) -> float:
    """Jadwal "kasar ke halus" untuk jarak pindah SA dan besar mutasi GA."""
    return max(1.0, awal * SUHU_MIN_RASIO ** progres)


# ---------------------------------------------------------------------
# 4. Wasit: pengukur waktu dan pencatat hasil (dipakai ketiga algoritma)
# ---------------------------------------------------------------------
class _Pencatat:
    def __init__(self, batas: float):
        self.batas = float(batas)
        self.mulai = time.perf_counter()
        self.solusi = None
        self.nilai = -math.inf
        self.riwayat: list[tuple[float, float]] = []  # (detik, fitness terbaik)
        self.iterasi = 0

    def lewat(self) -> float:
        return time.perf_counter() - self.mulai

    def progres(self) -> float:
        return min(1.0, self.lewat() / self.batas)

    def habis(self) -> bool:
        return self.lewat() >= self.batas

    def catat(self, solusi: np.ndarray, nilai: float) -> None:
        """Simpan kalau lebih baik DAN masih dalam batas waktu (hasil pertama selalu disimpan)."""
        t = self.lewat()
        if nilai > self.nilai and (t <= self.batas or self.solusi is None):
            self.solusi, self.nilai = solusi.copy(), float(nilai)
            self.riwayat.append((t, float(nilai)))

    def kurva(self, titik: int) -> list[float]:
        """Fitness terbaik pada `titik` waktu yang berjarak sama."""
        hasil, i, nilai = [], 0, self.riwayat[0][1]
        for n in range(1, titik + 1):
            t = self.batas * n / titik
            while i < len(self.riwayat) and self.riwayat[i][0] <= t:
                nilai = self.riwayat[i][1]
                i += 1
            hasil.append(nilai)
        hasil[-1] = self.nilai
        return hasil

    def waktu_capai(self) -> float:
        return next(t for t, v in self.riwayat if v >= self.nilai * AMBANG_CAPAI)


# ---------------------------------------------------------------------
# 5. Tiga algoritma. Tiap fungsi = SATU kali jalan sampai waktu habis.
# ---------------------------------------------------------------------
def _satu_ga(m: dict, catat: _Pencatat, rng, nrng, populasi: int, mutasi_persen: float) -> None:
    """
    Genetic Algorithm:
    - Individu  = vektor alokasi (diperbaiki lewat _perbaiki, selalu valid)
    - Seleksi   = turnamen 2 individu
    - Crossover = blend (rata-rata tertimbang) 2 induk
    - Mutasi    = tiap OPD punya peluang `mutasi_persen`% diberi noise acak
    - Elitisme  = individu terbaik selalu lolos ke generasi berikutnya
    """
    n = len(m["k"])
    rate = mutasi_persen / 100
    sigma0 = max(1.0, m["target"] / n * 0.5)

    pop = [_vektor_acak(m, nrng) for _ in range(populasi)]
    while True:
        fit = np.array([_nilai(m, ind) for ind in pop])
        idx = int(np.argmax(fit))
        catat.catat(pop[idx], float(fit[idx]))
        if catat.habis():
            return
        catat.iterasi += 1
        sigma = _ukuran_langkah(sigma0, catat.progres())

        pilihan = []
        for _ in range(populasi):
            i, j = rng.sample(range(populasi), 2)
            pilihan.append(pop[i] if fit[i] > fit[j] else pop[j])

        pop_baru = [pop[idx].copy()]  # elitisme
        k = 0
        while len(pop_baru) < populasi and not catat.habis():
            p1, p2 = pilihan[k % populasi], pilihan[(k + 1) % populasi]
            k += 2
            alpha = rng.random()
            for anak in (alpha * p1 + (1 - alpha) * p2, alpha * p2 + (1 - alpha) * p1):
                if len(pop_baru) >= populasi:
                    break
                mask = nrng.random_sample(n) < rate
                anak = anak + mask * nrng.normal(0, sigma, size=n)
                pop_baru.append(_perbaiki(m, anak))
        pop = pop_baru


def _satu_sa(m: dict, catat: _Pencatat, rng, nrng, skala_suhu: float, alpha: float) -> dict:
    """Simulated Annealing. Return info parameter suhu."""
    n = len(m["k"])
    k, koef, P = m["k"], m["koef"], m["prioritas"]
    minP = m["min_prioritas"]
    step0 = max(1.0, m["target"] / n * 0.5)

    a = _vektor_acak(m, nrng)
    nilai = _nilai(m, a)
    terbaik, nilai_terbaik = a.copy(), nilai
    catat.catat(terbaik, nilai_terbaik)
    sumP = float(a[P].sum())

    def usulan(step: int):
        """Pilih perpindahan sejumlah formasi dari OPD i ke OPD j. None kalau melanggar batas."""
        i, j = rng.sample(range(n), 2)
        batas = min(a[i], k[j] - a[j])                    # batas (2)
        if P[i] and not P[j]:
            batas = min(batas, sumP - minP)               # batas (3)
        if batas < 1:
            return None
        jumlah = min(rng.randint(1, step), int(batas))
        d = (koef[i] * (math.sqrt(a[i] - jumlah) - math.sqrt(a[i]))
             + koef[j] * (math.sqrt(a[j] + jumlah) - math.sqrt(a[j])))
        return i, j, jumlah, d

    # Kalibrasi suhu awal: T0 supaya ~PELUANG_AWAL_SA usulan buruk diterima di awal
    buruk = []
    for _ in range(300):
        u = usulan(max(1, int(round(step0))))
        if u and u[3] < 0:
            buruk.append(-u[3])
    delta_rata = float(np.mean(buruk)) if buruk else 1e-6
    suhu0 = max(delta_rata / -math.log(PELUANG_AWAL_SA) * skala_suhu, 1e-9)
    tingkat = max(1, int(math.ceil(math.log(SUHU_MIN_RASIO) / math.log(alpha))))

    while not catat.habis():
        level = min(tingkat - 1, int(catat.progres() * tingkat))
        suhu = suhu0 * alpha ** level
        step = int(round(_ukuran_langkah(step0, level / tingkat)))
        for _ in range(USULAN_PER_CEK_SA):
            u = usulan(step)
            if not u:
                continue
            i, j, jumlah, d = u
            if d > 0 or rng.random() < math.exp(d / suhu):
                a[i] -= jumlah
                a[j] += jumlah
                nilai += d
                if P[i]:
                    sumP -= jumlah
                if P[j]:
                    sumP += jumlah
                if nilai > nilai_terbaik:
                    nilai_terbaik, terbaik = nilai, a.copy()
        catat.iterasi += USULAN_PER_CEK_SA
        catat.catat(terbaik, nilai_terbaik)

    return {
        "suhu_awal": float(suhu0),
        "suhu_akhir": float(suhu0 * SUHU_MIN_RASIO),
        "laju_pendinginan": float(alpha),
        "jumlah_iterasi": tingkat,  # banyaknya tingkat suhu
    }


# ---------------------------------------------------------------------
# ACO
# ---------------------------------------------------------------------
def _bangun_solusi_semut(m: dict, tau: np.ndarray, semut: int, blok: int,
                         alfa: float, beta: float, nrng=np.random) -> np.ndarray:
    """Semua semut membangun satu alokasi sekaligus (vektor numpy: baris = semut).
    Tiap langkah, tiap semut memilih satu OPD lalu memberinya satu blok formasi.
    Peluang memilih OPD i  ~  tau_i^alfa * eta_i^beta
      tau_i : jejak feromon OPD i (hasil belajar iterasi sebelumnya)
      eta_i : tambahan manfaat per formasi kalau OPD i diberi satu blok lagi
              = koef_i * (sqrt(a_i + blok) - sqrt(a_i)) / blok
    Batas (2) dan (3) dijaga SAAT membangun, jadi semua solusi langsung valid."""
    k, koef, P = m["k"], m["koef"], m["prioritas"]
    n, S, target, minP = len(k), semut, float(m["target"]), float(m["min_prioritas"])
    a = np.zeros((S, n))
    sisa = np.full(S, target)
    sum_p = np.zeros(S)
    baris = np.arange(S)
    tau_a = np.power(tau, alfa)

    while (sisa > 0).any():
        aktif = sisa > 0
        langkah = np.minimum(np.minimum(float(blok), k - a), sisa[:, None])     # batas (2)
        longgar = sisa - np.maximum(minP - sum_p, 0.0)                          # jatah yang boleh ke non-prioritas
        langkah = np.where(P[None, :], langkah, np.minimum(langkah, longgar[:, None]))  # batas (3)
        boleh = (langkah >= 1) & aktif[:, None]

        eta = koef * (np.sqrt(a + langkah) - np.sqrt(a)) / np.maximum(langkah, 1.0)
        eta = np.where(boleh, eta, 0.0)
        eta = eta / np.maximum(eta.max(axis=1, keepdims=True), 1e-12)           # skala 0-1 (stabil secara numerik)
        bobot = np.where(boleh, tau_a[None, :] * np.power(eta + 1e-12, beta), 0.0)

        total = bobot.sum(axis=1)
        pilih = (np.cumsum(bobot, axis=1) < (nrng.random_sample(S) * total)[:, None]).sum(axis=1)
        pilih = np.minimum(pilih, n - 1)
        tambah = np.where(aktif, langkah[baris, pilih], 0.0)

        a[baris, pilih] += tambah
        sisa -= tambah
        sum_p += np.where(P[pilih], tambah, 0.0)
    return a


def _satu_aco(m: dict, catat: _Pencatat, rng, nrng, semut: int, alfa: float, beta: float,
              rho: float) -> None:
    """Ant Colony Optimization."""
    n = len(m["k"])
    target = float(m["target"])
    tau_min, tau_max = 0.01, float(n)
    tau = np.ones(n)

    terbaik, nilai_terbaik = None, -1.0
    while not catat.habis():
        # Ukuran blok formasi mengecil mengikuti waktu: kasar di awal, halus di akhir
        langkah_t = LANGKAH_ACO_AWAL * (LANGKAH_ACO_AKHIR / LANGKAH_ACO_AWAL) ** catat.progres()
        blok = max(1, int(round(target / langkah_t)))
        koloni = _bangun_solusi_semut(m, tau, semut, blok, alfa, beta, nrng)
        fit = np.sqrt(koloni) @ m["koef"]
        idx = int(np.argmax(fit))
        if fit[idx] > nilai_terbaik:
            nilai_terbaik, terbaik = float(fit[idx]), koloni[idx].copy()
        catat.catat(terbaik, nilai_terbaik)
        catat.iterasi += 1

        # Evaporasi lalu penambahan feromon dari semut terbaik iterasi ini dan terbaik sepanjang jalan
        tau *= (1 - rho)
        for sol in (koloni[idx], terbaik):
            tau += rho * n * sol / target
        tau = np.clip(tau, tau_min, tau_max)


# ---------------------------------------------------------------------
# 6. Menjalankan uji dan menyusun hasil
# ---------------------------------------------------------------------
def _uji(pelari: dict, jumlah: int, batas: float) -> dict:
    """pelari = {nama: fungsi(catat, rng, nrng)}. Jalan ke-r tiap algoritma memakai benih
    yang sama, dan gilirannya diselang-seling. Return {nama: [(pencatat, info, detik)]}."""
    hasil: dict = {nama: [] for nama in pelari}
    with _KUNCI_UJI:
        for r in range(max(1, jumlah)):
            for nama, jalan in pelari.items():
                rng, nrng = random.Random(SEED_ACAK + r), np.random.RandomState(SEED_ACAK + r)
                catat = _Pencatat(batas)
                info = jalan(catat, rng, nrng)
                hasil[nama].append((catat, info, catat.lewat()))
    return hasil


def _bentuk_hasil(m: dict, algoritma: str, jalan: list, batas: float,
                  parameter_aco: dict | None = None) -> dict:
    """Alokasi yang ditampilkan = jalan terbaik. Perbandingan memakai statistik semua jalan."""
    fit = np.array([_nilai(m, c.solusi) for c, _, _ in jalan])
    idx = int(np.argmax(fit))
    a, info = jalan[idx][0].solusi, jalan[idx][1]
    rata_iterasi = int(round(float(np.mean([c.iterasi for c, _, _ in jalan]))))

    stat = None
    if len(jalan) > 1:
        stat = {
            "jumlah": len(jalan),
            "rata_fitness": round(float(fit.mean()), 4),
            "sd_fitness": round(float(fit.std(ddof=1)), 4),
            "terbaik_fitness": round(float(fit.max()), 4),
            "terburuk_fitness": round(float(fit.min()), 4),
            "rata_waktu_capai_detik": round(float(np.mean([c.waktu_capai() for c, _, _ in jalan])), 3),
            "rata_iterasi": rata_iterasi,
        }
    kurva = np.mean([c.kurva(TITIK_KURVA) for c, _, _ in jalan], axis=0)
    if parameter_aco:
        parameter_aco = {**parameter_aco, "jumlah_iterasi": rata_iterasi}

    daftar = []
    for i, (d, x) in enumerate(zip(m["data"], a)):
        x_int, kk = int(x), d["kekurangan_abk"]
        daftar.append({
            "id": i + 1,
            "nama": d["nama"],
            "skor_risiko": round(d["skor_risiko"], 1),
            "kategori": d["kategori"],
            "sektor": d.get("sektor", "Lainnya"),
            "kekurangan_abk": kk,
            "alokasi": x_int,
            "sisa_kekurangan": kk - x_int,
        })
    merata = _alokasi_merata(m)
    return {
        "algoritma": algoritma,
        "kuota": m["kuota"],
        "formasi_terpakai": int(a.sum()),
        "fitness": round(_nilai(m, a), 4),
        "porsi_kritis_persen": _porsi(m, a, "kritis"),
        "porsi_prioritas_persen": _porsi(m, a, "prioritas"),
        "formasi_prioritas": int(a[m["prioritas"]].sum()),
        "min_prioritas": m["min_prioritas"],
        "min_prioritas_persen": round(m["min_prioritas"] / m["target"] * 100, 1) if m["target"] else 0.0,
        "porsi_kebutuhan_prioritas_persen": round(m["porsi_kebutuhan"] * 100, 1),
        "memenuhi_minimum": _memenuhi(m, a),
        "batas_waktu_detik": float(batas),
        "waktu_eksekusi_detik": round(float(np.mean([t for _, _, t in jalan])), 2),
        "konvergen_iterasi": None,
        "kurva_konvergensi": [round(float(v), 4) for v in kurva],
        "ulangan": stat,
        "parameter_sa": info if algoritma == "sa" else None,
        "parameter_aco": parameter_aco,
        "alokasi": daftar,
        "baseline_merata": {
            "fitness": round(_nilai(m, merata), 4),
            "porsi_kritis_persen": _porsi(m, merata, "kritis"),
            "porsi_prioritas_persen": _porsi(m, merata, "prioritas"),
        },
    }


def _siapkan(db: Session, kuota: int, data: list[dict] | None) -> dict:
    if data is None:
        data = _ambil_data_gabungan(db)
    return _buat_model(data, max(KUOTA_MIN, int(kuota)))


def _pelari_sa(m: dict, suhu_awal: float = 1000, laju_pendinginan: float = 0.95):
    skala = max(suhu_awal, 1) / 1000
    return lambda c, rng, nrng: _satu_sa(m, c, rng, nrng, skala, laju_pendinginan)


def _pelari_aco(m: dict, semut: int = 10, alfa: float = 1.0, beta: float = 4.0, rho: float = 0.1):
    return lambda c, rng, nrng: _satu_aco(m, c, rng, nrng, semut, alfa, beta, rho)


def _pelari_ga(m: dict, populasi: int = 10, mutasi_persen: float = 10):
    return lambda c, rng, nrng: _satu_ga(m, c, rng, nrng, populasi, mutasi_persen)


def _info_aco(semut: int = 10, alfa: float = 1.0, beta: float = 4.0, rho: float = 0.1) -> dict:
    return {"jumlah_semut": int(semut), "alfa": float(alfa), "beta": float(beta), "rho": float(rho)}


# `iterasi` dan `generasi` tidak dipakai (berhentinya karena waktu); tetap diterima supaya
# router dan frontend lama tidak rusak.
def jalankan_ga(db: Session, kuota: int, populasi: int = 10, generasi: int = 200,
                mutasi_persen: float = 10, data: list[dict] | None = None,
                ulangan: int | None = None) -> dict:
    m, batas = _siapkan(db, kuota, data), BATAS_WAKTU_DETIK
    jalan = _uji({"ga": _pelari_ga(m, populasi, mutasi_persen)}, ulangan or JUMLAH_JALAN, batas)
    return _bentuk_hasil(m, "ga", jalan["ga"], batas)


def jalankan_sa(db: Session, kuota: int, suhu_awal: float = 1000, laju_pendinginan: float = 0.95,
                iterasi: int = 250, data: list[dict] | None = None,
                ulangan: int | None = None) -> dict:
    """suhu_awal: skala relatif; 1000 = hasil kalibrasi data, 2000 = dua kali lebih panas."""
    m, batas = _siapkan(db, kuota, data), BATAS_WAKTU_DETIK
    jalan = _uji({"sa": _pelari_sa(m, suhu_awal, laju_pendinginan)}, ulangan or JUMLAH_JALAN, batas)
    return _bentuk_hasil(m, "sa", jalan["sa"], batas)


def jalankan_aco(db: Session, kuota: int, semut: int = 10, iterasi: int = 60,
                 alfa: float = 1.0, beta: float = 4.0, rho: float = 0.1,
                 data: list[dict] | None = None, ulangan: int | None = None) -> dict:
    m, batas = _siapkan(db, kuota, data), BATAS_WAKTU_DETIK
    jalan = _uji({"aco": _pelari_aco(m, semut, alfa, beta, rho)}, ulangan or JUMLAH_JALAN, batas)
    return _bentuk_hasil(m, "aco", jalan["aco"], batas, _info_aco(semut, alfa, beta, rho))


def _tentukan_terbaik(hasil: dict) -> tuple[str, list[str]]:
    """Rata-rata fitness tertinggi; yang selisihnya <= SELISIH_SERI_PERSEN dianggap seri,
    lalu dipilih yang paling cepat mencapai hasilnya."""
    puncak = max(h["ulangan"]["rata_fitness"] for h in hasil.values())
    setara = [n for n, h in hasil.items()
              if h["ulangan"]["rata_fitness"] >= puncak * (1 - SELISIH_SERI_PERSEN / 100)]
    terbaik = min(setara, key=lambda n: hasil[n]["ulangan"]["rata_waktu_capai_detik"])
    return terbaik, setara


# ---------------------------------------------------------------------
# 7. Bandingkan & sensitivitas (data diambil SEKALI)
# ---------------------------------------------------------------------
def jalankan_bandingkan(db: Session, kuota: int) -> dict:
    m, batas = _siapkan(db, kuota, None), BATAS_WAKTU_DETIK
    jalan = _uji({"sa": _pelari_sa(m), "aco": _pelari_aco(m), "ga": _pelari_ga(m)}, JUMLAH_JALAN, batas)
    hasil = {nama: _bentuk_hasil(m, nama, jalan[nama], batas, _info_aco() if nama == "aco" else None)
             for nama in jalan}
    terbaik, setara = _tentukan_terbaik(hasil)
    return {**hasil, "algoritma_terbaik": terbaik, "algoritma_setara": setara}


# Uji sensitivitas memakai 1 kali jalan per kuota (cepat); catatan acak ada di frontend.
_RUNNER = {
    "aco": lambda db, kuota, d, p: jalankan_aco(
        db, kuota, semut=int(p.get("semut", 10)), iterasi=int(p.get("iterasi_aco", 60)),
        alfa=float(p.get("alfa", 1.0)), beta=float(p.get("beta", 4.0)),
        rho=float(p.get("rho", 0.1)), data=d, ulangan=1),
    "ga": lambda db, kuota, d, p: jalankan_ga(
        db, kuota, populasi=int(p.get("populasi", 10)), generasi=int(p.get("generasi", 200)),
        mutasi_persen=float(p.get("mutasi", 10)), data=d, ulangan=1),
    "sa": lambda db, kuota, d, p: jalankan_sa(
        db, kuota, suhu_awal=float(p.get("suhu_awal", 1000)),
        laju_pendinginan=float(p.get("laju_pendinginan", 0.95)),
        iterasi=int(p.get("iterasi", 250)), data=d, ulangan=1),
}


def jalankan_sensitivitas(db: Session, algoritma: str, kuota_list: list[int],
                          parameter: dict | None = None) -> dict:
    """
    Jalankan 1 algoritma di beberapa kuota. `parameter` = parameter GA/SA dari UI
    (kosong -> default). Tiap kuota 1 kali jalan, jadi masih ada unsur kebetulan antar kuota.
    """
    runner = _RUNNER.get(algoritma)
    if runner is None:
        raise ValueError(f"Algoritma tidak dikenal: {algoritma}")
    parameter = parameter or {}
    kuota_list = [max(KUOTA_MIN, min(int(k), 200000)) for k in kuota_list]

    data = _ambil_data_gabungan(db)
    hasil_list = [runner(db, kuota, data, parameter) for kuota in kuota_list]

    titik = [{"kuota": kuota,
              "fitness": h["fitness"],
              "porsi_kritis_persen": h["porsi_kritis_persen"],
              "porsi_prioritas_persen": h["porsi_prioritas_persen"]}
             for kuota, h in zip(kuota_list, hasil_list)]

    perubahan = []
    if len(hasil_list) > 2:  # titik ke-2 -> ke-3, sesuai tampilan frontend
        a_map = {o["nama"]: o["alokasi"] for o in hasil_list[1]["alokasi"]}
        b_map = {o["nama"]: o["alokasi"] for o in hasil_list[2]["alokasi"]}
        for nama, dari in a_map.items():
            ke = b_map.get(nama, dari)
            if dari != ke:
                perubahan.append({"nama": nama, "dari": dari, "ke": ke})
        perubahan.sort(key=lambda x: abs(x["ke"] - x["dari"]), reverse=True)
        perubahan = perubahan[:5]

    return {"titik": titik, "perubahan_alokasi": perubahan}