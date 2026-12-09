/**
 * formasi.ts
 * Tipe + pemanggil API untuk halaman "Simulator Alokasi Formasi".
 * Semua perhitungan dilakukan backend (FastAPI, /api/formasi/*).
 */

// ── Tipe ─────────────────────────────────────────────────────────────────────
export type Kategori = "Kritis" | "Waspada" | "Aman";
export type Sektor = "Pendidikan" | "Kesehatan" | "Lainnya";

export interface AlokasiOPD {
  id: number;
  nama: string;
  skor_risiko: number;
  kategori: Kategori;
  /** Pendidikan dan Kesehatan = sektor prioritas (ada batas minimum formasi). */
  sektor: Sektor;
  kekurangan_abk: number;
  alokasi: number;
  sisa_kekurangan: number;
}

/** Statistik dari beberapa kali jalan (ACO, SA, dan GA bersifat acak). */
export interface UlanganStat {
  jumlah: number;
  rata_fitness: number;
  sd_fitness: number;
  terbaik_fitness: number;
  terburuk_fitness: number;
  /** Rata-rata detik sampai tiap jalan menyentuh 99,9% hasil akhirnya. */
  rata_waktu_capai_detik: number;
  /** ACO: iterasi, GA: generasi, SA: usulan perpindahan (rata-rata per jalan). */
  rata_iterasi: number;
}

export interface HasilFormasi {
  algoritma: "aco" | "ga" | "sa";
  kuota: number;
  formasi_terpakai: number;
  /** Nilai fungsi tujuan (makin besar makin baik). Ukuran yang sama untuk semua metode. */
  fitness: number;
  /** Persen formasi yang masuk ke OPD berkategori Kritis. */
  porsi_kritis_persen: number;
  /** Persen formasi yang masuk ke OPD Pendidikan + Kesehatan. */
  porsi_prioritas_persen: number;
  formasi_prioritas: number;
  /** Batas minimum formasi ke Pendidikan + Kesehatan (jumlah dan persen). */
  min_prioritas: number;
  min_prioritas_persen: number;
  /** Porsi kebutuhan (kekurangan) dua sektor itu terhadap kekurangan semua OPD. */
  porsi_kebutuhan_prioritas_persen: number;
  memenuhi_minimum: boolean;
  /** Jatah waktu tiap jalan; sama untuk semua metode. */
  batas_waktu_detik: number;
  /** Waktu per jalan (rata-rata kalau dijalankan beberapa kali). */
  waktu_eksekusi_detik: number;
  konvergen_iterasi: number | null;
  /** Rata-rata fitness terbaik pada titik-titik waktu yang berjarak sama sampai batas waktu. */
  kurva_konvergensi: number[];
  /** Ada untuk ACO, SA, dan GA. */
  ulangan: UlanganStat | null;
  /** Parameter SA yang dipakai pada hasil yang ditampilkan (null untuk ACO dan GA). */
  parameter_sa: {
    suhu_awal: number;
    suhu_akhir: number;
    laju_pendinginan: number;
    jumlah_iterasi: number;
  } | null;
  /** Parameter ACO yang dipakai (null untuk SA dan GA). */
  parameter_aco: {
    jumlah_semut: number;
    jumlah_iterasi: number;
    alfa: number;
    beta: number;
    rho: number;
  } | null;
  alokasi: AlokasiOPD[];
  /** Garis dasar: formasi dibagi sebanding kekurangan. */
  baseline_merata: {
    fitness: number;
    porsi_kritis_persen: number;
    porsi_prioritas_persen: number;
  };
}

export interface HasilBandingkan {
  aco: HasilFormasi;
  ga: HasilFormasi;
  sa: HasilFormasi;
  algoritma_terbaik: "aco" | "ga" | "sa";
  /** Metode yang rata-ratanya dianggap seri dengan yang tertinggi. */
  algoritma_setara: ("aco" | "ga" | "sa")[];
}

export interface TitikSensitivitas {
  kuota: number;
  fitness: number;
  porsi_kritis_persen: number;
  porsi_prioritas_persen: number;
}
export interface HasilSensitivitas {
  titik: TitikSensitivitas[];
  perubahan_alokasi: { nama: string; dari: number; ke: number }[];
}

/** semut: jumlah solusi per iterasi. alfa: bobot feromon. beta: bobot heuristik. rho: laju penguapan (0-1). */
export interface ACOParams { semut: number; iterasi: number; alfa: number; beta: number; rho: number; }
export interface GAParams { populasi: number; generasi: number; mutasi: number; }
/** suhuAwal: 1000 = suhu awal dikalibrasi dari data (sekitar 80% perpindahan buruk diterima di awal).
 *  iterasi: tidak dipakai backend lagi (jumlah iterasi SA mengikuti lajuPendinginan); tetap dikirim agar API kompatibel. */
export interface SAParams { suhuAwal: number; lajuPendinginan: number; iterasi: number; }

type Algo = "aco" | "ga" | "sa";

// ── Konfigurasi ──────────────────────────────────────────────────────────────
const API_URL = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";

export const DEFAULT_ACO: ACOParams = { semut: 10, iterasi: 60, alfa: 1, beta: 4, rho: 0.1 };
export const DEFAULT_GA: GAParams = { populasi: 10, generasi: 200, mutasi: 10 };
export const DEFAULT_SA: SAParams = { suhuAwal: 1000, lajuPendinginan: 0.95, iterasi: 250 };

// ── Pemanggil API ────────────────────────────────────────────────────────────
async function post<T>(
  path: string,
  query?: Record<string, string | number>,
  body?: unknown,
): Promise<T> {
  const qs = query
    ? "?" + new URLSearchParams(Object.entries(query).map(([k, v]) => [k, String(v)])).toString()
    : "";
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}${qs}`, {
      method: "POST",
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new Error("Tidak bisa terhubung ke server. Pastikan backend sudah jalan.");
  }
  if (!res.ok) {
    const detail = (await res.text()).slice(0, 200);
    throw new Error(`Server error ${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

export const jalankanACO = (kuota: number, p: ACOParams) =>
  post<HasilFormasi>("/api/formasi/aco", {
    kuota, semut: p.semut, iterasi: p.iterasi, alfa: p.alfa, beta: p.beta, rho: p.rho,
  });

export const jalankanGA = (kuota: number, p: GAParams) =>
  post<HasilFormasi>("/api/formasi/ga", {
    kuota, populasi: p.populasi, generasi: p.generasi, mutasi: p.mutasi,
  });

export const jalankanSA = (kuota: number, p: SAParams) =>
  post<HasilFormasi>("/api/formasi/sa", {
    kuota, suhu_awal: p.suhuAwal, laju_pendinginan: p.lajuPendinginan, iterasi: p.iterasi,
  });

export const jalankanBandingkan = (kuota: number) =>
  post<HasilBandingkan>("/api/formasi/bandingkan", { kuota });

export const jalankanSensitivitas = (
  algo: Algo,
  kuotaList: number[],
  /** ACO: semut, iterasi_aco, alfa, beta, rho. GA: populasi, generasi, mutasi. SA: suhu_awal, laju_pendinginan, iterasi. */
  params?: Record<string, number>,
) =>
  post<HasilSensitivitas>("/api/formasi/sensitivitas", undefined, {
    algoritma: algo, kuota_list: kuotaList, ...(params ?? {}),
  });