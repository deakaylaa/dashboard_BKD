import React, { useState, useMemo, useCallback, useEffect, useSyncExternalStore } from "react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip as RechartTooltip,
  Legend, ResponsiveContainer,
} from "recharts";
import {
  Play, Info, AlertTriangle, ChevronUp, ChevronDown,
  RotateCcw, Search, ChevronLeft, ChevronRight, ExternalLink,
  TrendingUp, CheckCircle2, Award,
} from "lucide-react";
import { C, fmt } from "../lib/constants";
import { GRAD } from "../lib/ui";
import {
  jalankanACO, jalankanGA, jalankanSA, jalankanBandingkan,
} from "../lib/formasi";
import type {
  HasilFormasi, HasilBandingkan,
  AlokasiOPD, ACOParams, GAParams, SAParams,
} from "../lib/formasi";

// ── Konstanta ────────────────────────────────────────────────────────────────
const ALGO_COLOR = { aco: C.coral, ga: C.blue, sa: C.teal } as const;
const ALGO_LABEL = { aco: "Ant Colony Optimization", ga: "Genetic Algorithm", sa: "Simulated Annealing" } as const;
const ALGO_SINGKAT = { aco: "ACO", ga: "GA", sa: "SA" } as const;
type AlgoKey = "aco" | "ga" | "sa";
type TabKey = AlgoKey | "all";

const KUOTA_MIN = 50;
const KUOTA_MAX = 100000;

// Aturan uji, sama untuk semua metode. Harus sama dengan angka di backend (formasi_service.py).
// Setelah hasil ada, angka yang tampil memakai angka dari hasil itu sendiri.
const JUMLAH_JALAN = 10;
const BATAS_WAKTU_DETIK = 2;

// ── Helper state loading ─────────────────────────────────────────────────────
type Status = "idle" | "loading" | "error" | "success";
interface Loadable<T> { status: Status; data: T | null; error: string | null; }
const idle    = <T,>(): Loadable<T> => ({ status: "idle",    data: null, error: null });
const loading = <T,>(): Loadable<T> => ({ status: "loading", data: null, error: null });
const errored = <T,>(e: string): Loadable<T> => ({ status: "error",   data: null, error: e });
const success = <T,>(d: T): Loadable<T> => ({ status: "success", data: d, error: null });

// ── Penyimpanan di luar komponen ─────────────────────────────────────────────
// Hasil simulasi, jumlah formasi, dan pengaturan disimpan di sini, bukan di state komponen,
// supaya tetap ada ketika pindah ke halaman lain lalu kembali ke simulator.
// Simulasi baru berjalan lagi hanya jika tombol Jalankan diklik. Isi hilang jika halaman di-refresh.
interface SimState {
  tab: TabKey;
  kuotaText: string;
  gaP: GAParams;
  saP: SAParams;
  acoP: ACOParams;
  rACO: Loadable<HasilFormasi>;
  rGA: Loadable<HasilFormasi>;
  rSA: Loadable<HasilFormasi>;
  rAll: Loadable<HasilBandingkan>;
}

let simState: SimState = {
  tab: "sa",
  kuotaText: "2100",
  gaP: { populasi: 10, generasi: 200, mutasi: 10 },
  // iterasi tetap dikirim demi kompatibilitas API, tetapi backend tidak memakainya:
  // jumlah iterasi SA mengikuti laju pendinginan sampai suhu mencapai batas akhir.
  saP: { suhuAwal: 1000, lajuPendinginan: 0.95, iterasi: 250 },
  acoP: { semut: 10, iterasi: 60, alfa: 1, beta: 4, rho: 0.1 },
  rACO: idle<HasilFormasi>(),
  rGA: idle<HasilFormasi>(),
  rSA: idle<HasilFormasi>(),
  rAll: idle<HasilBandingkan>(),
};
const simListeners = new Set<() => void>();
const simStore = {
  get: () => simState,
  set: (patch: Partial<SimState>) => {
    simState = { ...simState, ...patch };
    simListeners.forEach(l => l());
  },
  subscribe: (l: () => void) => {
    simListeners.add(l);
    return () => { simListeners.delete(l); };
  },
};

// ── Formatter ────────────────────────────────────────────────────────────────
const fmtKoma = (n: number, d: number) =>
  n.toLocaleString("id-ID", { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtPct  = (n: number) => fmtKoma(n, 1) + "%";
const fmtDtk  = (n: number) => fmtKoma(n, 2) + " dtk";
const fmtSkor = (n: number) => fmtKoma(n, 1);
// Fitness bisa kosong kalau backend belum versi terbaru: tampilkan "—", jangan crash
const fmtFitness = (n?: number | null) =>
  typeof n === "number" ? n.toLocaleString("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—";

// ─────────────────────────────────────────────────────────────────────────────
// Komponen kecil
// ─────────────────────────────────────────────────────────────────────────────
// Warna kategori disamakan dengan halaman Perbandingan Antar OPD:
// istilah dan warna badge sama (Kelompok Bawah / Tengah / Atas), angka skor mengikuti kelompok (bukan ambang angka).
// Nilai "Kritis"/"Waspada"/"Aman" dari backend tetap dipakai sebagai kode internal.
const kategoriColor = (k: AlokasiOPD["kategori"]) =>
  k === "Kritis" ? C.coral : k === "Waspada" ? C.amber : C.teal;

const LABEL_KATEGORI: Record<AlokasiOPD["kategori"], string> = { Kritis: "Kelompok Bawah", Waspada: "Kelompok Tengah", Aman: "Kelompok Atas" };
const DESKRIPSI_KATEGORI: Record<AlokasiOPD["kategori"], string> = {
  Kritis: "Kelompok Bawah: sepertiga OPD dengan skor ketahanan terendah.",
  Waspada: "Kelompok Tengah: sepertiga OPD dengan skor ketahanan di tingkat menengah.",
  Aman: "Kelompok Atas: sepertiga OPD dengan skor ketahanan tertinggi.",
};
const KATEGORI_BADGE_CLS: Record<AlokasiOPD["kategori"], string> = {
  Kritis: "bg-orange-100 text-orange-600",
  Waspada: "bg-amber-100 text-amber-600",
  Aman: "bg-teal-50 text-teal-600",
};

function RiskBadge({ kategori }: { kategori: AlokasiOPD["kategori"] }) {
  return (
    <span title={DESKRIPSI_KATEGORI[kategori]}
      className={`inline-flex items-center text-xs font-bold px-2.5 py-0.5 rounded-full cursor-help whitespace-nowrap ${KATEGORI_BADGE_CLS[kategori]}`}>
      {LABEL_KATEGORI[kategori]}
    </span>
  );
}

// Penanda sektor prioritas (Pendidikan / Kesehatan). Sektor lain tidak diberi tanda.
function SektorTag({ sektor }: { sektor?: string }) {
  if (!sektor || sektor === "Lainnya") return null;
  return (
    <span title="Sektor layanan dasar yang memperoleh alokasi minimum sesuai proporsi kebutuhannya"
      className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold whitespace-nowrap bg-blue-50 text-blue-700 border border-blue-100">
      {sektor}
    </span>
  );
}

function KategoriLegend() {
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-gray-500">
      <span className="font-semibold text-gray-600">Dibanding OPD lain:</span>
      <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: C.coral }} />Kelompok Bawah = sepertiga OPD dengan skor terendah</span>
      <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: C.amber }} />Kelompok Tengah = sepertiga OPD dengan skor menengah</span>
      <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: C.teal }} />Kelompok Atas = sepertiga OPD dengan skor tertinggi</span>
    </div>
  );
}

function SliderField({
  label, value, min, max, step = 1, unit = "", onChange, description, format,
}: {
  label: string; value: number; min: number; max: number; step?: number;
  unit?: string; onChange: (v: number) => void; description?: string;
  format?: (v: number) => string;
}) {
  const shown = format ? format(value) : value.toLocaleString("id-ID");
  return (
    <div>
      <div className="flex items-center justify-between mb-1">
        <label className="text-xs font-semibold text-gray-700">{label}</label>
        <span className="text-xs font-black text-blue-700 font-mono">
          {shown}{unit ? ` ${unit}` : ""}
        </span>
      </div>
      <input
        type="range" min={min} max={max} step={step} value={value}
        onChange={e => onChange(Number(e.target.value))}
        aria-label={label}
        className="w-full h-1.5 rounded-full appearance-none cursor-pointer accent-blue-600 bg-gray-200"
      />
      {description && <p className="text-[10px] text-gray-400 mt-1">{description}</p>}
    </div>
  );
}

function SummaryCard({
  label, value, sub, color, icon: Icon,
}: {
  label: string; value: string; sub?: string; color: string;
  icon: React.ComponentType<{ size?: number; className?: string }>;
}) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-4">
      <div className="flex items-start justify-between mb-2">
        <p className="text-xs font-semibold text-gray-500">{label}</p>
        <div className="w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0" style={{ background: color + "20" }}>
          <Icon size={13} style={{ color }} />
        </div>
      </div>
      <p className="text-xl font-black text-gray-900 font-mono leading-none">{value}</p>
      {sub && <p className="text-[11px] text-gray-400 mt-1">{sub}</p>}
    </div>
  );
}

// Daftar langkah bernomor (untuk "Cara Kerja")
function Langkah({ items }: { items: string[] }) {
  return (
    <ol className="space-y-2">
      {items.map((t, i) => (
        <li key={i} className="flex gap-2 text-[11px] text-gray-600 leading-snug">
          <span className="w-4 h-4 rounded-full bg-blue-50 text-blue-600 text-[10px] font-bold flex items-center justify-center flex-shrink-0 mt-px">
            {i + 1}
          </span>
          <span>{t}</span>
        </li>
      ))}
    </ol>
  );
}

// Kartu panel kiri dengan judul (gaya sama dengan Collapsible)
function PanelCard({ judul, children }: { judul: string; children: React.ReactNode }) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-4">
      <p className="text-xs font-bold text-gray-700 mb-3">{judul}</p>
      {children}
    </div>
  );
}

// Kotak penjelasan yang bisa dibuka-tutup (default tertutup) supaya halaman tidak penuh teks
function Collapsible({ title, children, icon, defaultOpen = false }: {
  title: string; children: React.ReactNode; icon?: React.ReactNode; defaultOpen?: boolean;
}) {
  return (
    <details open={defaultOpen} className="group bg-white rounded-xl border border-gray-100 shadow-sm">
      <summary className="flex items-center gap-1.5 px-4 py-3 cursor-pointer select-none list-none text-xs font-bold text-gray-700">
        {icon}
        <span className="flex-1">{title}</span>
        <ChevronDown size={13} className="text-gray-400 transition-transform group-open:rotate-180" />
      </summary>
      <div className="px-4 pb-4">{children}</div>
    </details>
  );
}

function EmptyState() {
  return (
    <div className="flex flex-col items-center justify-center py-20 text-center bg-white rounded-xl border border-dashed border-gray-200">
      <div className="w-12 h-12 rounded-2xl flex items-center justify-center mb-4 bg-blue-50">
        <Play size={20} className="text-blue-500 ml-0.5" />
      </div>
      <p className="text-sm font-semibold text-gray-700 mb-1">Simulasi Belum Dijalankan</p>
      <p className="text-xs text-gray-400 max-w-xs">Atur jumlah formasi di panel kiri, lalu klik tombol Jalankan.</p>
    </div>
  );
}

function LoadingSkeleton() {
  return (
    <div className="space-y-4 animate-pulse">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[0, 1, 2, 3].map(i => <div key={i} className="bg-gray-100 rounded-xl h-20" />)}
      </div>
      <div className="bg-gray-100 rounded-xl h-52" />
      <div className="bg-gray-100 rounded-xl h-64" />
    </div>
  );
}

function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center py-14 bg-white rounded-xl border border-red-100">
      <AlertTriangle size={28} className="text-red-400 mb-3" />
      <p className="text-sm font-semibold text-gray-700 mb-1">Gagal Menjalankan Simulasi</p>
      <p className="text-xs text-gray-400 mb-4 max-w-xs text-center">{message}</p>
      <button onClick={onRetry}
        className="flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-semibold text-white bg-red-500 hover:bg-red-600 transition-colors">
        <RotateCcw size={13} /> Coba Lagi
      </button>
    </div>
  );
}

// Satu baris detail proses (waktu, parameter ACO/SA, rata-rata beberapa kali jalan)
const fmtSuhu = (n: number) => n.toLocaleString("id-ID", { maximumSignificantDigits: 3 });

function DetailProses({ hasil }: { hasil: HasilFormasi }) {
  const bagian: string[] = [`Batas waktu ${fmtDtk(hasil.batas_waktu_detik)} per jalan`];
  const aco = hasil.parameter_aco;
  if (aco) {
    bagian.push(
      `${aco.jumlah_semut} semut`,
      `rata-rata ${fmt(aco.jumlah_iterasi)} iterasi`,
      `α ${fmtKoma(aco.alfa, 1)}`,
      `β ${fmtKoma(aco.beta, 1)}`,
      `penguapan ρ ${fmtKoma(aco.rho, 2)}`,
    );
  }
  const sa = hasil.parameter_sa;
  if (sa) {
    bagian.push(
      `suhu awal ${fmtSuhu(sa.suhu_awal)}`,
      `suhu akhir ${fmtSuhu(sa.suhu_akhir)}`,
      `laju pendinginan ${fmtKoma(sa.laju_pendinginan, 2)}`,
      `${sa.jumlah_iterasi} tingkat suhu`,
    );
  }
  if (hasil.algoritma === "ga" && hasil.ulangan) {
    bagian.push(`rata-rata ${fmt(hasil.ulangan.rata_iterasi)} generasi`);
  }
  if (hasil.ulangan) {
    bagian.push(
      `rata-rata ${hasil.ulangan.jumlah} kali jalan ${fmtFitness(hasil.ulangan.rata_fitness)} ± ${fmtFitness(hasil.ulangan.sd_fitness)}`,
    );
  }
  return <p className="text-[11px] text-gray-400 leading-relaxed">{bagian.join(" · ")}</p>;
}

// ── Kurva pencarian (ACO/GA/SA).
function ConvergenceChart({ hasil, algo }: { hasil: HasilFormasi; algo: AlgoKey }) {
  if (hasil.kurva_konvergensi.length === 0) return null;

  const kurva = hasil.kurva_konvergensi;
  const chartData = kurva.map((v, i) => ({
    waktu: (hasil.batas_waktu_detik * (i + 1)) / kurva.length,
    nilai: v,
  }));

  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-4">
      <p className="text-xs font-bold text-gray-700 mb-1">Proses Pencarian</p>
      <p className="text-[11px] text-gray-500 mb-3">
        Nilai fitness terbaik terhadap waktu, rata-rata dari semua jalan. Jika garis mulai mendatar, nilai fitness tidak banyak berubah lagi.
      </p>
      <ResponsiveContainer width="100%" height={160}>
        <LineChart data={chartData} margin={{ top: 14, right: 8, left: 0, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#F3F4F6" />
          <XAxis dataKey="waktu" tick={{ fontSize: 10, fill: "#9CA3AF" }} interval="preserveStartEnd" minTickGap={30}
            tickFormatter={v => fmtKoma(Number(v), 1) + " dtk"} />
          <YAxis width={48} tick={{ fontSize: 10, fill: "#9CA3AF" }} domain={["auto", "auto"]}
            tickFormatter={v => Number(v).toLocaleString("id-ID", { maximumFractionDigits: 0 })} />
          <RechartTooltip
            contentStyle={{ fontSize: 11, borderRadius: 8, border: "1px solid #E5E7EB" }}
            formatter={(v) => [fmtFitness(Number(v)), "Nilai Fitness"]}
            labelFormatter={(l) => `Detik ke-${fmtKoma(Number(l), 2)}`}
          />
          <Line type="monotone" dataKey="nilai" stroke={ALGO_COLOR[algo]}
            strokeWidth={2} dot={false} name="Nilai Fitness" />
        </LineChart>
      </ResponsiveContainer>
      <div className="mt-3 pt-3 border-t border-gray-100">
        <DetailProses hasil={hasil} />
      </div>
    </div>
  );
}

// ── Tabel alokasi ────────────────────────────────────────────────────────────
type SortKey = keyof AlokasiOPD;
const TABLE_COLS: { key: SortKey; label: string }[] = [
  { key: "nama",             label: "OPD" },
  { key: "skor_risiko",      label: "Skor Ketahanan" },
  { key: "kekurangan_abk",   label: "Kekurangan Pegawai" },
  { key: "alokasi",          label: "	Alokasi Formasi" },
  { key: "sisa_kekurangan",  label: "Sisa Kekurangan" },
];
const ROWS_PER_PAGE = 15;

function SortIcon({ active, dir }: { active: boolean; dir: "asc" | "desc" }) {
  if (!active) return <ChevronDown size={10} className="opacity-30" />;
  return dir === "asc" ? <ChevronUp size={10} /> : <ChevronDown size={10} />;
}

function AllocationTable({ alokasi, algoColor }: { alokasi: AlokasiOPD[]; algoColor: string }) {
  const [sortKey, setSortKey] = useState<SortKey>("alokasi");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [search, setSearch]   = useState("");
  const [page, setPage]       = useState(1);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortDir(d => (d === "asc" ? "desc" : "asc"));
    else { setSortKey(key); setSortDir("desc"); }
    setPage(1);
  };

  const maxAlokasi = useMemo(() => Math.max(1, ...alokasi.map(o => o.alokasi)), [alokasi]);

  const filtered = useMemo(() => {
    const d = search
      ? alokasi.filter(o => o.nama.toLowerCase().includes(search.toLowerCase()))
      : [...alokasi];
    d.sort((a, b) => {
      const va = a[sortKey], vb = b[sortKey];
      const cmp = typeof va === "string"
        ? (va as string).localeCompare(vb as string)
        : (va as number) - (vb as number);
      return sortDir === "asc" ? cmp : -cmp;
    });
    return d;
  }, [alokasi, sortKey, sortDir, search]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / ROWS_PER_PAGE));
  const paginated  = filtered.slice((page - 1) * ROWS_PER_PAGE, page * ROWS_PER_PAGE);
  const from = filtered.length === 0 ? 0 : (page - 1) * ROWS_PER_PAGE + 1;
  const to   = Math.min(page * ROWS_PER_PAGE, filtered.length);

  return (
    <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
      <div className="flex items-center justify-between gap-2 flex-wrap px-4 py-3 border-b border-gray-100">
        <div>
          <p className="text-xs font-bold text-gray-700">
            Rincian Pembagian Formasi per OPD <span className="font-normal text-gray-400">({filtered.length} dari {alokasi.length} OPD)</span>
          </p>
          <KategoriLegend />
        </div>
        <div className="relative">
          <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-300" />
          <input
            value={search} onChange={e => { setSearch(e.target.value); setPage(1); }}
            placeholder="Cari OPD…" aria-label="Cari OPD"
            className="pl-7 pr-3 py-1.5 text-xs border border-gray-200 rounded-lg focus:outline-none focus:border-blue-400 w-44"
          />
        </div>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="bg-gray-50 border-b border-gray-200">
              {TABLE_COLS.map(col => (
                <th key={col.key}
                  className={`py-2.5 font-semibold text-gray-500 cursor-pointer select-none hover:text-gray-700 transition-colors whitespace-nowrap ${col.key === "nama" ? "pl-4 text-left" : "pr-4 text-right"}`}
                  onClick={() => toggleSort(col.key)}>
                  <span className="inline-flex items-center gap-1">
                    {col.key !== "nama" && <SortIcon active={sortKey === col.key} dir={sortDir} />}
                    {col.label}
                    {col.key === "nama" && <SortIcon active={sortKey === col.key} dir={sortDir} />}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {paginated.map(row => (
              <tr key={row.id} className="border-b border-gray-50 hover:bg-gray-50/60 transition-colors">
                <td className="py-2.5 pl-4 pr-2">
                  <div className="flex items-center gap-2">
                    <RiskBadge kategori={row.kategori} />
                    <span className="text-gray-800">{row.nama}</span>
                    <SektorTag sektor={row.sektor} />
                  </div>
                </td>
                <td className="py-2.5 pr-4 text-right font-mono font-semibold"
                  style={{ color: kategoriColor(row.kategori) }}>
                  {fmtSkor(row.skor_risiko)}
                </td>
                <td className="py-2.5 pr-4 text-right font-mono text-gray-600">{fmt(row.kekurangan_abk)}</td>
                <td className="py-2.5 pr-4">
                  <div className="flex items-center gap-2 justify-end">
                    <div className="w-20 h-1.5 bg-gray-100 rounded-full overflow-hidden flex-shrink-0">
                      <div className="h-full rounded-full transition-all"
                        style={{ width: `${(row.alokasi / maxAlokasi) * 100}%`, backgroundColor: algoColor }} />
                    </div>
                    <span className="font-mono font-bold text-gray-800 w-12 text-right">{fmt(row.alokasi)}</span>
                  </div>
                </td>
                <td className="py-2.5 pr-4 text-right font-mono text-gray-500">{fmt(row.sisa_kekurangan)}</td>
              </tr>
            ))}
            {paginated.length === 0 && (
              <tr><td colSpan={5} className="py-8 text-center text-gray-400">Tidak ada OPD yang cocok</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between px-4 py-2.5 border-t border-gray-100">
        <p className="text-[11px] text-gray-400">{fmt(from)}–{fmt(to)} dari {fmt(filtered.length)}</p>
        <div className="flex items-center gap-1">
          <button disabled={page === 1} onClick={() => setPage(p => p - 1)} aria-label="Halaman sebelumnya"
            className="w-7 h-7 rounded-lg border border-gray-200 flex items-center justify-center text-gray-500 hover:bg-gray-50 disabled:opacity-30 transition-colors">
            <ChevronLeft size={12} />
          </button>
          {Array.from({ length: Math.min(5, totalPages) }, (_, i) => {
            const n = totalPages <= 5 ? i + 1 : page <= 3 ? i + 1 : page >= totalPages - 2 ? totalPages - 4 + i : page - 2 + i;
            return (
              <button key={n} onClick={() => setPage(n)}
                className="w-7 h-7 rounded-lg border text-xs font-semibold transition-all"
                style={page === n ? { borderColor: C.blue, color: C.blue } : { borderColor: "#E5E7EB", color: "#6B7280" }}>
                {n}
              </button>
            );
          })}
          <button disabled={page === totalPages} onClick={() => setPage(p => p + 1)} aria-label="Halaman berikutnya"
            className="w-7 h-7 rounded-lg border border-gray-200 flex items-center justify-center text-gray-500 hover:bg-gray-50 disabled:opacity-30 transition-colors">
            <ChevronRight size={12} />
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Peringatan jika jumlah formasi yang dimasukkan berbeda dari hasil yang tampil ──
function KuotaBerbeda({ kuotaHasil, kuota }: { kuotaHasil: number; kuota: number }) {
  if (kuotaHasil === kuota) return null;
  return (
    <div className="flex items-start gap-2 px-4 py-2.5 rounded-xl border border-amber-200 bg-amber-50 text-xs text-amber-700">
      <AlertTriangle size={13} className="flex-shrink-0 mt-0.5" />
      <span>
        Hasil simulasi ini menggunakan {fmt(kuotaHasil)} formasi, sedangkan jumlah formasi yang dimasukkan saat ini adalah {fmt(kuota)}. Klik Jalankan kembali untuk memperbarui hasil.
      </span>
    </div>
  );
}

// ── Hasil 1 algoritma ────────────────────────────────────────────────────────
function SingleResult({
  hasil, algo, kuota, onRetry,
}: { hasil: Loadable<HasilFormasi>; algo: AlgoKey; kuota: number; onRetry: () => void }) {
  if (hasil.status === "idle") return <EmptyState />;
  if (hasil.status === "loading") return <LoadingSkeleton />;
  if (hasil.status === "error") return <ErrorState message={hasil.error ?? "Terjadi kesalahan"} onRetry={onRetry} />;

  const d = hasil.data!;
  const color = ALGO_COLOR[algo];
  const kritisAlokasi = d.alokasi.filter(o => o.kategori === "Kritis").reduce((s, o) => s + o.alokasi, 0);
  const prioritasAlokasi = d.alokasi.filter(o => o.sektor !== "Lainnya").reduce((s, o) => s + o.alokasi, 0);

  return (
    <div className="space-y-4">
      <KuotaBerbeda kuotaHasil={d.kuota} kuota={kuota} />

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <SummaryCard label="Formasi Dialokasikan" icon={CheckCircle2} value={fmt(d.formasi_terpakai)}
          sub={`dari ${fmt(d.kuota)} formasi`} color={color} />
        <SummaryCard label="Nilai Fitness" icon={Award} value={fmtFitness(d.fitness)}
          sub={d.ulangan ? `terbaik dari ${d.ulangan.jumlah} kali jalan` : "makin besar makin baik"} color={C.purple} />
        <SummaryCard label="Alokasi untuk OPD Kelompok Bawah" icon={AlertTriangle} value={fmtPct(d.porsi_kritis_persen)}
          sub={`${fmt(kritisAlokasi)} formasi`} color={C.coral} />
        <SummaryCard label="Alokasi untuk Pendidikan dan Kesehatan" icon={TrendingUp} value={fmtPct(d.porsi_prioritas_persen)}
          sub={`${fmt(prioritasAlokasi)} formasi · minimal ${fmtPct(d.min_prioritas_persen)} ${d.memenuhi_minimum ? "(Terpenuhi)" : "(Belum terpenuhi)"}`} color={C.teal} />
      </div>

      <AllocationTable alokasi={d.alokasi} algoColor={color} />
      <ConvergenceChart hasil={d} algo={algo} />
    </div>
  );
}

// ── Tab Bandingkan Semua ─────────────────────────────────────────────────────
// Nilai fitness yang kosong (backend lama) dianggap paling rendah saat mencari yang terbesar
const nilaiFitness = (h: HasilFormasi) => (typeof h.fitness === "number" ? h.fitness : -Infinity);

function BandingkanResult({ state, kuota, onRetry }: { state: Loadable<HasilBandingkan>; kuota: number; onRetry: () => void }) {
  if (state.status === "idle") return <EmptyState />;
  if (state.status === "loading") return <LoadingSkeleton />;
  if (state.status === "error") return <ErrorState message={state.error ?? "Terjadi kesalahan"} onRetry={onRetry} />;

  const d = state.data!;
  const algos: AlgoKey[] = ["sa", "aco", "ga"];

  // Dasar urutan 10 OPD: metode dengan nilai fitness terbesar, sesuai penentuan backend (algoritma_terbaik).
  // Jika backend belum mengirimnya, dihitung di sini dari nilai fitness.
  const dasar: AlgoKey = d.algoritma_terbaik
    ?? algos.reduce((best, a) => (nilaiFitness(d[a]) > nilaiFitness(d[best]) ? a : best), algos[0]);

  const batas = d.sa.batas_waktu_detik;
  const jointData = d.sa.kurva_konvergensi.map((_, i) => ({
    waktu: (batas * (i + 1)) / d.sa.kurva_konvergensi.length,
    ACO: d.aco.kurva_konvergensi[i],
    GA: d.ga.kurva_konvergensi[i],
    SA: d.sa.kurva_konvergensi[i],
  }));
  const jumlahJalan = d.sa.ulangan?.jumlah ?? JUMLAH_JALAN;
  const seri = (d.algoritma_setara?.length ?? 0) > 1;

  const top10 = [...d[dasar].alokasi]
    .sort((a, b) => b.alokasi - a.alokasi || a.nama.localeCompare(b.nama))
    .slice(0, 10)
    .map(opd => ({
      opd,
      aco: d.aco.alokasi.find(o => o.id === opd.id)?.alokasi ?? 0,
      ga: d.ga.alokasi.find(o => o.id === opd.id)?.alokasi ?? 0,
      sa: d.sa.alokasi.find(o => o.id === opd.id)?.alokasi ?? 0,
    }));

  return (
    <div className="space-y-4">
      <KuotaBerbeda kuotaHasil={d.sa.kuota} kuota={kuota} />

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-100">
          <p className="text-xs font-bold text-gray-700">Perbandingan Nilai Fitness</p>
          <p className="text-[11px] text-gray-400 mt-0.5">
            Data, fungsi tujuan, aturan, dan benih acak sama. Tiap metode dijalankan {jumlahJalan} kali, tiap jalan diberi waktu {fmtDtk(batas)}.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-gray-50 border-b border-gray-200">
                {["Metode", "Rata-rata Fitness", "Simpangan Baku", "Terbaik", "Waktu Capai Hasil"].map(h => (
                  <th key={h} className="py-2.5 pl-4 text-left font-semibold text-gray-500 whitespace-nowrap">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {algos.map(algo => {
                const h = d[algo];
                return (
                  <tr key={algo} className="border-b border-gray-50 hover:bg-gray-50">
                    <td className="py-3 pl-4 pr-2">
                      <div className="flex items-center gap-2">
                        <div className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: ALGO_COLOR[algo] }} />
                        <span className="font-semibold text-gray-800 whitespace-nowrap">{ALGO_LABEL[algo]}</span>
                        {algo === dasar && <Award size={13} className="text-amber-500 flex-shrink-0" />}
                      </div>
                    </td>
                    <td className="py-3 pl-4 font-mono font-black text-base" style={{ color: ALGO_COLOR[algo] }}>{fmtFitness(h.ulangan?.rata_fitness)}</td>
                    <td className="py-3 pl-4 font-mono text-gray-600">{fmtFitness(h.ulangan?.sd_fitness)}</td>
                    <td className="py-3 pl-4 font-mono text-gray-600">{fmtFitness(h.ulangan?.terbaik_fitness)}</td>
                    <td className="py-3 pl-4 pr-4 font-mono text-gray-600">{h.ulangan ? fmtDtk(h.ulangan.rata_waktu_capai_detik) : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="px-4 py-3 border-t border-gray-100 text-xs text-gray-700">
          <strong>Terbaik untuk kasus ini: {ALGO_LABEL[dasar]}.</strong>{" "}
          {seri
            ? `Rata-rata ${d.algoritma_setara.map(a => ALGO_SINGKAT[a]).join(", ")} berselisih paling banyak 0,1% (seri), jadi dipilih yang paling cepat mencapai hasilnya.`
            : "Rata-rata fitnessnya paling tinggi, lebih dari 0,1% di atas metode lain."}
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-100">
          <p className="text-xs font-bold text-gray-700">10 OPD dengan Alokasi Terbesar Berdasarkan {ALGO_SINGKAT[dasar]}</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-gray-50 border-b border-gray-200">
                <th className="py-2.5 pl-4 text-left font-semibold text-gray-500 w-8">#</th>
                <th className="py-2.5 pl-2 text-left font-semibold text-gray-500">OPD</th>
                {algos.map((a, i) => (
                  <th key={a}
                    className={`py-2.5 pl-4 text-right font-semibold ${i === algos.length - 1 ? "pr-4" : ""} ${a === dasar ? "bg-gray-100" : ""}`}
                    style={{ color: ALGO_COLOR[a] }}>
                    {ALGO_SINGKAT[a]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {top10.map((row, i) => (
                <tr key={row.opd.id} className="border-b border-gray-50 hover:bg-gray-50">
                  <td className="py-2.5 pl-4 font-mono text-gray-400">{i + 1}</td>
                  <td className="py-2.5 pl-2 pr-2 text-gray-700">
                    <div className="flex items-center gap-1.5">
                      <RiskBadge kategori={row.opd.kategori} />
                      {row.opd.nama}
                      <SektorTag sektor={row.opd.sektor} />
                    </div>
                  </td>
                  {algos.map((a, j) => (
                    <td key={a}
                      className={`py-2.5 pl-4 text-right font-mono font-bold ${j === algos.length - 1 ? "pr-4" : ""} ${a === dasar ? "bg-gray-50" : ""}`}
                      style={{ color: ALGO_COLOR[a] }}>
                      {fmt(row[a])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-gray-100 shadow-sm p-4">
        <p className="text-xs font-bold text-gray-700 mb-1">Proses Pencarian</p>
        <p className="text-[11px] text-gray-400 mb-3">
          Nilai fitness terbaik terhadap waktu, rata-rata {jumlahJalan} kali jalan.
        </p>
        <ResponsiveContainer width="100%" height={180}>
          <LineChart data={jointData} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#F3F4F6" />
            <XAxis dataKey="waktu" tick={{ fontSize: 10, fill: "#9CA3AF" }} tickFormatter={v => fmtKoma(Number(v), 1) + " dtk"}
              interval="preserveStartEnd" minTickGap={30} />
            <YAxis width={48} tick={{ fontSize: 10, fill: "#9CA3AF" }} domain={["auto", "auto"]}
              tickFormatter={v => Number(v).toLocaleString("id-ID", { maximumFractionDigits: 0 })} />
            <RechartTooltip
              contentStyle={{ fontSize: 11, borderRadius: 8, border: "1px solid #E5E7EB" }}
              formatter={(v, name) => [fmtFitness(Number(v)), String(name)]}
              labelFormatter={l => `Detik ke-${fmtKoma(Number(l), 2)}`}
            />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {(["ACO", "GA", "SA"] as const).map(name => (
              <Line key={name} type="monotone" dataKey={name}
                stroke={ALGO_COLOR[name.toLowerCase() as AlgoKey]}
                strokeWidth={2}
                dot={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Halaman utama
// ─────────────────────────────────────────────────────────────────────────────
// Alur fitur: sama dengan yang ada di Perbandingan Antar OPD
const ALUR = [
  { judul: "Ukur", isi: "4 indikator jadi skor ketahanan" },
  { judul: "Urutkan", isi: "OPD dari skor terendah" },
  { judul: "Tindak lanjuti", isi: "Rekomendasi berbasis aturan per OPD" },
  { judul: "Simulasikan", isi: "Bagi formasi di Simulator" },
];

function AlurFitur({ aktif }: { aktif: number[] }) {
  return (
    <ol className="grid grid-cols-2 md:grid-cols-4 gap-2">
      {ALUR.map((a, i) => {
        const on = aktif.includes(i);
        return (
          <li key={a.judul} className={`flex items-start gap-2.5 rounded-xl border px-3 py-2.5 ${on ? "bg-blue-50 border-blue-200" : "bg-white border-gray-100"}`}>
            <span className={`w-5 h-5 rounded-full text-[11px] font-bold flex items-center justify-center flex-shrink-0 ${on ? "bg-blue-600 text-white" : "bg-gray-100 text-gray-500"}`}>{i + 1}</span>
            <div className="min-w-0">
              <p className={`text-xs font-bold ${on ? "text-blue-800" : "text-gray-700"}`}>{a.judul}</p>
              <p className="text-[11px] text-gray-500 leading-snug">{a.isi}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

const TABS: { id: TabKey; label: string }[] = [
  { id: "sa",     label: "Simulated Annealing (SA)" },
  { id: "aco",    label: "Ant Colony Optimization (ACO)" },
  { id: "ga",     label: "Genetic Algorithm (GA)" },
  { id: "all",    label: "Bandingkan Semua" },
];

// Keterangan pengulangan: angka diisi dari jumlah jalan yang sebenarnya (n)
const CATATAN_ULANGAN = (n: number) => `Dijalankan ${n} kali, tiap jalan ${BATAS_WAKTU_DETIK} detik. Alokasi yang ditampilkan dari jalan terbaik.`;

// Langkah kerja tiap metode (urutannya mengikuti alur algoritma sebenarnya di formasi_service.py)
const CARA_KERJA: Record<TabKey, { langkah: string[]; catatan?: (n: number) => string }> = {
  sa: {
    langkah: [
      "Mulai dari satu pembagian acak yang memenuhi semua aturan.",
      "Pilih dua OPD secara acak, lalu pindahkan sebagian formasi dari satu ke yang lain.",
      "Jika pembagian baru menghasilkan nilai yang lebih baik, pembagian tersebut diterima. Jika hasilnya lebih buruk, pembagian masih dapat diterima berdasarkan peluang tertentu.",
      "Suhu diturunkan bertahap mengikuti waktu. Semakin rendah suhu, semakin kecil jumlah formasi yang dipindah dan peluang menerima hasil yang lebih buruk.",
      "Ulangi sampai batas waktu habis. Simpan pembagian terbaik yang pernah ditemukan.",
    ],
    catatan: CATATAN_ULANGAN,
  },
  aco: {
    langkah: [
      "Setiap OPD diberi nilai awal feromon yang sama. Sejumlah semut kemudian membangun calon pembagian formasi.",
      "Formasi dialokasikan secara bertahap. Pada setiap langkah, semut memilih OPD dengan mempertimbangkan jejak feromon dan manfaat tambahan dari pemberian formasi pada OPD tersebut.",
      "Selama proses alokasi, jumlah formasi yang diberikan tidak boleh melebihi kekurangan pegawai setiap OPD. Batas minimum alokasi untuk sektor Pendidikan dan Kesehatan juga harus terpenuhi.",
      "Setiap calon pembagian dinilai berdasarkan fungsi tujuan. Setelah itu, nilai feromon diperbarui dengan mengurangi sebagian jejak lama dan memperkuat jejak pada pilihan semut dengan hasil terbaik.",
      "Ulangi sampai batas waktu habis, dengan blok formasi yang makin kecil. Pembagian terbaik disimpan.",
    ],
    catatan: CATATAN_ULANGAN,
  },
  ga: {
    langkah: [
      "Bentuk sejumlah calon pembagian secara acak sebagai populasi awal.",
      "Nilai tiap pembagian dengan fungsi tujuan.",
      "Pilih calon pembagian dengan nilai fitness yang baik sebagai induk, kemudian gabungkan untuk menghasilkan pembagian baru (crossover).",
      "Lakukan perubahan secara acak (mutasi) pada pembagian yang dihasilkan, kemudian sesuaikan kembali agar tetap memenuhi aturan alokasi.",
      "Ulangi tiap generasi sampai batas waktu habis, dengan mutasi yang makin kecil. Pembagian terbaik selalu dipertahankan.",
    ],
    catatan: CATATAN_ULANGAN,
  },
  all: {
    langkah: [
      "Jalankan SA, ACO, dan GA dengan data, fungsi tujuan, aturan, dan batas waktu yang sama.",
      "Ulangi 10 kali dengan giliran diselang-seling. Jalan ke-r memakai benih acak yang sama.",
      "Pemenang adalah rata-rata fitness tertinggi. Jika selisih paling banyak 0,1%, dipilih yang lebih cepat mencapai hasilnya.",
    ],
    catatan: () => `Tiap jalan ${BATAS_WAKTU_DETIK} detik (total sekitar ${3 * JUMLAH_JALAN * BATAS_WAKTU_DETIK} detik). Pengaturan standar: SA suhu awal otomatis dan laju 0,95; ACO 10 semut; GA populasi 10, mutasi 10%.`,
  },
};

export default function SimulatorFormasi({ onNav }: { onNav?: (id: string) => void }) {
  // Semua state halaman ada di simStore (di luar komponen) supaya hasil tetap ada saat pindah halaman
  const { tab, kuotaText, gaP, saP, acoP, rACO, rGA, rSA, rAll } =
    useSyncExternalStore(simStore.subscribe, simStore.get);

  const setTab = (t: TabKey) => simStore.set({ tab: t });
  const setKuotaText = (v: string) => simStore.set({ kuotaText: v });
  const setGaP = (f: (p: GAParams) => GAParams) => simStore.set({ gaP: f(simStore.get().gaP) });
  const setSaP = (f: (p: SAParams) => SAParams) => simStore.set({ saP: f(simStore.get().saP) });
  const setAcoP = (f: (p: ACOParams) => ACOParams) => simStore.set({ acoP: f(simStore.get().acoP) });

  const kuotaAngka = parseInt(kuotaText, 10);
  const kuotaValid = Number.isFinite(kuotaAngka) && kuotaAngka >= KUOTA_MIN && kuotaAngka <= KUOTA_MAX;
  const kuota = kuotaValid ? kuotaAngka : 0;

  const totalKekurangan = useMemo(() => {
    const h = rACO.data ?? rGA.data ?? rSA.data ?? rAll.data?.aco;
    return h ? h.alokasi.reduce((s, o) => s + o.kekurangan_abk, 0) : null;
  }, [rACO.data, rGA.data, rSA.data, rAll.data]);

  const handleRun = useCallback(async () => {
    if (!kuotaValid) return;
    try {
      if (tab === "aco") {
        simStore.set({ rACO: loading<HasilFormasi>() });
        simStore.set({ rACO: success(await jalankanACO(kuota, acoP)) });
      } else if (tab === "ga") {
        simStore.set({ rGA: loading<HasilFormasi>() });
        simStore.set({ rGA: success(await jalankanGA(kuota, gaP)) });
      } else if (tab === "sa") {
        simStore.set({ rSA: loading<HasilFormasi>() });
        simStore.set({ rSA: success(await jalankanSA(kuota, saP)) });
      } else {
        simStore.set({ rAll: loading<HasilBandingkan>() });
        simStore.set({ rAll: success(await jalankanBandingkan(kuota)) });
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      if (tab === "aco") simStore.set({ rACO: errored<HasilFormasi>(msg) });
      else if (tab === "ga") simStore.set({ rGA: errored<HasilFormasi>(msg) });
      else if (tab === "sa") simStore.set({ rSA: errored<HasilFormasi>(msg) });
      else simStore.set({ rAll: errored<HasilBandingkan>(msg) });
    }
  }, [tab, kuota, kuotaValid, gaP, saP, acoP]);

  const isLoading =
    (tab === "aco"    && rACO.status    === "loading") ||
    (tab === "ga"     && rGA.status     === "loading") ||
    (tab === "sa"     && rSA.status     === "loading") ||
    (tab === "all"    && rAll.status    === "loading");

  const kuotaMelebihi = totalKekurangan !== null && kuotaValid && kuota > totalKekurangan;
  const caraKerja = CARA_KERJA[tab];
  // Jumlah pengulangan yang ditampilkan: dari hasil bila sudah ada, kalau belum dari konstanta ULANGAN
  const hasilTab = tab === "aco" ? rACO.data : tab === "ga" ? rGA.data : tab === "sa" ? rSA.data : null;
  const jumlahUlangan = hasilTab?.ulangan?.jumlah ?? JUMLAH_JALAN;

  return (
    <div className="p-4 sm:p-6 space-y-5">

      {/* Header */}
      <div>
        <p className="text-xs text-gray-400 mb-1">Dashboard / Simulator Alokasi Formasi</p>
        <div className="flex items-start gap-3 flex-wrap">
          <div className="flex-1 min-w-0">
            <h1 className="text-xl font-black text-gray-900 leading-tight" style={{ fontFamily: "var(--font-display)" }}>
              Simulator Alokasi Formasi
            </h1>
            <p className="text-sm text-gray-500 mt-0.5">
              Kalau tersedia sejumlah formasi, bagaimana membaginya? Pembagian mempertimbangkan kerawanan (100 − skor ketahanan) dan kekurangan pegawai tiap OPD, dengan batas minimum untuk Pendidikan dan Kesehatan.
            </p>
          </div>
          <div className="flex items-center gap-2 flex-shrink-0 flex-wrap">
            {/* id "opd" harus sama dengan id halaman Perbandingan Antar OPD di router/sidebar */}
            <button onClick={() => onNav?.("opd")}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold text-blue-600 bg-blue-50 hover:bg-blue-100 border border-blue-100 transition-colors">
              <ExternalLink size={11} /> Perbandingan Antar OPD
            </button>
          </div>
        </div>

        <div className="mt-3 flex items-start gap-2 bg-amber-50 border border-amber-100 rounded-xl px-4 py-2.5">
          <Info size={13} className="text-amber-600 flex-shrink-0 mt-0.5" />
          <p className="text-xs text-amber-800 leading-relaxed">
            <strong>Alat bantu prioritisasi, bukan penetapan formasi resmi.</strong>
          </p>
        </div>
      </div>

      <AlurFitur aktif={[3]} />

      {/* Tab */}
      <div className="flex border-b border-gray-200 overflow-x-auto">
        {TABS.map(t => (
          <button key={t.id} onClick={() => setTab(t.id)}
            className="px-4 py-3 text-sm font-semibold transition-colors border-b-2 whitespace-nowrap -mb-px"
            style={tab === t.id
              ? { borderBottomColor: C.blue, color: C.blue }
              : { borderBottomColor: "transparent", color: "#6B7280" }}>
            {t.label}
          </button>
        ))}
      </div>

      <div className="flex flex-col lg:flex-row gap-5">

        {/* Panel kiri */}
        <div className="w-full lg:w-80 flex-shrink-0 space-y-3">

          {/* 1. Jumlah formasi + tombol jalankan */}
          <PanelCard judul="Jumlah Formasi">
            <div className="relative">
              <input
                type="text" inputMode="numeric" value={kuotaText} aria-label="Jumlah formasi"
                onChange={e => setKuotaText(e.target.value.replace(/\D/g, "").slice(0, 6))}
                onKeyDown={e => { if (e.key === "Enter") handleRun(); }}
                className={`w-full pl-3 pr-16 py-2.5 text-base font-black font-mono border rounded-xl bg-white focus:outline-none focus:ring-2 ${
                  kuotaValid ? "border-gray-200 focus:ring-blue-400/30" : "border-red-300 focus:ring-red-300/40"}`}
              />
              <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-gray-400 pointer-events-none">formasi</span>
            </div>
            <p className={`text-[11px] mt-1.5 ${kuotaValid ? "text-gray-400" : "text-red-500"}`}>
              {kuotaValid
                ? (totalKekurangan !== null
                    ? `Total pegawai kurang di semua OPD: ${fmt(totalKekurangan)}`
                    : "Isi jumlah formasi, lalu klik Jalankan.")
                : `Isi angka ${fmt(KUOTA_MIN)} sampai ${fmt(KUOTA_MAX)}.`}
            </p>
            {kuotaMelebihi && (
              <p className="text-[11px] text-amber-600 bg-amber-50 border border-amber-100 rounded-lg px-2.5 py-2 mt-2">
                Jumlah formasi melebihi total kekurangan pegawai. Seluruh kebutuhan OPD dapat terpenuhi sehingga hasil alokasi ketiga metode akan sama.
              </p>
            )}
            <button onClick={handleRun} disabled={isLoading || !kuotaValid}
              className="mt-3 w-full flex items-center justify-center gap-2 py-3 rounded-xl text-sm font-bold text-white transition-all hover:opacity-90 hover:-translate-y-0.5 hover:shadow-lg disabled:opacity-60 disabled:translate-y-0 disabled:hover:shadow-none"
              style={{ background: GRAD.blue }}>
              {isLoading
                ? <><span className="animate-spin text-base">⟳</span> Menjalankan…</>
                : <><Play size={14} />{tab === "all" ? "Jalankan Perbandingan" : `Jalankan ${tab === "sa" ? "SA" : tab === "ga" ? "GA" : "ACO"}`}</>}
            </button>
            {isLoading && (
              <p className="text-[11px] text-gray-400 mt-2 text-center">
                Perlu sekitar {JUMLAH_JALAN * BATAS_WAKTU_DETIK * (tab === "all" ? 3 : 1)} detik.
              </p>
            )}
          </PanelCard>

          {/* 2. Cara kerja metode yang sedang dipilih */}
          <PanelCard judul="Cara Kerja">
            <Langkah items={caraKerja.langkah} />
            {caraKerja.catatan && (
              <p className="text-[11px] text-gray-400 leading-relaxed mt-3 pt-3 border-t border-gray-100">{caraKerja.catatan(jumlahUlangan)}</p>
            )}
          </PanelCard>

          {/* 3. Pengaturan (ACO, SA, dan GA), tertutup karena sudah ada nilai standar */}
          {tab === "aco" && (
            <Collapsible title="Pengaturan (opsional)">
              <div className="space-y-4">
                <SliderField label="Jumlah Semut" value={acoP.semut} min={10} max={100} unit="semut"
                  onChange={v => setAcoP(p => ({ ...p, semut: v }))}
                  description="Jumlah calon pembagian yang dibentuk pada setiap iterasi." />
                <SliderField label="Bobot Feromon (α)" value={Math.round(acoP.alfa * 10)} min={0} max={30}
                  format={v => fmtKoma(v / 10, 1)}
                  onChange={v => setAcoP(p => ({ ...p, alfa: v / 10 }))}
                  description="	Mengatur pengaruh jejak feromon terhadap pemilihan OPD. 0 = jejak diabaikan." />
                <SliderField label="Bobot Manfaat Langsung (β)" value={Math.round(acoP.beta * 10)} min={0} max={80}
                  format={v => fmtKoma(v / 10, 1)}
                  onChange={v => setAcoP(p => ({ ...p, beta: v / 10 }))}
                  description="Mengatur pengaruh manfaat tambahan dalam pemilihan OPD. Semakin besar nilainya, semakin besar pengaruh manfaat tersebut." />
                <SliderField label="Penguapan Feromon (ρ)" value={Math.round(acoP.rho * 100)} min={1} max={50}
                  format={v => fmtKoma(v / 100, 2)}
                  onChange={v => setAcoP(p => ({ ...p, rho: v / 100 }))}
                  description="Bagian jejak yang hilang tiap iterasi. Semakin besar nilainya, semakin cepat pengaruh jejak feromon sebelumnya berkurang." />
              </div>
            </Collapsible>
          )}

          {tab === "sa" && (
            <Collapsible title="Pengaturan (opsional)">
              <div className="space-y-4">
                <SliderField label="Suhu Awal" value={saP.suhuAwal} min={500} max={3000} step={100}
                  format={v => (v === 1000 ? "Otomatis" : `${fmtKoma(v / 1000, 1)}× otomatis`)}
                  onChange={v => setSaP(p => ({ ...p, suhuAwal: v }))}
                  description="Otomatis berarti suhu awal dihitung berdasarkan data agar sekitar 80% perpindahan dengan hasil lebih buruk dapat diterima pada tahap awal." />
                <SliderField label="Laju Pendinginan" value={Math.round(saP.lajuPendinginan * 100)} min={80} max={99}
                  format={v => fmtKoma(v / 100, 2)}
                  onChange={v => setSaP(p => ({ ...p, lajuPendinginan: v / 100 }))}
                  description="Suhu baru dihitung dari hasil perkalian suhu sebelumnya dengan laju pendinginan. Semakin kecil nilainya, semakin sedikit tingkat suhunya." />
                <p className="text-[10px] text-gray-400">Waktu dibagi rata ke semua tingkat suhu.</p>
              </div>
            </Collapsible>
          )}

          {tab === "ga" && (
            <Collapsible title="Pengaturan (opsional)">
              <div className="space-y-4">
                <SliderField label="Ukuran Populasi" value={gaP.populasi} min={10} max={300} unit="individu"
                  onChange={v => setGaP(p => ({ ...p, populasi: v }))}
                  description="Jumlah pembagian yang dicoba sekaligus di tiap generasi." />
                <SliderField label="Tingkat Mutasi" value={gaP.mutasi} min={1} max={30} unit="%"
                  onChange={v => setGaP(p => ({ ...p, mutasi: v }))}
                  description="Peluang tiap OPD diubah acak." />
              </div>
            </Collapsible>
          )}

          {/* 4. Model yang dioptimasi (sama untuk semua metode) */}
          <Collapsible title="Model yang Dioptimasi">
            <div className="space-y-3 text-[11px] text-gray-600">
              <div>
                <p className="font-semibold text-gray-700 mb-1">Tujuan: dimaksimalkan</p>
                <p className="font-mono text-xs bg-gray-50 border border-gray-100 rounded-lg px-3 py-2 text-gray-800">Σ rᵢ · √(kᵢ · aᵢ)</p>
              </div>
              <dl className="grid grid-cols-[1.5rem_1fr] gap-x-2 gap-y-1.5 leading-snug">
                <dt className="font-mono font-bold text-gray-700">aᵢ</dt>
                <dd>jumlah formasi yang dialokasikan kepada OPD ke-i</dd>
                <dt className="font-mono font-bold text-gray-700">kᵢ</dt>
                <dd>jumlah kekurangan pegawai pada OPD ke-i</dd>
                <dt className="font-mono font-bold text-gray-700">rᵢ</dt>
                <dd>tingkat kerawanan OPD yang dihitung dari (100 − skor ketahanan) ÷ 100. Semakin tinggi nilainya, semakin rawan OPD tersebut.</dd>
              </dl>
              <div>
                <p className="font-semibold text-gray-700 mb-1">Aturan</p>
                <ol className="list-decimal pl-4 space-y-1 leading-snug">
                  <li>Seluruh formasi yang dimasukkan dibagikan, paling banyak sebesar total kekurangan pegawai seluruh OPD.</li>
                  <li>Formasi tiap OPD tidak melebihi kekurangannya.</li>
                  <li>Alokasi untuk sektor Pendidikan dan Kesehatan sekurang-kurangnya sebesar proporsi kekurangan pegawai kedua sektor tersebut terhadap total kekurangan seluruh OPD.</li>
                </ol>
              </div>
              <p className="text-gray-400 leading-snug">
                Fungsi akar membuat tambahan nilai dari setiap formasi berikutnya semakin kecil. Dengan demikian, model cenderung menyebarkan alokasi formasi ke lebih banyak OPD. Hal ini merupakan asumsi yang digunakan dalam model.
              </p>
            </div>
          </Collapsible>
        </div>

        {/* Hasil kanan */}
        <div className="flex-1 min-w-0">
          {tab === "aco"    && <SingleResult hasil={rACO}    algo="aco"    kuota={kuota} onRetry={handleRun} />}
          {tab === "ga"     && <SingleResult hasil={rGA}     algo="ga"     kuota={kuota} onRetry={handleRun} />}
          {tab === "sa"     && <SingleResult hasil={rSA}     algo="sa"     kuota={kuota} onRetry={handleRun} />}
          {tab === "all"    && <BandingkanResult state={rAll} kuota={kuota} onRetry={handleRun} />}
        </div>
      </div>
    </div>
  );
}