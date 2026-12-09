import React, { useEffect, useRef, useState } from "react";
import {
  BarChart as ReBarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend, LabelList,
} from "recharts";
import {
  AlertTriangle, Download,
  Bot, FileText, ArrowRight, Loader2, RefreshCw,
  Users, Briefcase, Clock, Hourglass,
} from "lucide-react";
import { C, GRAD, fmt } from "../lib/constants";
import { Card, SectionTitle, PageHeader, ChartTip } from "../lib/ui";
import { exportBerandaToPdf } from "../lib/pdfExport";

// ── Palet warna dashboard: dibatasi jadi 4 warna kontras yang dipakai
//    berulang secara konsisten di semua chart (bukan warna-warni), supaya
//    tiap warna punya makna yang sama di seluruh halaman:
//    biru = kategori utama, teal = kategori kedua, ungu = kategori ketiga,
//    amber = penanda "perlu perhatian" / nilai tertinggi, abu = netral/kecil.
const PALETTE = {
  blue: C.blue,
  teal: C.teal,
  purple: C.purple,
  amber: C.amber,
  neutral: "#94a3b8", // slate-400, untuk kategori kecil/tidak signifikan
};

// Warna garis chart "Proyeksi Pensiun per Tahun". Warna per jenis kepegawaian
// disamakan dengan kartu status di Beranda (PNS biru, PPPK FT teal, PPPK PW ungu);
// garis Total memakai slate gelap supaya tidak tertukar dengan PNS.
const PENSIUN_LINE = {
  total:     "#334155",
  pns:       C.blue,
  pppk_full: C.teal,
  pppk_pw:   C.purple,
};

// ── Konfigurasi API ────────────────────────────────────────────────────────────
// Set VITE_API_BASE_URL di file .env frontend jika backend tidak jalan di
// localhost:8000, misalnya: VITE_API_BASE_URL=https://api-bkd.jatimprov.go.id
const API_BASE_URL =
  (import.meta as any).env?.VITE_API_BASE_URL || "http://localhost:8000";

// ── Tipe data sesuai response backend (main.py) ────────────────────────────────
interface SummaryGroup { total: number; pct: number }

interface SummaryData {
  total_asn: number;
  total_opd: number;
  avg_usia: number;
  akan_pensiun_3_tahun: number;
  pns: SummaryGroup;
  pppk_full: SummaryGroup;
  pppk_pw: SummaryGroup;
}

interface StatusItem { name: string; value: number; pct: number }
interface GenerasiItem { name: string; value: number }
interface GenerasiByStatusItem {
  status: string;
  BabyBoom: number;
  GenX: number;
  Milenial: number;
  GenZ: number;
}
interface PensiunItem { year: string; total: number; pns?: number; pppk_full?: number; pppk_pw?: number }
interface TopOpdItem { opd: string; total: number }
interface OpdPensiunItem { opd: string; total: number; pensiun3Tahun: number; pctPensiun: number }
interface JabatanPensiunItem {
  jabatan: string; klaster: string; total: number; pensiun: number; pct: number;
  jumlah_opd?: number;              // jumlah OPD induk yang punya jabatan ini
  opd_terbanyak?: string | null;    // OPD induk dengan pensiun terbanyak untuk jabatan ini
  opd_terbanyak_pensiun?: number;   // pensiun di OPD tersebut
  opd_terbanyak_total?: number;     // pemangku jabatan ini di OPD tersebut
}
interface JabatanPensiunData {
  tahun_awal: number;
  tahun_akhir: number;
  urut?: "pct" | "jumlah"; // dasar pengurutan dari backend
  min_pemangku?: number;   // batas minimal pemangku jabatan (hanya saat urut = pct)
  total_pensiun: number; // seluruh PNS yang pensiun pada rentang tahun (semua jabatan)
  top_pensiun: number;   // jumlah pensiun pada jabatan-jabatan yang ditampilkan (top N)
  items: JabatanPensiunItem[];
}
interface EselonRiskItem { eselon: string; jumlah: number; label: string }
interface OpdRiskItem {
  id: number;
  nama: string;
  total: number;
  rataUsia: number;
  pctTua: number;
  pctS1: number;
  skor: number;
  kategori: string;
  detail: string;
}

interface DashboardData {
  summary: SummaryData;
  status: StatusItem[];
  generasi: GenerasiItem[];
  generasi_by_status: GenerasiByStatusItem[];
  pensiun: PensiunItem[];
  top_opd: TopOpdItem[];
  opd_pensiun?: OpdPensiunItem[];
  jabatan_pensiun?: JabatanPensiunData;
  eselon_risk: EselonRiskItem[];
  opd_risk: OpdRiskItem[];
}

// ── Tipe data untuk insight hasil AI (backend: GET /api/insights) ─────────────
interface AiInsightItem { level: "critical" | "warning" | "info"; text: string }
interface AiInsightsResponse {
  headline: string;
  insights: AiInsightItem[];
  generated_at: string;
  cached: boolean;
  stale?: boolean;
  stale_reason?: string;
}

// ── Palet warna turunan (biar konsisten dgn styling lama tanpa perlu field
//    "color" dari backend) ───────────────────────────────────────────────────
function statusColor(name: string): string {
  const n = name.toLowerCase();
  if (n.includes("paruh") || n.includes("pw")) return PALETTE.purple; // PPPK Paruh Waktu / "PPPK PW"
  if (n.includes("pppk")) return PALETTE.teal;
  if (n === "cpns") return PALETTE.neutral;
  return PALETTE.blue; // PNS / default
}

function generasiColor(name: string): string {
  switch (name) {
    case "BabyBoom": return PALETTE.amber;
    case "GenX": return PALETTE.blue;
    case "Milenial": return PALETTE.teal;
    case "GenZ": return PALETTE.purple;
    default: return PALETTE.blue;
  }
}

// Chart "Jabatan dengan Proporsi Pensiun Tertinggi": panjang batang = persen
// pemangku yang pensiun. Batang diberi warna amber ("perlu perhatian") jika
// separuh atau lebih pemangku jabatan itu pensiun dalam 5 tahun, selain itu biru.
const JABATAN_KRITIS_PCT = 50;

// 50.8 -> "50,8" (format persen Indonesia)
const fmtPct = (n: number): string => n.toFixed(1).replace(".", ",");

// ── Generator Insight (rule-based, dari data live — tanpa panggilan AI/LLM) ────
// Semua insight di bawah dihitung langsung dari DashboardData yang sudah
// diambil dari /api/dashboard. Tidak butuh API key atau endpoint tambahan:
// begitu backend punya data, insight-insight ini otomatis berubah mengikuti
// data terbaru. Kalau nanti mau upgrade ke narasi generated-AI, tinggal
// tambah 1 insight baru dari endpoint /api/insights tanpa mengubah yang lain.
type InsightLevel = "critical" | "warning" | "info";
interface Insight { level: InsightLevel; text: React.ReactNode }

const LEVEL_STYLE: Record<InsightLevel, { mark: string; color: string }> = {
  critical: { mark: "●", color: "text-red-400" },
  warning: { mark: "▲", color: "text-amber-400" },
  info: { mark: "→", color: "text-blue-400" },
};

// Teks AI menandai informasi penting dengan **...**; di sini diubah jadi
// bold putih (tanpa warna lain). Penanda yang tidak berpasangan dibuang.
function renderBold(text: string): React.ReactNode {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) =>
    i % 2 === 1
      ? <strong key={i} className="text-white font-bold">{part}</strong>
      : part.replace(/\*\*/g, ""),
  );
}

function buildInsights(data: DashboardData): Insight[] {
  const { summary, generasi, pensiun, eselon_risk } = data;
  const insights: Insight[] = [];

  // 1) Urgensi gelombang pensiun 3 tahun ke depan, relatif terhadap total ASN
  const pensiunPct = summary.total_asn ? (summary.akan_pensiun_3_tahun / summary.total_asn) * 100 : 0;
  if (summary.akan_pensiun_3_tahun > 0) {
    insights.push({
      level: pensiunPct >= 8 ? "critical" : "warning",
      text: (
        <>
          <span className="text-white font-bold">
            {fmt(summary.akan_pensiun_3_tahun)} ASN ({pensiunPct.toFixed(1).replace(".", ",")}%)
          </span>{" "}
          akan memasuki BUP dalam 3 tahun ke depan, sehingga perencanaan rekrutmen dan alih
          pengetahuan (knowledge transfer) perlu dimulai dari sekarang, bukan menunggu tahun puncak pensiun.
        </>
      ),
    });
  }

  // 2) Tahun puncak pensiun
  const highestPensiunYear = pensiun.reduce(
    (max, cur) => (cur.total > (max?.total ?? -1) ? cur : max),
    null as PensiunItem | null
  );
  if (highestPensiunYear) {
    insights.push({
      level: "warning",
      text: (
        <>
          <span className="text-white font-bold">
            {fmt(highestPensiunYear.total)} ASN diproyeksikan pensiun pada {highestPensiunYear.year}
          </span>{", "}
          periode dengan proyeksi pensiun tertinggi berdasarkan data saat ini.
        </>
      ),
    });
  }

  // 3) Jabatan struktural paling berisiko kosong (BUP ≤ 2 tahun) — diambil dari
  //    jumlah tertinggi di eselon_risk, tidak hardcode ke label tertentu, supaya
  //    tetap benar walau susunan data eselon berubah.
  const topEselonRisk = [...eselon_risk].sort((a, b) => b.jumlah - a.jumlah)[0];
  if (topEselonRisk && topEselonRisk.jumlah > 0) {
    insights.push({
      level: "critical",
      text: (
        <>
          <span className="text-white font-bold">
            {fmt(topEselonRisk.jumlah)} pejabat {topEselonRisk.label} ({topEselonRisk.eselon})
          </span>{" "}
          mendekati BUP dalam ≤2 tahun, jabatan struktural yang tidak bisa diisi PPPK, sehingga kaderisasi
          harus dimulai segera agar tidak terjadi kekosongan jabatan yang berdampak pada layanan publik.
        </>
      ),
    });
  }

  // 4) Komposisi generasi: Milenial dominan vs Gen X yang paling banyak menduduki
  //    jabatan struktural dan akan lebih dulu pensiun.
  const milenial = generasi.find(g => g.name === "Milenial");
  const milenialPct = milenial && summary.total_asn ? (milenial.value / summary.total_asn) * 100 : null;
  if (milenialPct !== null) {
    insights.push({
      level: "info",
      text: (
        <>
          Milenial mendominasi komposisi ({milenialPct.toFixed(1).replace(".", ",")}%), namun Generasi X
          akan lebih dulu menghadapi gelombang pensiun, sehingga kaderisasi perlu disiapkan sebelum
          tenaga senior berkurang.
        </>
      ),
    });
  }

  // 5) Jabatan dengan proporsi pensiun tertinggi (pensiun PNS). Diurutkan
  //    berdasarkan persen pemangku yang pensiun (bukan jumlah absolut), supaya
  //    jabatan kecil yang hampir habis pemangkunya tidak tertutup guru.
  const jp = data.jabatan_pensiun;
  const jabatanItems = jp?.items ?? [];
  const jabatanTop = jabatanItems[0];
  if (jp && jabatanTop && jp.total_pensiun > 0) {
    insights.push({
      level: jabatanTop.pct >= JABATAN_KRITIS_PCT ? "critical" : "warning",
      text: (
        <>
          <span className="text-white font-bold">{jabatanTop.jabatan}</span> adalah jabatan dengan proporsi
          pensiun tertinggi:{" "}
          <span className="text-white font-bold">
            {fmt(jabatanTop.pensiun)} dari {fmt(jabatanTop.total)} pemangku ({fmtPct(jabatanTop.pct)}%)
          </span>{" "}
          memasuki BUP pada {jp.tahun_awal} sampai {jp.tahun_akhir}. Hilangnya pegawai senior di jabatan ini
          perlu diantisipasi lewat kaderisasi dan usulan formasi yang berbasis analisis jabatan.
        </>
      ),
    });

    const sharePct = (jp.top_pensiun * 100) / jp.total_pensiun;
    insights.push({
      level: "info",
      text: (
        <>
          <span className="text-white font-bold">
            {jabatanItems.length} jabatan dengan proporsi pensiun tertinggi mencakup {fmtPct(sharePct)}%
          </span>{" "}
          dari seluruh {fmt(jp.total_pensiun)} PNS yang pensiun pada {jp.tahun_awal} sampai {jp.tahun_akhir}
          {jp.min_pemangku && jp.min_pemangku > 1
            ? ` (hanya jabatan dengan minimal ${fmt(jp.min_pemangku)} pemangku)`
            : ""}
          . Daftar ini bisa dijadikan titik awal perencanaan kebutuhan.
        </>
      ),
    });

    const jabatanKritis = jabatanItems.filter(j => j.pct >= JABATAN_KRITIS_PCT);
    if (jabatanKritis.length > 0) {
      insights.push({
        level: "warning",
        text: (
          <>
            Pada{" "}
            <span className="text-white font-bold">
              {jabatanKritis.map(j => j.jabatan).join(", ")}
            </span>
            , separuh lebih pemangku jabatan akan pensiun dalam 5 tahun, sehingga tenaga berpengalaman di
            jabatan tersebut berisiko hilang hampir bersamaan.
          </>
        ),
      });
    }
  }

  return insights;
}

// ── Beranda Page ──────────────────────────────────────────────────────────────

const BerandaPage = ({ onNav }: { onNav: (id: string) => void }) => {
  const [data, setData] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isExporting, setIsExporting] = useState(false);

  // ── Insight AI (Gemini, di-cache di database backend) ──
  // Dipisah dari loadDashboard supaya kartu chart tetap tampil cepat
  // walau insight AI-nya masih loading (atau gagal).
  const [aiInsights, setAiInsights] = useState<AiInsightItem[] | null>(null);
  const [aiHeadline, setAiHeadline] = useState<string | null>(null);
  const [aiLoading, setAiLoading] = useState(true);
  const [aiGeneratedAt, setAiGeneratedAt] = useState<string | null>(null);
  const [aiStale, setAiStale] = useState(false);
  const [aiStaleReason, setAiStaleReason] = useState<string | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);

  // Ref ke tiap blok visual di halaman ini, dipakai untuk "difoto" langsung
  // ke gambar saat diekspor ke PDF (lihat handleExportLaporan di bawah),
  // supaya laporan PDF-nya identik dengan tampilan dashboard di layar.
  const heroRef = useRef<HTMLElement>(null);
  const row1Ref = useRef<HTMLElement>(null);
  const row2Ref = useRef<HTMLElement>(null);
  const row3Ref = useRef<HTMLElement>(null);
  const insightRef = useRef<HTMLElement>(null);

  const loadDashboard = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE_URL}/api/dashboard`);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `Gagal memuat data (HTTP ${res.status})`);
      }
      const json: DashboardData = await res.json();
      setData(json);
    } catch (err: any) {
      setError(err?.message || "Tidak dapat terhubung ke server.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDashboard();
  }, []);

  // ── Insight AI ──
  // Backend yang memutuskan generate baru atau pakai cache (berdasarkan
  // apakah data ASN berubah sejak insight terakhir dibuat) — di sini
  // cukup panggil endpoint-nya. force_refresh=true dipakai saat pengguna
  // menekan tombol refresh manual.
  const loadAiInsights = async (forceRefresh = false) => {
    setAiLoading(true);
    setAiError(null);
    try {
      const url = `${API_BASE_URL}/api/insights${forceRefresh ? "?force_refresh=true" : ""}`;
      const res = await fetch(url);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.detail || `Gagal memuat insight AI (HTTP ${res.status})`);
      }
      const json: AiInsightsResponse = await res.json();
      setAiInsights(json.insights);
      setAiHeadline(json.headline || null);
      setAiGeneratedAt(json.generated_at);
      setAiStale(!!json.stale);
      setAiStaleReason(json.stale_reason || null);
    } catch (err: any) {
      setAiError(err?.message || "Tidak dapat memuat insight AI.");
    } finally {
      setAiLoading(false);
    }
  };

  useEffect(() => {
    loadAiInsights();
  }, []);

  // ── Ekspor laporan PDF ──
  // Mengambil "foto" dari hero, tiap baris chart, dan kartu insight yang
  // sedang tampil di layar, lalu menyusunnya jadi PDF rapi multi-halaman
  // lengkap dengan header/footer. Karena sumbernya langsung DOM yang sudah
  // dirender, hasil PDF akan sama persis dengan tampilan Beranda saat ini.
  const handleExportLaporan = async () => {
    if (!data || isExporting) return;
    setIsExporting(true);
    try {
      await exportBerandaToPdf(
        {
          hero: heroRef.current,
          row1: row1Ref.current,
          row2: row2Ref.current,
          row3: row3Ref.current,
          insight: insightRef.current,
        },
        {
          reportTitle: "Laporan Dashboard Kepegawaian ASN",
          reportSubtitle: "Provinsi Jawa Timur",
          summaryLine: `Total ${fmt(data.summary.total_asn)} ASN terdaftar di ${data.summary.total_opd} OPD`,
        }
      );
    } catch (err) {
      console.error("Gagal mengekspor laporan PDF:", err);
      alert("Gagal membuat PDF laporan. Silakan coba lagi.");
    } finally {
      setIsExporting(false);
    }
  };

  // ── Loading state ──
  if (loading) {
    return (
      <div className="p-6 flex flex-col items-center justify-center gap-3 min-h-[60vh]">
        <Loader2 size={28} className="animate-spin text-blue-500" />
        <p className="text-sm text-gray-500">Memuat dashboard...</p>
      </div>
    );
  }

  // ── Error state ──
  if (error || !data) {
    return (
      <div className="p-6 flex flex-col items-center justify-center gap-3 min-h-[60vh] text-center">
        <AlertTriangle size={28} className="text-red-500" />
        <p className="text-sm font-semibold text-gray-700">Gagal memuat data dashboard</p>
        <p className="text-xs text-gray-400 max-w-md">{error}</p>
        <button
          onClick={loadDashboard}
          className="flex items-center gap-1.5 text-xs font-bold text-blue-600 hover:text-blue-800 bg-blue-50 hover:bg-blue-100 px-3 py-1.5 rounded-lg transition-colors mt-2"
        >
          <RefreshCw size={12} /> Coba lagi
        </button>
      </div>
    );
  }

  const { summary, status, generasi, generasi_by_status, pensiun, jabatan_pensiun, eselon_risk } = data;
  const hasPensiunBreakdown = pensiun.some(d => d.pns !== undefined);

  // CPNS selalu di urutan paling bawah pada chart "Komposisi Generasi per Status"
  // (sort stabil: urutan status lain tetap seperti dari backend).
  const generasiByStatusSorted = [...generasi_by_status].sort(
    (a, b) => Number(a.status === "CPNS") - Number(b.status === "CPNS"),
  );

  // Ringkasan jabatan dengan proporsi pensiun tertinggi (pensiun PNS). `items`
  // sudah terurut dari backend (persen pensiun tertinggi lebih dulu).
  const jabatanItems = jabatan_pensiun?.items ?? [];
  const jabatanTahunAwal = jabatan_pensiun?.tahun_awal ?? 2026;
  const jabatanTahunAkhir = jabatan_pensiun?.tahun_akhir ?? 2030;
  const jabatanTopSharePct =
    jabatan_pensiun && jabatan_pensiun.total_pensiun > 0
      ? (jabatan_pensiun.top_pensiun * 100) / jabatan_pensiun.total_pensiun
      : 0;

  const highestPensiunYear = pensiun.reduce(
    (max, cur) => (cur.total > (max?.total ?? -1) ? cur : max),
    null as PensiunItem | null
  );
  // Jabatan struktural dengan jumlah pejabat mendekati BUP terbanyak (dinamis,
  // tidak hardcode ke label "Pengawas" — mengikuti data eselon_risk apa adanya)
  const topEselonRisk = [...eselon_risk].sort((a, b) => b.jumlah - a.jumlah)[0];

  // Insight kunci: utamakan hasil AI (dari /api/insights, di-cache di database).
  // Selama AI belum selesai loading (atau kalau gagal), tampilkan insight
  // berbasis aturan dari data live (buildInsights()) supaya bagian ini tidak
  // pernah kosong.
  const ruleBasedInsights = buildInsights(data);
  const displayedInsights: Insight[] =
    aiInsights && aiInsights.length > 0
      ? aiInsights.map((ins) => ({ level: ins.level, text: renderBold(ins.text) }))
      : ruleBasedInsights;

  return (
    <div className="p-6 space-y-5">

      {/* ── Hero: Total ASN + KPI Ringkasan ── */}
      <section ref={heroRef} className="relative rounded-2xl overflow-hidden" style={{ background: GRAD.hero }}>
        <div className="absolute inset-0 opacity-[0.06]"
          style={{ backgroundImage: "radial-gradient(circle, white 1px, transparent 1px)", backgroundSize: "24px 24px" }} />
        <div className="relative px-6 py-4">
          {/* Header: label kontekstual kiri, aksi ekspor kanan */}
          <div className="flex items-center justify-between mb-3">
            <p className="text-blue-200 text-xs font-semibold uppercase tracking-widest">Ringkasan Kepegawaian</p>
            <button
              onClick={handleExportLaporan}
              disabled={isExporting}
              data-pdf-ignore="true"
              className="flex items-center gap-1.5 text-[11px] font-bold text-white bg-white/10 hover:bg-white/20 backdrop-blur-sm border border-white/20 px-3 py-1.5 rounded-lg transition-colors disabled:opacity-60 disabled:cursor-wait"
            >
              {isExporting ? (
                <Loader2 size={11} className="animate-spin" />
              ) : (
                <Download size={11} />
              )}
              {isExporting ? "Membuat PDF..." : "Ekspor Laporan"}
            </button>
          </div>

          <div className="flex items-stretch gap-4 flex-wrap">
            {/* Hero content — Total ASN Aktif, langsung di atas background biru */}
            <div className="flex-[1.3] min-w-[260px] flex flex-col justify-between">
              <div>
                <p className="text-blue-300 text-xs font-bold uppercase tracking-widest mb-1">Total ASN Aktif</p>
                <p className="font-black text-white leading-none mb-1.5"
                  style={{ fontSize: "clamp(32px,4vw,44px)", fontFamily: "var(--font-display)", fontVariantNumeric: "tabular-nums" }}>
                  {fmt(summary.total_asn)}
                </p>
                <p className="text-blue-100 text-xs">Pegawai terdaftar di {summary.total_opd} OPD Provinsi Jawa Timur</p>
              </div>
              <div className="mt-3 inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-xs font-semibold text-white border border-white/20 w-fit"
                style={{ background: "rgba(249,115,22,0.25)", backdropFilter: "blur(8px)" }}>
                <span className="w-2 h-2 rounded-full bg-orange-400 flex-shrink-0 animate-pulse" />
                {fmt(summary.akan_pensiun_3_tahun)} pegawai akan memasuki BUP dalam 3 tahun ke depan
              </div>
            </div>

            {/* KPI ringkas — 4 kartu, gaya glass senada dengan tombol Ekspor Laporan.
                Proporsi ditunjukkan lewat bar tipis di bawah angka (bukan badge
                mengambang), supaya lebar kartu terisi dan persentasenya kebaca
                langsung sebagai bagian dari total, bukan angka lepas. */}
            <div className="flex-[2] min-w-[380px] grid grid-cols-2 gap-2.5">
              {[
                { label: "PNS", icon: Users, val: fmt(summary.pns.total), total: summary.total_asn, pct: summary.pns.pct, color: C.blue },
                { label: "PPPK Penuh Waktu", icon: Briefcase, val: fmt(summary.pppk_full.total), total: summary.total_asn, pct: summary.pppk_full.pct, color: C.teal },
                { label: "PPPK Paruh Waktu", icon: Clock, val: fmt(summary.pppk_pw.total), total: summary.total_asn, pct: summary.pppk_pw.pct, color: C.purple },
              ].map(({ label, icon: Icon, val, total, pct, color }) => (
                <div key={label} className="bg-white/10 backdrop-blur-sm border border-white/15 rounded-xl px-3.5 py-2.5">
                  <div className="flex items-center gap-1.5 mb-1">
                    <Icon size={11} className="text-blue-300 flex-shrink-0" />
                    <p className="text-blue-200 text-[11px] font-semibold uppercase tracking-wide truncate">{label}</p>
                  </div>
                  <p className="text-white font-black text-xl leading-none" style={{ fontFamily: "var(--font-display)" }}>{val}</p>
                  <div className="mt-2 h-1 rounded-full bg-white/10 overflow-hidden">
                    <div className="h-full rounded-full" style={{ width: `${pct}%`, backgroundColor: color }} />
                  </div>
                  <p className="text-blue-300 text-[10px] mt-1">
                    {val} dari {fmt(total)} ASN <span className="font-bold text-white/90">({`${pct}`.replace(".", ",")}%)</span>
                  </p>
                </div>
              ))}

              {/* Kartu usia — polanya tetap konsisten (icon, angka, bar) tapi
                  bar-nya jadi skala rentang usia kerja s.d. BUP, dengan
                  penanda posisi rata-rata usia saat ini. */}
              {(() => {
                const usiaMin = 25, usiaBup = 60;
                const posPct = Math.min(100, Math.max(0, ((summary.avg_usia - usiaMin) / (usiaBup - usiaMin)) * 100));
                return (
                  <div className="bg-white/10 backdrop-blur-sm border border-white/15 rounded-xl px-3.5 py-2.5">
                    <div className="flex items-center gap-1.5 mb-1">
                      <Hourglass size={11} className="text-blue-300 flex-shrink-0" />
                      <p className="text-blue-200 text-[11px] font-semibold uppercase tracking-wide truncate">Rata-rata Usia ASN</p>
                    </div>
                    <p className="text-white font-black text-xl leading-none" style={{ fontFamily: "var(--font-display)" }}>
                      {`${summary.avg_usia}`.replace(".", ",")} thn
                    </p>
                    <div className="mt-2 relative h-1 rounded-full bg-white/10 overflow-hidden">
                      <div className="absolute top-1/2 -translate-y-1/2 w-2 h-2 rounded-full border-2 border-slate-900"
                        style={{ left: `calc(${posPct}% - 4px)`, backgroundColor: C.coral }} />
                    </div>
                    <p className="text-blue-300 text-[10px] mt-1">
                      Posisi antara {usiaMin} thn dan BUP {usiaBup} thn
                    </p>
                  </div>
                );
              })()}
            </div>
          </div>
        </div>
      </section>

      {/* ── KOMPOSISI & DISTRIBUSI GENERASI ── */}
      <div className="flex items-center justify-between px-1 [&>*]:!mb-0">
        <SectionTitle>Komposisi &amp; Distribusi Generasi</SectionTitle>
      </div>

      {/* Baris 1: Status Kepegawaian + Komposisi Generasi per Status */}
      <section ref={row1Ref} className="grid grid-cols-2 gap-5">
        <Card>
          <SectionTitle>Status Kepegawaian</SectionTitle>
          <ResponsiveContainer width="100%" height={200}>
            <ReBarChart data={status} layout="vertical" barSize={24} margin={{ top: 8, right: 40, bottom: 4, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#f3f4f6" />
              <XAxis type="number" domain={[0, 'auto']} tick={{ fontSize: 9 }}
                tickFormatter={v => v >= 1000 ? `${(v/1000).toFixed(0)}rb` : `${v}`}
                axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="name" tick={{ fontSize: 9 }} axisLine={false} tickLine={false} width={58}
                tickFormatter={v => v.replace("PPPK Penuh Waktu","PPPK FT").replace("PPPK Paruh Waktu","PPPK PW")} />
              <Tooltip content={<ChartTip />} />
              <Bar dataKey="value" name="Jumlah ASN" radius={[0, 5, 5, 0]}>
                {status.map((d, i) => <Cell key={i} fill={statusColor(d.name)} />)}
                <LabelList dataKey="pct" position="right" formatter={(v: any) => `${v}%`}
                  style={{ fontSize: 10, fontWeight: 700, fill: "#374151" }} />
              </Bar>
            </ReBarChart>
          </ResponsiveContainer>
        </Card>

        <Card>
          <SectionTitle>Komposisi Generasi per Status</SectionTitle>
          <ResponsiveContainer width="100%" height={200}>
            <ReBarChart data={generasiByStatusSorted} layout="vertical" barSize={26} margin={{ top: 16, right: 8, bottom: 4, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#f3f4f6" />
              <Legend verticalAlign="top" align="right" iconType="circle" iconSize={8}
                wrapperStyle={{ fontSize: 10, color: "#6b7280", top: -4 }} />
              <XAxis type="number" domain={[0, 'auto']} tick={{ fontSize: 9 }}
                tickFormatter={v => v >= 1000 ? `${(v/1000).toFixed(0)}rb` : `${v}`}
                axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="status" tick={{ fontSize: 9 }} axisLine={false} tickLine={false} width={58}
                tickFormatter={v => v.replace("PPPK Penuh Waktu","PPPK FT").replace("PPPK Paruh Waktu","PPPK PW")} />
              <Tooltip content={<ChartTip />} />
              <Bar dataKey="BabyBoom" stackId="s" fill={PALETTE.amber}  name="Baby Boomer" />
              <Bar dataKey="GenX"     stackId="s" fill={PALETTE.blue}   name="Generasi X"  />
              <Bar dataKey="Milenial" stackId="s" fill={PALETTE.teal}   name="Milenial"    />
              <Bar dataKey="GenZ"     stackId="s" fill={PALETTE.purple} name="Gen Z" radius={[0,4,4,0]} />
            </ReBarChart>
          </ResponsiveContainer>
        </Card>
      </section>

      {/* Baris 2: Distribusi Generasi (donut) + Proyeksi Pensiun per Tahun */}
      <section ref={row2Ref} className="grid grid-cols-2 gap-5">
        <Card>
          <SectionTitle>Distribusi Generasi (Total)</SectionTitle>
          <div className="flex items-center justify-center gap-6">
            <div style={{ width: "58%", height: 200 }}>
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie data={generasi} cx="50%" cy="50%" innerRadius={46} outerRadius={70} paddingAngle={2} dataKey="value"
                    label={({ cx, cy, midAngle, outerRadius: or, percent }: any) => {
                      const RAD = Math.PI / 180;
                      const r = or + 16;
                      const x = cx + r * Math.cos(-midAngle * RAD);
                      const y = cy + r * Math.sin(-midAngle * RAD);
                      const pctLabel = percent * 100 < 1
                        ? `${(percent * 100).toFixed(1)}%`
                        : `${(percent * 100).toFixed(0)}%`;
                      return (
                        <text x={x} y={y} textAnchor="middle" dominantBaseline="central"
                          style={{ fontSize: 10, fontWeight: 700, fill: "#374151", fontFamily: "var(--font-mono)" }}>
                          {pctLabel}
                        </text>
                      );
                    }}
                    labelLine={false}>
                    {generasi.map((d, i) => <Cell key={i} fill={generasiColor(d.name)} />)}
                  </Pie>
                  <Tooltip formatter={(v: any) => fmt(v)} />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <div className="flex flex-col gap-2 flex-shrink-0">
              {generasi.map((d, i) => (
                <div key={i} className="flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ backgroundColor: generasiColor(d.name) }} />
                  <span className="text-[11px] text-gray-600 whitespace-nowrap">{d.name}: {fmt(d.value)}</span>
                </div>
              ))}
            </div>
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between mb-1">
            <SectionTitle>
              Proyeksi Pensiun per Tahun
            </SectionTitle>
            <div className="flex items-center gap-3">
              <button onClick={() => onNav("pensiun")} className="flex items-center gap-1 text-xs font-bold text-blue-600 hover:text-blue-800 transition-colors">
                Detail <ArrowRight size={11} />
              </button>
            </div>
          </div>
          {/* Legenda: Total + rincian per jenis kepegawaian (rincian hanya muncul bila backend mengirimnya) */}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mb-2">
            {[
              { label: "Total",             color: PENSIUN_LINE.total,     show: true },
              { label: "PNS",               color: PENSIUN_LINE.pns,       show: hasPensiunBreakdown },
              { label: "PPPK Penuh Waktu",  color: PENSIUN_LINE.pppk_full, show: hasPensiunBreakdown },
              { label: "PPPK Paruh Waktu",  color: PENSIUN_LINE.pppk_pw,   show: hasPensiunBreakdown },
            ].filter(l => l.show).map(l => (
              <div key={l.label} className="flex items-center gap-1.5">
                <span className="inline-block w-3 h-0.5 rounded-full" style={{ backgroundColor: l.color }} />
                <span className="text-[10px] text-gray-500">{l.label}</span>
              </div>
            ))}
            {highestPensiunYear && (
              <div className="flex items-center gap-1.5">
                <span className="inline-block w-2.5 h-2.5 rounded-full" style={{ backgroundColor: PENSIUN_LINE.total }} />
                <span className="text-[10px] text-gray-500">Puncak ({highestPensiunYear.year})</span>
              </div>
            )}
          </div>
          <ResponsiveContainer width="100%" height={200}>
            <LineChart data={pensiun.slice(0, 6)} margin={{ top: 12, right: 12, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" strokeOpacity={0.6} />
              <XAxis dataKey="year" tick={{ fontSize: 11 }} axisLine={false} tickLine={false} padding={{ left: 16, right: 16 }} />
              <YAxis tick={{ fontSize: 10 }} axisLine={false} tickLine={false} />
              <Tooltip content={<ChartTip />} cursor={{ stroke: "#cbd5e1", strokeDasharray: "3 3" }} />
              {hasPensiunBreakdown && (
                <>
                  <Line type="monotone" dataKey="pns"       name="PNS"              stroke={PENSIUN_LINE.pns}       strokeWidth={2} dot={{ r: 3 }} activeDot={{ r: 5 }} />
                  <Line type="monotone" dataKey="pppk_full" name="PPPK Penuh Waktu" stroke={PENSIUN_LINE.pppk_full} strokeWidth={2} dot={{ r: 3 }} activeDot={{ r: 5 }} />
                  <Line type="monotone" dataKey="pppk_pw"   name="PPPK Paruh Waktu" stroke={PENSIUN_LINE.pppk_pw}   strokeWidth={2} dot={{ r: 3 }} activeDot={{ r: 5 }} />
                </>
              )}
              <Line
                type="monotone" dataKey="total" name="Total Pensiun"
                stroke={PENSIUN_LINE.total} strokeWidth={2.5}
                // Titik puncak diisi penuh & lebih besar; tahun lain berupa titik berongga.
                dot={(p: any) => {
                  const isPeak = p.payload?.year === highestPensiunYear?.year;
                  return (
                    <circle key={`dot-${p.index}`} cx={p.cx} cy={p.cy} r={isPeak ? 6 : 4}
                      fill={isPeak ? PENSIUN_LINE.total : "#fff"} stroke={PENSIUN_LINE.total} strokeWidth={2} />
                  );
                }}
                activeDot={{ r: 6, fill: PENSIUN_LINE.total, stroke: "#fff", strokeWidth: 2 }}
              />
            </LineChart>
          </ResponsiveContainer>
        </Card>
      </section>

      {/* Baris 3: Jabatan dengan Proporsi Pensiun Tertinggi + Risiko Kekosongan Jabatan Struktural */}
      <section ref={row3Ref} className="grid grid-cols-2 gap-5">
        <Card>
          <SectionTitle>
            Jabatan dengan Proporsi Pensiun Tertinggi (PNS {jabatanTahunAwal}–{jabatanTahunAkhir})
          </SectionTitle>
          {jabatanItems.length === 0 ? (
            <p className="text-xs text-gray-400 py-16 text-center">
              Data jabatan belum tersedia. Pastikan backend sudah diperbarui (GET /api/dashboard/jabatan-pensiun).
            </p>
          ) : (
            <>
              <ResponsiveContainer width="100%" height={Math.max(150, jabatanItems.length * 28 + 24)}>
                <ReBarChart data={jabatanItems} layout="vertical" barSize={14} margin={{ top: 4, left: 0, right: 100, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#f3f4f6" />
                  <XAxis type="number" domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={{ fontSize: 9 }}
                    axisLine={false} tickLine={false} tickFormatter={v => `${v}%`} />
                  <YAxis type="category" dataKey="jabatan" tick={{ fontSize: 9.5 }} axisLine={false} tickLine={false} width={150}
                    tickFormatter={(v: string) => (v.length > 26 ? `${v.slice(0, 25)}…` : v)} />
                  <Tooltip
                    cursor={{ fill: "#f8fafc" }}
                    content={({ active, payload }: any) => {
                      if (!active || !payload?.length) return null;
                      const d: JabatanPensiunItem = payload[0].payload;
                      return (
                        <div className="bg-white border border-gray-200 rounded-lg shadow-md px-3 py-2 text-xs">
                          <p className="font-bold text-gray-800 mb-1">{d.jabatan}</p>
                          <p className="text-gray-500 mb-1">Klaster: {d.klaster}</p>
                          <p className="text-gray-600">Pemangku jabatan (PNS): <b>{fmt(d.total)}</b></p>
                          <p className="text-gray-600">
                            Pensiun {jabatanTahunAwal}–{jabatanTahunAkhir}: <b>{fmt(d.pensiun)}</b> orang ({fmtPct(d.pct)}%)
                          </p>
                          {d.opd_terbanyak && (
                            <p className="text-gray-600 mt-1 pt-1 border-t border-gray-100 max-w-[240px]">
                              {d.jumlah_opd === 1
                                ? <>OPD: <b>{d.opd_terbanyak}</b></>
                                : <>
                                    Tersebar di <b>{fmt(d.jumlah_opd ?? 0)}</b> OPD. Pensiun terbanyak di{" "}
                                    <b>{d.opd_terbanyak}</b> ({fmt(d.opd_terbanyak_pensiun ?? 0)} dari {fmt(d.opd_terbanyak_total ?? 0)} pemangku)
                                  </>}
                            </p>
                          )}
                        </div>
                      );
                    }}
                  />
                  <Bar dataKey="pct" name={`% pemangku pensiun ${jabatanTahunAwal}–${jabatanTahunAkhir}`} radius={[0, 4, 4, 0]}>
                    {jabatanItems.map((d, i) => (
                      <Cell key={i} fill={d.pct >= JABATAN_KRITIS_PCT ? PALETTE.amber : PALETTE.blue} />
                    ))}
                    <LabelList
                      content={(p: any) => {
                        const d = jabatanItems[p.index];
                        if (!d) return null;
                        return (
                          <text x={p.x + p.width + 6} y={p.y + p.height / 2} dominantBaseline="central"
                            style={{ fontSize: 10, fontWeight: 600, fill: "#475569" }}>
                            {fmtPct(d.pct)}%
                            <tspan style={{ fontWeight: 400, fill: "#94a3b8" }}> · {fmt(d.pensiun)} orang</tspan>
                          </text>
                        );
                      }}
                    />
                  </Bar>
                </ReBarChart>
              </ResponsiveContainer>
              <div className="flex items-center gap-4 mt-2 justify-center">
                <div className="flex items-center gap-1.5">
                  <span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: PALETTE.blue }} />
                  <span className="text-[10px] text-gray-500">Kurang dari {JABATAN_KRITIS_PCT}% pemangku pensiun</span>
                </div>
                <div className="flex items-center gap-1.5">
                  <span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: PALETTE.amber }} />
                  <span className="text-[10px] text-gray-500">{JABATAN_KRITIS_PCT}% atau lebih pemangku pensiun</span>
                </div>
              </div>
              {!!jabatan_pensiun?.min_pemangku && jabatan_pensiun.min_pemangku > 1 && (
                <p className="text-[10px] text-gray-400 text-center mt-1">
                  Hanya jabatan dengan minimal {fmt(jabatan_pensiun.min_pemangku)} pemangku.
                </p>
              )}
            </>
          )}
        </Card>

        <Card>
          <SectionTitle>
            Risiko Kekosongan Jabatan Struktural (BUP ≤ 2 Tahun)
          </SectionTitle>
          <ResponsiveContainer width="100%" height={200}>
            <ReBarChart data={eselon_risk} layout="vertical" barSize={24} margin={{ top: 8, left: 0, right: 48 }}>
              <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#f3f4f6" />
              <XAxis type="number" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} />
              <YAxis type="category" dataKey="eselon" tick={{ fontSize: 10 }} axisLine={false} tickLine={false} width={72} />
              <Tooltip content={<ChartTip />} />
              <Bar dataKey="jumlah" name="Pejabat mendekati BUP" radius={[0, 4, 4, 0]}>
                {eselon_risk.map((_, i) => (
                  <Cell key={i} fill={i === 0 ? PALETTE.amber : PALETTE.blue} />
                ))}
              </Bar>
            </ReBarChart>
          </ResponsiveContainer>
        </Card>
      </section>

  

      {/* ── REKOMENDASI AI & INSIGHT UTAMA ── */}
      {/* Paragraf "Rekomendasi AI" dan "Insight Kunci" dihasilkan LLM lewat
          GET /api/insights (di-cache di database backend, hanya generate ulang
          kalau data ASN berubah), dan hanya memakai data yang tampil di Beranda.
          buildInsights() jadi fallback: dipakai selama insight AI masih loading
          atau kalau endpoint-nya gagal, supaya bagian ini tidak pernah kosong. */}
      <section ref={insightRef} className="space-y-3">
        <h2 className="text-sm font-black text-gray-700 uppercase tracking-widest flex items-center gap-2">
          <Bot size={14} className="text-blue-500" />
          Rekomendasi &amp; Insight Utama
        </h2>
        <div className="flex items-start gap-4 bg-slate-800 rounded-2xl p-5">
          <div className="w-9 h-9 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5" style={{ background: GRAD.blue }}>
            <Bot size={16} className="text-white" />
          </div>
          <div className="flex-1 space-y-3">
            <div>
              <p className="text-white text-sm font-bold mb-1.5">Rekomendasi AI</p>
              <p className="text-white text-sm leading-relaxed">
                {aiHeadline ? (
                  // Headline dari Gemini (GET /api/insights), sudah merujuk data
                  // dashboard terbaru — dipakai selama tersedia.
                  renderBold(aiHeadline)
                ) : (
                  // Fallback: dirakit dari data live selama headline AI belum ada
                  // (masih loading pertama kali, atau endpoint /api/insights gagal
                  // total tanpa ada cache lama sama sekali).
                  <>
                    Dari {fmt(summary.total_asn)} ASN,{" "}
                    <span className="text-white font-bold">{fmt(summary.akan_pensiun_3_tahun)} pegawai</span> akan memasuki BUP dalam 3 tahun ke depan
                    {highestPensiunYear ? `, dengan puncak pensiun pada ${highestPensiunYear.year} (${fmt(highestPensiunYear.total)} pegawai)` : ""}.
                    {jabatanItems[0] && (
                      <>
                        {" "}Di antara PNS, <span className="text-white font-bold">{jabatanItems[0].jabatan}</span> memiliki proporsi
                        pensiun tertinggi ({fmtPct(jabatanItems[0].pct)}% pemangkunya memasuki BUP pada {jabatanTahunAwal} sampai {jabatanTahunAkhir}).
                      </>
                    )}
                    {" "}Prioritaskan kaderisasi dan alih pengetahuan
                    {topEselonRisk ? `, terutama untuk ${fmt(topEselonRisk.jumlah)} pejabat ${topEselonRisk.label} (${topEselonRisk.eselon}) yang akan memasuki BUP dalam 2 tahun` : ""}.
                  </>
                )}
              </p>
            </div>
            <div className="border-t border-slate-700 pt-3">
              <div className="flex items-center justify-between mb-2">
                <p className="text-slate-400 text-[11px] font-bold uppercase tracking-wider">Insight Kunci</p>
                <div className="flex items-center gap-2">
                  {aiGeneratedAt && !aiLoading && (
                    <span className="text-slate-500 text-[10px]">
                      {aiStale && (
                        <span className="text-amber-400/80 mr-1" title={aiStaleReason || aiError || "Layanan AI sedang gangguan, menampilkan hasil terakhir yang tersimpan"}>
                          (belum terbaru)
                        </span>
                      )}
                      Diperbarui AI{" "}
                      {new Date(aiGeneratedAt).toLocaleString("id-ID", {
                        dateStyle: "medium",
                        timeStyle: "short",
                      })}
                    </span>
                  )}
                  <button
                    onClick={() => loadAiInsights(true)}
                    disabled={aiLoading}
                    title="Generate ulang insight AI"
                    className="text-slate-400 hover:text-white transition-colors disabled:opacity-40 disabled:cursor-wait"
                  >
                    <RefreshCw size={11} className={aiLoading ? "animate-spin" : ""} />
                  </button>
                </div>
              </div>
              {displayedInsights.length > 0 ? (
                <ul className="space-y-2">
                  {displayedInsights.map((ins, i) => {
                    const { mark, color } = LEVEL_STYLE[ins.level];
                    return (
                      <li key={i} className="flex items-start gap-2.5 text-white text-sm">
                        <span className={`${color} font-bold flex-shrink-0 mt-0.5`}>{mark}</span>
                        <span>{ins.text}</span>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="text-slate-400 text-sm italic">Belum cukup data untuk menghasilkan insight.</p>
              )}
              {aiError && (
                <p className="text-amber-400/80 text-[11px] mt-2 italic">
                  Insight AI belum tersedia ({aiError}) — menampilkan insight berbasis aturan sementara.
                </p>
              )}
            </div>
          </div>
        </div>
      </section>

    </div>
  );
};

export default BerandaPage;
