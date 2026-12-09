import React, { useState, useEffect } from "react";
import {
  Search, Download, Info, ChevronUp, ChevronDown, Shield, Layers,
  AlertTriangle, ClipboardList, Loader2,
} from "lucide-react";
import { C, GRAD, fmt } from "../lib/constants";
import { Card, SectionTitle, PageHeader } from "../lib/ui";

const PAGE_SIZE = 10;

type Kategori = "Kritis" | "Waspada" | "Aman";
type JabatanBadge = "Str" | "Fun" | "Pel" | "Lainnya";

interface JabatanRisiko { badge: JabatanBadge; nama: string; jumlah: number }

interface OpdRow {
  id: number;
  nama: string;
  total_asn: number;
  rata_usia: number;
  pensiun_0_6: number;
  pensiun_6_12: number;
  pensiun_12_bulan: number;
  pensiun_12_bulan_pct: number;

  skor_komposit: number;
  kategori: Kategori;

  skor_struktural: number;
  kategori_struktural: Kategori;
  jumlah_struktural_kosong_12bln: number;

  skor_fungsional: number;
  kategori_fungsional: Kategori;
  perlu_perhatian: boolean;

  // Empat indikator kerawanan (persen mentah) + kerawanan = rata-rata keempatnya; skor = 100 - kerawanan
  indikator: { pensiun_1th: number; pensiun_5th: number; struktural: number; generasi: number };
  kerawanan: number;
  detail_skor: {
    pensiun_1th_n: number; pensiun_5th_n: number; struktural_total: number; struktural_pensiun: number;
    fungsional_total?: number; fungsional_pensiun?: number;   // ada setelah opd_service.py diperbarui
  };
  // Sektor prioritas (masukan mentor): Pendidikan dan Kesehatan
  sektor?: "Pendidikan" | "Kesehatan" | "Lainnya";
  sektor_prioritas?: boolean;
  komposisi_generasi: { baby_boom: number; gen_x: number; milenial: number; gen_z: number };
  jabatan_berisiko: { "0-6": JabatanRisiko[]; "6-12": JabatanRisiko[] };
  tanggal_acuan?: string;
}

// Kategori ditentukan backend berdasarkan POSISI antar OPD (_kategori_posisi di opd_service.py):
// sepertiga skor terendah = Kelompok Bawah (kode: Kritis), tengah = Kelompok Tengah (Waspada), tertinggi = Kelompok Atas (Aman)
const kategoriColor = (k: Kategori) =>
  k === "Kritis" ? C.coral : k === "Waspada" ? C.amber : C.teal;

// Nilai "Kritis"/"Waspada"/"Aman" dari backend tetap dipakai sebagai kode internal (filter, Simulator Formasi).
// Yang tampil ke pengguna memakai istilah netral, karena kategorinya PERINGKAT RELATIF, bukan nilai mutlak.
const LABEL_KATEGORI: Record<Kategori, string> = {
  Kritis: "Kelompok Bawah",
  Waspada: "Kelompok Tengah",
  Aman: "Kelompok Atas",
};
const DESKRIPSI_KATEGORI: Record<Kategori, string> = {
  Kritis: "Kelompok Bawah: sepertiga OPD dengan skor terendah dibandingkan OPD lainnya.",
  Waspada: "Kelompok Tengah: sepertiga OPD di tengah peringkat.",
  Aman: "Kelompok Atas: sepertiga OPD dengan skor tertinggi.",
};
const KATEGORI_BADGE_CLS: Record<Kategori, string> = {
  Kritis: "bg-orange-100 text-orange-600",
  Waspada: "bg-amber-100 text-amber-600",
  Aman: "bg-teal-50 text-teal-600",
};
const KategoriBadge = ({ status }: { status: Kategori }) => (
  <span title={DESKRIPSI_KATEGORI[status]}
    className={`inline-flex items-center text-xs font-bold px-2.5 py-0.5 rounded-full cursor-help whitespace-nowrap ${KATEGORI_BADGE_CLS[status]}`}>
    {LABEL_KATEGORI[status]}
  </span>
);

const JENIS_LABEL: Record<JabatanBadge, string> = {
  Str: "Struktural", Fun: "Fungsional", Pel: "Pelaksana", Lainnya: "Lainnya",
};
const JENIS_STYLE: Record<JabatanBadge, string> = {
  Str: "bg-red-50 text-red-700 border border-red-200",
  Fun: "bg-blue-50 text-blue-700 border border-blue-200",
  Pel: "bg-gray-100 text-gray-600 border border-gray-200",
  Lainnya: "bg-gray-100 text-gray-600 border border-gray-200",
};

// Angka desimal pakai koma (kebiasaan baca di Indonesia): 51.4 -> "51,4"
const fmtDes = (n: number | string) =>
  Number(n).toLocaleString("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

// Unduh data tabel sebagai file yang bisa dibuka Excel (CSV, pemisah titik koma, angka berkoma).
// Tanpa library tambahan. Baris "sep=;" + BOM supaya Excel Indonesia membaca kolom & huruf dengan benar.
const sel = (v: string | number) => {
  const t = String(v).replace(/"/g, '""');
  return /[;"\n]/.test(t) ? `"${t}"` : t;
};
const unduhExcel = (rows: OpdRow[]) => {
  const header = [
    "Nama OPD", "Sektor", "Total ASN", "Rata-rata Usia (tahun)", "Pensiun 0-6 Bulan", "Pensiun 6-12 Bulan",
    "Pensiun <=12 Bulan (orang)", "Pensiun <=12 Bulan (%)",
    "Skor Ketahanan (Keseluruhan)", "Kelompok Keseluruhan",
    "Skor Jabatan Struktural", "Kelompok Struktural", "Jabatan Struktural Berisiko Kosong",
    "Skor Jabatan Fungsional", "Kelompok Fungsional",
  ];
  const baris = rows.map(o => [
    o.nama, o.sektor ?? "Lainnya", o.total_asn, fmtDes(o.rata_usia), o.pensiun_0_6, o.pensiun_6_12,
    o.pensiun_12_bulan, fmtDes(o.pensiun_12_bulan_pct),
    fmtDes(o.skor_komposit), LABEL_KATEGORI[o.kategori],
    fmtDes(o.skor_struktural), LABEL_KATEGORI[o.kategori_struktural], o.jumlah_struktural_kosong_12bln,
    fmtDes(o.skor_fungsional), LABEL_KATEGORI[o.kategori_fungsional],
  ]);
  const isi = ["sep=;", header.map(sel).join(";"), ...baris.map(r => r.map(sel).join(";"))].join("\r\n");
  const blob = new Blob(["\uFEFF" + isi], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "perbandingan-antar-opd-agustus-2026.csv";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
};

// Empat indikator kerawanan, semuanya PERSEN MENTAH tanpa pengali.
// Rumus HARUS sama dengan _hitung_sub_skor() di opd_service.py.
const INDIKATOR: { key: keyof OpdRow["indikator"]; label: string; warna: string }[] = [
  { key: "pensiun_1th", label: "Pensiun dalam 1 tahun",                    warna: C.coral },
  { key: "pensiun_5th", label: "Pensiun dalam 5 tahun",                    warna: C.amber },
  { key: "struktural",  label: "Pejabat struktural pensiun dalam 1 tahun", warna: C.blue },
  { key: "generasi",    label: "Ketimpangan komposisi generasi",           warna: C.teal },
];

const keteranganIndikator = (key: keyof OpdRow["indikator"], o: OpdRow): string => {
  const d = o.detail_skor;
  switch (key) {
    case "pensiun_1th":
      return `${fmt(d.pensiun_1th_n)} dari ${fmt(o.total_asn)} pegawai`;
    case "pensiun_5th":
      return `${fmt(d.pensiun_5th_n)} dari ${fmt(o.total_asn)} pegawai`;
    case "struktural":
      return d.struktural_total === 0
        ? "Tidak ada pejabat struktural (dihitung 0%)"
        : `${d.struktural_pensiun} dari ${d.struktural_total} pejabat struktural`;
    case "generasi":
      return "Persentase pegawai yang komposisi generasinya perlu bergeser agar sama dengan komposisi acuan";
    default:
      return "";
  }
};

// Peringkat: 1 = skor terendah (paling rawan)
const rankOf = (data: OpdRow[], skor: number, getSkor: (o: OpdRow) => number) =>
  data.filter(x => getSkor(x) < skor).length + 1;

// Rentang skor tiap kategori (supaya jelas bahwa Kelompok Bawah/Tengah/Atas itu POSISI relatif, bukan nilai mutlak)
const rentangKategori = (data: OpdRow[], getSkor: (o: OpdRow) => number, getKat: (o: OpdRow) => Kategori) => {
  const hasil: Partial<Record<Kategori, { min: number; max: number }>> = {};
  for (const o of data) {
    const k = getKat(o);
    const v = getSkor(o);
    const r = hasil[k];
    hasil[k] = r ? { min: Math.min(r.min, v), max: Math.max(r.max, v) } : { min: v, max: v };
  }
  return hasil;
};
const fmtRentang = (r?: { min: number; max: number }) =>
  r ? (r.min === r.max ? fmtDes(r.min) : `${fmtDes(r.min)}–${fmtDes(r.max)}`) : "";

// Diagram batang peringkat: tiap batang = satu OPD, diurutkan dari paling rawan (kiri) ke paling aman (kanan).
// Tinggi batang = skor (0-100), warna = kategori. Batang bertanda ▼ = OPD yang sedang dibuka.
const SebaranBar = ({ data, getSkor, getKategori, currentId, tinggi = 40, zona = false }: {
  data: OpdRow[];
  getSkor: (o: OpdRow) => number;
  getKategori: (o: OpdRow) => Kategori;
  currentId?: number | null;
  tinggi?: number;
  zona?: boolean; // tampilkan label kelompok Bawah/Tengah/Atas di bawah batang
}) => {
  if (data.length === 0) return null;
  const urut = [...data].sort((a, b) => getSkor(a) - getSkor(b) || a.nama.localeCompare(b.nama));
  const jumlah: Record<Kategori, number> = { Kritis: 0, Waspada: 0, Aman: 0 };
  urut.forEach(o => { jumlah[getKategori(o)] += 1; });
  const min = getSkor(urut[0]);
  const max = getSkor(urut[urut.length - 1]);
  const adaTerpilih = currentId != null;
  return (
    <div>
      <div className="flex items-end gap-px pt-4" style={{ height: tinggi + 16 }}>
        {urut.map(o => {
          const aktif = o.id === currentId;
          const warna = kategoriColor(getKategori(o));
          return (
            <div key={o.id} title={`${o.nama}: ${fmtDes(getSkor(o))}`}
              className="relative flex-1 rounded-t-sm"
              style={{
                height: Math.max(3, (getSkor(o) / 100) * tinggi),
                backgroundColor: warna,
                opacity: adaTerpilih && !aktif ? 0.3 : 1,
                boxShadow: aktif ? "0 0 0 1.5px #111827" : undefined,
              }}>
              {aktif && (
                <span className="absolute -top-3.5 left-1/2 -translate-x-1/2 text-[10px] leading-none font-bold text-gray-900">▼</span>
              )}
            </div>
          );
        })}
      </div>
      {zona && (
        <div className="flex gap-px mt-1">
          {(["Kritis", "Waspada", "Aman"] as Kategori[]).filter(k => jumlah[k] > 0).map(k => (
            <div key={k} className="text-[10px] font-semibold pt-0.5 truncate"
              style={{ flex: jumlah[k], color: kategoriColor(k), borderTop: `2px solid ${kategoriColor(k)}` }}>
              {LABEL_KATEGORI[k]} ({jumlah[k]} OPD)
            </div>
          ))}
        </div>
      )}
      <div className="flex justify-between text-[10px] text-gray-400 mt-1">
        <span>←Skor terendah (skor {fmtDes(min)})</span>
        <span>Skor tertinggi (skor {fmtDes(max)}) →</span>
      </div>
    </div>
  );
};

function buildAlasan(o: OpdRow): string {
  return o.jumlah_struktural_kosong_12bln > 0
    ? `${o.jumlah_struktural_kosong_12bln} jabatan struktural berisiko kosong dalam 12 bulan`
    : "Tidak ada jabatan struktural yang berisiko kosong";
}

// ── Fetch hook ─────────────────────────────────────────────────────────────

function usePerbandinganOpd() {
  const [data, setData] = useState<OpdRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetch("/api/perbandingan-opd", { cache: "no-store" })
      .then(res => {
        if (!res.ok) throw new Error(`Gagal memuat data (status ${res.status})`);
        return res.json();
      })
      .then((json: OpdRow[]) => { if (!cancelled) setData(json); })
      .catch(err => { if (!cancelled) setError(err.message || "Gagal memuat data"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  return { data, loading, error };
}

const LoadingState = () => (
  <div className="flex items-center justify-center gap-2 py-20 text-gray-400">
    <Loader2 size={18} className="animate-spin" />
    <span className="text-sm">Memuat data OPD...</span>
  </div>
);

const ErrorState = ({ message }: { message: string }) => (
  <div className="flex items-center gap-3 bg-red-50 border border-red-200 rounded-2xl px-4 py-3 text-sm text-red-700">
    <AlertTriangle size={16} className="flex-shrink-0" />
    <span>Gagal memuat data: {message}. Pastikan backend berjalan dan endpoint /api/perbandingan-opd bisa diakses.</span>
  </div>
);

const ThresholdLegend = ({ data, getSkor = (o: OpdRow) => o.skor_komposit, getKategori = (o: OpdRow) => o.kategori }: {
  data?: OpdRow[];
  getSkor?: (o: OpdRow) => number;
  getKategori?: (o: OpdRow) => Kategori;
}) => {
  const r = data && data.length ? rentangKategori(data, getSkor, getKategori) : {};
  const rentang = (k: Kategori) => (r[k] ? `, skor ${fmtRentang(r[k])}` : "");
  return (
    <div className="flex items-center gap-4 flex-wrap px-1 py-2 text-[11px] text-gray-500">
      <span className="font-semibold text-gray-600">Dibanding OPD lain:</span>
      <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: C.coral }} />Kelompok Bawah = sepertiga OPD dengan skor terendah{rentang("Kritis")}</span>
      <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: C.amber }} />Kelompok Tengah = sepertiga OPD dengan skor menengah{rentang("Waspada")}</span>
      <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: C.teal }} />Kelompok Atas = sepertiga OPD dengan skor tertinggi{rentang("Aman")}</span>
    </div>
  );
};

// Penanda sektor prioritas (Pendidikan / Kesehatan). Sektor lain tidak diberi tanda.
const SektorBadge = ({ opd }: { opd: OpdRow }) =>
  opd.sektor && opd.sektor !== "Lainnya" ? (
    <span title="Sektor prioritas (layanan dasar): ditampilkan lebih dulu dan dijamin batas minimum formasinya di Simulator Alokasi Formasi"
      className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-100">
      {opd.sektor}
    </span>
  ) : null;

// Badge tambahan: skor keseluruhan aman, tapi jabatan struktural kritis
const StrukturalBadge = ({ opd }: { opd: OpdRow }) =>
  opd.kategori !== "Kritis" && opd.kategori_struktural === "Kritis" ? (
    <span title="Skor keseluruhan tidak di kelompok bawah, tetapi skor jabatan struktural OPD ini termasuk sepertiga terbawah" className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-red-50 text-red-700 border border-red-200">
      Struktural: Kelompok Bawah
    </span>
  ) : null;

// Rincian asal skor keseluruhan (dipakai di tab Prioritas Tindakan dan tab Semua OPD)
const SkorBreakdown = ({ opd, className = "", judul = "Dari Mana Skor Ini Berasal?" }: {
  opd: OpdRow; className?: string; judul?: string;
}) => (
  <div className={`bg-white rounded-xl p-4 border border-gray-100 shadow-sm ${className}`}>
    <p className="text-xs font-bold text-gray-700 mb-1">{judul}</p>
    <p className="text-[10px] text-gray-400 mb-3">
      Skor dihitung dari rata-rata empat indikator kerawanan. Hasil rata-rata tersebut dikurangkan dari 100.
    </p>
    <div className="space-y-3.5">
      {INDIKATOR.map(({ key, label, warna }) => {
        const v = opd.indikator[key];
        return (
          <div key={key}>
            <div className="flex justify-between items-center mb-1 gap-2">
              <span className="text-[11px] text-gray-600 leading-tight">{label}</span>
              <span className="text-xs font-black flex-shrink-0" style={{ fontFamily: "var(--font-mono)", color: warna }}>
                {fmtDes(v)}%
              </span>
            </div>
            <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
              <div className="h-full rounded-full transition-all" style={{ width: `${Math.min(100, v)}%`, backgroundColor: warna }} />
            </div>
            <p className="text-[10px] text-gray-400 mt-1 leading-snug">{keteranganIndikator(key, opd)}</p>
            {key === "generasi" && (
              <p className="text-[10px] text-gray-400 mt-0.5 leading-snug">
                Sekarang: Baby Boomers {fmtDes(opd.komposisi_generasi.baby_boom)}% · Gen X {fmtDes(opd.komposisi_generasi.gen_x)}% ·
                Milenial {fmtDes(opd.komposisi_generasi.milenial)}% · Gen Z {fmtDes(opd.komposisi_generasi.gen_z)}%
                &nbsp;(acuan: 5/10/50/35%)
              </p>
            )}
          </div>
        );
      })}
      <div className="pt-2 border-t border-gray-100">
        <div className="flex justify-between items-center text-[11px] text-gray-600 mb-1.5">
          <span>Rata-rata empat indikator kerawanan</span>
          <span className="font-black" style={{ fontFamily: "var(--font-mono)" }}>{fmtDes(opd.kerawanan)}%</span>
        </div>
        <div className="flex justify-between items-center mb-1.5">
          <span className="text-xs font-bold text-gray-700">Skor Ketahanan = 100 − {fmtDes(opd.kerawanan)}</span>
          <span className="text-lg font-black" style={{ fontFamily: "var(--font-display)", color: kategoriColor(opd.kategori) }}>
            {fmtDes(opd.skor_komposit)}/100
          </span>
        </div>
        <div className="h-2.5 bg-gray-100 rounded-full overflow-hidden">
          <div className="h-full rounded-full" style={{ width: `${opd.skor_komposit}%`, backgroundColor: kategoriColor(opd.kategori) }} />
        </div>
      </div>
    </div>
  </div>
);

// Rincian skor jabatan struktural / fungsional: hanya satu persen, jadi lebih sederhana dari skor keseluruhan
const SkorBreakdownJabatan = ({ opd, jenis, className = "" }: {
  opd: OpdRow; jenis: "struktural" | "fungsional"; className?: string;
}) => {
  const struk = jenis === "struktural";
  const d = opd.detail_skor;
  const total = struk ? d.struktural_total : d.fungsional_total;
  const pensiun = struk ? d.struktural_pensiun : d.fungsional_pensiun;
  const skor = struk ? opd.skor_struktural : opd.skor_fungsional;
  const kat = struk ? opd.kategori_struktural : opd.kategori_fungsional;
  const persen = Math.round((100 - skor) * 10) / 10;
  const nama = struk ? "pejabat struktural" : "pegawai fungsional dan pelaksana";
  const warna = struk ? C.blue : C.teal;
  const rincian =
    total === undefined || pensiun === undefined ? null
    : total === 0 ? `Tidak ada ${nama} (dihitung 0%, skor 100)`
    : `${fmt(pensiun)} dari ${fmt(total)} ${nama}`;
  return (
    <div className={`bg-white rounded-xl p-4 border border-gray-100 shadow-sm ${className}`}>
      <p className="text-xs font-bold text-gray-700 mb-1">
        Dari Mana Skor Jabatan {struk ? "Struktural" : "Fungsional"} Berasal?
      </p>
      <p className="text-[10px] text-gray-400 mb-3">
        Skor dihitung berdasarkan persentase {nama} yang diperkirakan pensiun dalam 12 bulan ke depan.
      </p>
      <div className="flex justify-between items-center mb-1 gap-2">
        <span className="text-[11px] text-gray-600 leading-tight">{struk ? "Pejabat struktural" : "Pegawai fungsional dan pelaksana"} pensiun dalam 1 tahun</span>
        <span className="text-xs font-black flex-shrink-0" style={{ fontFamily: "var(--font-mono)", color: warna }}>{fmtDes(persen)}%</span>
      </div>
      <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
        <div className="h-full rounded-full" style={{ width: `${Math.min(100, persen)}%`, backgroundColor: warna }} />
      </div>
      {rincian && <p className="text-[10px] text-gray-400 mt-1 leading-snug">{rincian}</p>}
      <div className="pt-3 mt-3 border-t border-gray-100">
        <div className="flex justify-between items-center mb-1.5">
          <span className="text-xs font-bold text-gray-700">Skor ketahanan = 100 − {fmtDes(persen)}</span>
          <span className="text-lg font-black" style={{ fontFamily: "var(--font-display)", color: kategoriColor(kat) }}>{fmtDes(skor)}/100</span>
        </div>
        <div className="h-2.5 bg-gray-100 rounded-full overflow-hidden">
          <div className="h-full rounded-full" style={{ width: `${skor}%`, backgroundColor: kategoriColor(kat) }} />
        </div>
      </div>
    </div>
  );
};

// Tooltip badge jabatan: arti singkatan Str / Fun / Pel (legenda lengkap ada di bawah tabel Prioritas Tindakan)
const JENIS_TOOLTIP: Record<JabatanBadge, string> = {
  Str: "Str = Jabatan Struktural (JPT, Administrator, Pengawas). Umumnya diutamakan diisi PNS.",
  Fun: "Fun = Jabatan Fungsional (keahlian/keterampilan sesuai bidang). Dapat diisi PNS atau PPPK sesuai formasi.",
  Pel: "Pel = Jabatan Pelaksana (tugas teknis/administratif pendukung). Dapat diisi PNS atau PPPK sesuai formasi.",
  Lainnya: "Jenis jabatan lain atau belum terklasifikasi.",
};
const BadgeJabatan = ({ badge }: { badge: JabatanBadge }) => (
  <span title={JENIS_TOOLTIP[badge]} aria-label={JENIS_TOOLTIP[badge]}
    className={`text-[10px] font-bold px-1.5 py-0.5 rounded flex-shrink-0 cursor-help ${JENIS_STYLE[badge]}`}>
    {badge}
  </span>
);

// ── Rekomendasi Berbasis Aturan (rule-based, BUKAN AI) ─────────────────────────
// Kaidah JIKA–MAKA-nya ada di backend (routers/insight_opd.py, susun_rekomendasi) dan dites dengan pytest.
// Komponen ini hanya menampilkan hasil endpoint /api/insights/opd/{id}/rekomendasi.

type PrioritasRek = "segera" | "siapkan" | "pantau";
interface Rekomendasi { prioritas: PrioritasRek; teks: string; dasar: string }
interface RekomendasiResponse {
  rekomendasi: Rekomendasi[];
  catatan_regulasi: string;
}

function useRekomendasiOpd(opdId: number) {
  const [data, setData] = useState<RekomendasiResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetch(`/api/insights/opd/${opdId}/rekomendasi`, { cache: "no-store" })
      .then(res => {
        if (!res.ok) throw new Error(`status ${res.status}`);
        return res.json();
      })
      .then((json: RekomendasiResponse) => { if (!cancelled) setData(json); })
      .catch(err => { if (!cancelled) setError(err.message || "Gagal memuat"); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [opdId]);

  return { data, loading, error };
}

const PRIORITAS_REK: Record<PrioritasRek, { label: string; cls: string }> = {
  segera: { label: "Segera", cls: "bg-red-50 text-red-700 border-red-200" },
  siapkan: { label: "Disiapkan", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  pantau: { label: "Pantau", cls: "bg-gray-100 text-gray-600 border-gray-200" },
};

const RekomendasiAturan = ({ opd, className = "" }: { opd: OpdRow; className?: string }) => {
  const { data, loading, error } = useRekomendasiOpd(opd.id);
  return (
    <div className={`bg-white rounded-xl p-4 border border-gray-100 shadow-sm ${className}`}>
      <div className="flex items-center justify-between gap-2 mb-3 pb-3 border-b border-gray-100">
        <div className="flex items-center gap-2">
          <ClipboardList size={15} className="text-blue-600" />
          <p className="text-sm font-bold text-gray-800">Rekomendasi Berbasis Aturan</p>
        </div>
        <span title="Rekomendasi disusun berdasarkan aturan IF-ELSE dengan menggunakan data masing-masing OPD."
          className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-100 cursor-help">
          Rule-based
        </span>
      </div>

      {loading && (
        <div className="flex items-center gap-2 text-xs text-gray-400 py-2">
          <Loader2 size={13} className="animate-spin" /> Memuat rekomendasi…
        </div>
      )}
      {error && !loading && (
        <p className="text-xs text-red-600 py-2">Gagal memuat rekomendasi ({error}). Pastikan endpoint /api/insights/opd/{opd.id}/rekomendasi bisa diakses.</p>
      )}

      {data && (
        <>
          <ol className="divide-y divide-gray-100">
            {data.rekomendasi.map((r, i) => (
              <li key={i} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
                <span className={`w-[76px] text-center text-[10px] font-bold py-1 rounded border flex-shrink-0 ${PRIORITAS_REK[r.prioritas].cls}`}>
                  {PRIORITAS_REK[r.prioritas].label}
                </span>
                <div className="min-w-0">
                  <p className="text-xs text-gray-800 leading-relaxed">{r.teks}</p>
                  <p className="text-[11px] text-gray-400 mt-1 leading-snug"><span className="font-semibold text-gray-500">Dasar:</span> {r.dasar}</p>
                </div>
              </li>
            ))}
          </ol>
          <p className="mt-4 rounded-lg bg-gray-50 px-3 py-2 text-[11px] text-gray-500 leading-relaxed">
            {data.catatan_regulasi}
          </p>
        </>
      )}
    </div>
  );
};

// ── Level 2 detail panel ──────────────────────────────────────────────────────

const Level2Panel = ({ opd }: { opd: OpdRow }) => {
  return (
    <div className="bg-slate-50 border-b border-slate-200 px-5 pb-5 pt-3">

      <div className="grid grid-cols-4 gap-3 mb-4">
        {[
          { label: "Total Pegawai", val: fmt(opd.total_asn), sub: "aktif saat ini", color: C.blue },
          { label: "Pensiun 0–6 Bulan", val: String(opd.pensiun_0_6), sub: "Perlu segera ditindaklanjuti", color: C.coral },
          { label: "Pensiun 6–12 Bulan", val: String(opd.pensiun_6_12), sub: "perlu disiapkan pengganti", color: C.amber },
          { label: "Jabatan Struktural ⚠", val: String(opd.jumlah_struktural_kosong_12bln), sub: "Jabatan struktural yang berpotensi kosong, umumnya diisi PNS", color: C.red },
        ].map(({ label, val, sub, color }) => (
          <div key={label} className="bg-white rounded-xl p-3.5 border border-gray-100 shadow-sm">
            <p className="text-[11px] text-gray-500 mb-1">{label}</p>
            <p className="text-2xl font-black leading-none" style={{ color, fontFamily: "var(--font-display)" }}>{val}</p>
            <p className="text-[10px] text-gray-400 mt-1 leading-snug">{sub}</p>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-5 gap-4 mb-4">
        <div className="col-span-3 bg-white rounded-xl p-4 border border-gray-100 shadow-sm">
          <p className="text-xs font-bold text-gray-700 mb-3">Jabatan Pegawai yang Akan Pensiun</p>
          <div className="space-y-4">
            {([
              { label: "0–6 Bulan — Tindakan Segera", entries: opd.jabatan_berisiko["0-6"], pillCls: "text-red-700 bg-red-50" },
              { label: "6–12 Bulan — Perlu Disiapkan", entries: opd.jabatan_berisiko["6-12"], pillCls: "text-amber-700 bg-amber-50" },
            ] as const).map(({ label, entries, pillCls }) => (
              <div key={label}>
                <p className={`text-[11px] font-bold px-2 py-0.5 rounded-full w-fit mb-2 ${pillCls}`}>{label}</p>
                {entries.length === 0 && <p className="text-[11px] text-gray-400 italic">Tidak ada jabatan berisiko di rentang ini.</p>}
                <div className="space-y-2">
                  {entries.map(e => (
                    <div key={e.nama} className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2 min-w-0">
                        <BadgeJabatan badge={e.badge} />
                        <span className="text-xs text-gray-700 truncate">{e.nama}</span>
                      </div>
                      <span className="text-sm font-black flex-shrink-0"
                        style={{ fontFamily: "var(--font-mono)", color: e.badge === "Str" ? C.coral : "#374151" }}>
                        {e.jumlah} orang
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>

        <SkorBreakdown opd={opd} className="col-span-2" />
      </div>

      <RekomendasiAturan opd={opd} />
    </div>
  );
};

// ── Tab "Prioritas Tindakan" ──────────────────────────────────────────────────

const PrioritasTab = ({ data }: { data: OpdRow[] }) => {
  const [expanded, setExpanded] = useState<number | null>(null);
  // Sektor prioritas (Pendidikan, Kesehatan) di atas, lalu urut skor terendah
  const kritisItems = data
    .filter(o => o.perlu_perhatian)
    .sort((a, b) => Number(!!b.sektor_prioritas) - Number(!!a.sektor_prioritas) || a.skor_komposit - b.skor_komposit);

  return (
    <div>
      <div className="mb-4 flex items-start gap-3 bg-blue-50 border border-blue-200 rounded-2xl px-4 py-3">
        <Info size={14} className="text-blue-600 flex-shrink-0 mt-0.5" />
        <p className="text-xs text-blue-700 leading-snug">
          <strong>{kritisItems.length} OPD Kelompok Bawah</strong>: skor ketahanannya termasuk sepertiga terendah, sehingga diperiksa lebih dulu.
          OPD pada sektor Pendidikan dan Kesehatan ditempatkan di urutan teratas. Pilih baris OPD untuk melihat rinciannya.
        </p>
      </div>

      {kritisItems.length === 0 ? (
        <Card className="p-6 text-center text-sm text-gray-500">Tidak ada OPD di Kelompok Bawah saat ini.</Card>
      ) : (
        <Card className="p-0 overflow-hidden mb-3">
          <table className="w-full">
            <thead>
              <tr className="bg-gray-50 border-b border-gray-200">
                <th className="px-4 py-3 text-left text-xs font-bold text-gray-500 w-48">Nama OPD</th>
                <th className="px-4 py-3 text-left text-xs font-bold text-gray-500 w-36">Pensiun ≤12 Bulan</th>
                <th className="px-4 py-3 text-left text-xs font-bold text-gray-500 w-40">Skor Ketahanan</th>
                <th className="px-4 py-3 text-left text-xs font-bold text-gray-500">Ringkasan</th>
                <th className="px-4 py-3 w-10" />
              </tr>
            </thead>
            <tbody>
              {kritisItems.map(opd => {
                const isOpen = expanded === opd.id;
                const color = kategoriColor(opd.kategori);
                const rank = rankOf(data, opd.skor_komposit, o => o.skor_komposit);
                return (
                  <React.Fragment key={opd.id}>
                    <tr className={`border-b transition-colors cursor-pointer group ${isOpen ? "bg-slate-50 border-slate-200" : "border-gray-100 hover:bg-gray-50"}`}
                      onClick={() => setExpanded(isOpen ? null : opd.id)}>
                      <td className="px-4 py-3.5">
                        <div className="mb-0.5 flex items-center gap-1.5 flex-wrap">
                          <KategoriBadge status={opd.kategori} />
                          <SektorBadge opd={opd} />
                          <StrukturalBadge opd={opd} />
                        </div>
                        <p className="text-sm font-bold text-gray-900">{opd.nama}</p>
                        <p className="text-[10px] text-gray-400 mt-0.5">{fmt(opd.total_asn)} ASN</p>
                      </td>
                      <td className="px-4 py-3.5">
                        <p className="text-lg font-black leading-none" style={{ color: "#111827", fontFamily: "var(--font-display)" }}>
                          {fmt(opd.pensiun_12_bulan)}
                        </p>
                        <p className="text-[11px] text-gray-500 mt-0.5">pegawai ({fmtDes(opd.pensiun_12_bulan_pct)}%)</p>
                      </td>
                      <td className="px-4 py-3.5">
                        <div className="flex items-center gap-1.5 mb-1">
                          <span className="text-xl font-black" style={{ color, fontFamily: "var(--font-display)" }}>{fmtDes(opd.skor_komposit)}</span>
                          <span className="text-xs text-gray-400">/100</span>
                        </div>
                        <div className="w-16 h-1.5 bg-gray-100 rounded-full overflow-hidden">
                          <div className="h-full rounded-full" style={{ width: `${opd.skor_komposit}%`, backgroundColor: color }} />
                        </div>
                        <p className="text-[10px] text-gray-400 mt-1">
                          Urutan ke-{rank} dari {data.length} (1 = skor terendah)
                        </p>
                      </td>
                      <td className="px-4 py-3.5">
                        <p className="text-xs text-gray-700 leading-snug line-clamp-2">{buildAlasan(opd)}</p>
                      </td>
                      <td className="px-4 py-3.5 text-gray-400 group-hover:text-gray-600">
                        {isOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                      </td>
                    </tr>
                    {isOpen && (
                      <tr><td colSpan={5} className="p-0"><Level2Panel opd={opd} /></td></tr>
                    )}
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </Card>
      )}

      <ThresholdLegend data={data} />

      <div className="flex items-center gap-6 flex-wrap px-1 mt-2">
        {(["Str", "Fun", "Pel"] as JabatanBadge[]).map(badge => (
          <div key={badge} className="flex items-center gap-2">
            <BadgeJabatan badge={badge} />
            <span className="text-[11px] text-gray-500">
              {badge === "Str" ? "Struktural — umumnya diutamakan diisi PNS" : `${JENIS_LABEL[badge]} — bisa diisi PPPK`}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
};

// ── Tab "Semua OPD" ───────────────────────────────────────────────────────────

const SemuaOpdTab = ({ data }: { data: OpdRow[] }) => {
  const [search, setSearch] = useState("");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [expanded, setExpanded] = useState<number | null>(null);
  const [riskView, setRiskView] = useState<"komposit" | "struktural" | "fungsional">("komposit");
  const [riskFilter, setRiskFilter] = useState("Semua");
  // Satu kontrol untuk sektor (filter + urutan). Sebelumnya dua kontrol yang saling tumpang tindih.
  const [sektorMode, setSektorMode] = useState<"semua_atas" | "semua" | "prioritas" | "lainnya">("semua_atas");
  const sektorFirst = sektorMode === "semua_atas"; // Pendidikan & Kesehatan di urutan teratas
  const [page, setPage] = useState(1);

  const getSkor = (o: OpdRow) =>
    riskView === "struktural" ? o.skor_struktural : riskView === "fungsional" ? o.skor_fungsional : o.skor_komposit;
  const getKategori = (o: OpdRow) =>
    riskView === "struktural" ? o.kategori_struktural : riskView === "fungsional" ? o.kategori_fungsional : o.kategori;

  const filteredRows = data
    .filter(o => o.nama.toLowerCase().includes(search.toLowerCase()))
    .filter(o => riskFilter === "Semua" || getKategori(o) === riskFilter)
    .filter(o => sektorMode === "semua_atas" || sektorMode === "semua" || (sektorMode === "prioritas" ? !!o.sektor_prioritas : !o.sektor_prioritas))
    .sort((a, b) => {
      if (sektorFirst) {
        const d = Number(!!b.sektor_prioritas) - Number(!!a.sektor_prioritas);
        if (d !== 0) return d;
      }
      const cmp = getSkor(a) - getSkor(b);
      return sortDir === "asc" ? cmp : -cmp;
    });

  const totalPages = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const rows = filteredRows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  const headerLabel = riskView === "struktural" ? "Skor Jabatan Struktural" : riskView === "fungsional" ? "Skor Jabatan Fungsional" : "Skor Ketahanan (Keseluruhan)";

  return (
    <>
      {riskView === "struktural" && (
        <div className="mb-4 flex items-start gap-3 bg-blue-50 border border-blue-200 rounded-2xl px-4 py-3">
          <Shield size={16} className="text-blue-600 flex-shrink-0 mt-0.5" />
          <p className="text-xs text-blue-700 leading-snug">
            <strong>Jabatan struktural (JPT · Administrator · Pengawas)</strong> umumnya diutamakan diisi PNS (UU ASN No. 20/2023),
            jadi kekosongannya tidak otomatis bisa ditutup dengan PPPK.
          </p>
        </div>
      )}
      {riskView === "fungsional" && (
        <div className="mb-4 flex items-start gap-3 bg-teal-50 border border-teal-200 rounded-2xl px-4 py-3">
          <Layers size={16} className="text-teal-600 flex-shrink-0 mt-0.5" />
          <p className="text-xs text-teal-700 leading-snug">
            <strong>Jabatan fungsional dan pelaksana</strong> dapat diisi PPPK sesuai bidangnya.
          </p>
        </div>
      )}

      <div className="flex items-center gap-3 mb-2 flex-wrap">
        <div className="flex gap-1 bg-gray-100 rounded-xl p-1">
          {(["komposit", "struktural", "fungsional"] as const).map(v => (
            <button key={v} onClick={() => { setRiskView(v); setPage(1); }}
              className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all capitalize ${riskView === v ? "bg-white shadow-sm text-blue-700" : "text-gray-500 hover:text-gray-700"}`}>
              {v === "komposit" ? "Skor Keseluruhan" : v === "struktural" ? "Jabatan Struktural" : "Jabatan Fungsional"}
            </button>
          ))}
        </div>
        <div className="relative max-w-xs w-full">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
          <input value={search} onChange={e => { setSearch(e.target.value); setPage(1); }} placeholder="Cari nama OPD..."
            className="w-full pl-8 pr-3 py-2 text-sm border border-gray-200 rounded-xl bg-white focus:outline-none focus:ring-2 focus:ring-blue-400/30" />
        </div>
        <div className="relative">
          <select value={riskFilter} onChange={e => { setRiskFilter(e.target.value); setPage(1); }}
            className="appearance-none pl-3 pr-8 py-2 text-sm border border-gray-200 rounded-xl bg-white focus:outline-none focus:ring-2 focus:ring-blue-400/30 cursor-pointer font-semibold text-gray-700">
            <option value="Semua">Semua Kelompok</option>
            <option value="Kritis">Kelompok Bawah</option>
            <option value="Waspada">Kelompok Tengah</option>
            <option value="Aman">Kelompok Atas</option>
          </select>
          <ChevronDown size={12} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
        </div>
        <div className="relative">
          <select value={sektorMode} onChange={e => { setSektorMode(e.target.value as typeof sektorMode); setPage(1); }}
            className="appearance-none pl-3 pr-8 py-2 text-sm border border-gray-200 rounded-xl bg-white focus:outline-none focus:ring-2 focus:ring-blue-400/30 cursor-pointer font-semibold text-gray-700">
            <option value="semua_atas">Semua Sektor (Pendidikan &amp; Kesehatan di atas)</option>
            <option value="semua">Semua Sektor (urut skor saja)</option>
            <option value="prioritas">Hanya Pendidikan &amp; Kesehatan</option>
            <option value="lainnya">Hanya Sektor Lainnya</option>
          </select>
          <ChevronDown size={12} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
        </div>
        <button onClick={() => unduhExcel(filteredRows)} disabled={filteredRows.length === 0}
          className="ml-auto flex items-center gap-2 px-4 py-2 text-sm font-bold text-white rounded-xl transition-all hover:opacity-90 disabled:opacity-50 min-h-[36px]"
          style={{ background: GRAD.blue }}>
          <Download size={14} /> Unduh CSV (Excel)
        </button>
      </div>

      <ThresholdLegend data={data} getSkor={getSkor} getKategori={getKategori} />

      <Card className="p-4 mb-3">
        <p className="text-xs font-bold text-gray-700">Urutan {data.length} OPD berdasarkan skor ketahanan</p>
        <p className="text-[11px] text-gray-400 mb-1">
          Tiap batang = satu OPD. Tinggi batang menunjukkan skor (0–100), sedangkan warna menunjukkan kelompok.
          {expanded != null && " Batang bertanda ▼ = OPD yang sedang dibuka di tabel."}
        </p>
        <SebaranBar data={data} getSkor={getSkor} getKategori={getKategori} currentId={expanded} tinggi={72} zona />
      </Card>

      <Card className="p-0 overflow-hidden mb-3 mt-2">
        <table className="w-full">
          <thead>
            <tr className="bg-gray-50 border-b border-gray-200">
              <th className="px-4 py-3 text-left text-xs font-bold text-gray-500">Nama OPD</th>
              <th onClick={() => setSortDir(d => d === "asc" ? "desc" : "asc")}
                className="px-4 py-3 text-left text-xs font-bold text-gray-500 select-none cursor-pointer hover:text-gray-700">
                <div className="flex items-center gap-1">{headerLabel}
                  {sortDir === "asc" ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                </div>
              </th>
              <th className="px-4 py-3 w-8" />
            </tr>
          </thead>
          <tbody>
            {rows.map(opd => {
              const sk = getSkor(opd);
              const kat = getKategori(opd);
              const color = kategoriColor(kat);
              const isOpen = expanded === opd.id;
              const rank = rankOf(data, sk, getSkor);
              return (
                <React.Fragment key={opd.id}>
                  <tr className={`border-b border-gray-100 cursor-pointer transition-colors group ${isOpen ? "bg-blue-50 border-blue-100" : "hover:bg-gray-50"}`}
                    onClick={() => setExpanded(isOpen ? null : opd.id)}>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2 flex-wrap">
                        <p className="text-sm font-bold text-gray-900">{opd.nama}</p>
                        <SektorBadge opd={opd} />
                        {riskView === "komposit" && <StrukturalBadge opd={opd} />}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <div className="w-20">
                          <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden mb-1">
                            <div className="h-full rounded-full" style={{ width: `${sk}%`, backgroundColor: color }} />
                          </div>
                        </div>
                        <span className="text-base font-black w-10 text-right flex-shrink-0" style={{ color, fontFamily: "var(--font-mono)" }}>{fmtDes(sk)}</span>
                        <KategoriBadge status={kat} />
                        <span className="text-[10px] text-gray-400 whitespace-nowrap">Urutan ke-{rank} dari {data.length} (1 = skor terendah)</span>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-gray-400 group-hover:text-gray-600">
                      {isOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                    </td>
                  </tr>
                  {isOpen && (
                    <tr className="border-b border-blue-100 bg-blue-50">
                      <td colSpan={3} className="px-5 py-4">
                        <div className="grid grid-cols-3 gap-3 mb-3">
                          {[
                            { label: "Total ASN", val: fmt(opd.total_asn) },
                            { label: "Rata-rata Usia", val: `${fmtDes(opd.rata_usia)} tahun` },
                            { label: "Pensiun ≤12 Bulan", val: `${fmtDes(opd.pensiun_12_bulan_pct)}%` },
                          ].map(({ label, val }) => (
                            <div key={label} className="bg-white rounded-xl p-3 border border-blue-200">
                              <p className="text-[11px] text-gray-500 mb-0.5">{label}</p>
                              <p className="text-lg font-black text-gray-900" style={{ fontFamily: "var(--font-display)" }}>{val}</p>
                            </div>
                          ))}
                        </div>
                        <div className="grid grid-cols-3 gap-3">
                          {([
                            { view: "komposit", label: "Skor Keseluruhan", val: opd.skor_komposit, kat: opd.kategori,
                              get: (o: OpdRow) => o.skor_komposit },
                            { view: "struktural", label: "Jabatan Struktural (JPT/Administrator/Pengawas)", val: opd.skor_struktural, kat: opd.kategori_struktural,
                              get: (o: OpdRow) => o.skor_struktural },
                            { view: "fungsional", label: "Jabatan Fungsional (JF/Pelaksana)", val: opd.skor_fungsional, kat: opd.kategori_fungsional,
                              get: (o: OpdRow) => o.skor_fungsional },
                          ]).map(({ view, label, val, kat, get }) => (
                            <div key={label} className={`bg-white rounded-xl p-3 border ${riskView === view ? "border-blue-500 ring-2 ring-blue-200" : "border-blue-200"}`}>
                              <p className="text-[10px] text-gray-500 mb-1 leading-snug">{label}</p>
                              <div className="flex items-center gap-2">
                                <span className="text-xl font-black" style={{ color: kategoriColor(kat), fontFamily: "var(--font-display)" }}>{fmtDes(val)}</span>
                                <KategoriBadge status={kat} />
                              </div>
                              <p className="text-[10px] text-gray-500 mt-1">
                                Urutan ke-{rankOf(data, val, get)} dari {data.length} (1 = skor terendah)
                              </p>
                            </div>
                          ))}
                        </div>
                        <p className="text-[10px] text-gray-400 mt-3 leading-snug">
                          Ketiga skor menggambarkan kondisi yang berbeda, yaitu ketahanan pegawai secara keseluruhan, jabatan struktural, serta jabatan fungsional dan pelaksana. Daftar Prioritas Tindakan disusun berdasarkan skor keseluruhan, sedangkan skor struktural dan fungsional menjadi informasi pendukung.
                        </p>
                        {riskView === "komposit"
                          ? <SkorBreakdown opd={opd} judul="Dari Mana Skor Keseluruhan Berasal?" className="mt-3" />
                          : <SkorBreakdownJabatan opd={opd} jenis={riskView} className="mt-3" />}
                        <RekomendasiAturan opd={opd} className="mt-3" />
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      </Card>

      <div className="flex items-center justify-between px-1 mb-6">
        <p className="text-xs text-gray-500">
          Menampilkan {rows.length} dari {filteredRows.length} OPD (halaman {page} dari {totalPages})
        </p>
        <div className="flex items-center gap-1.5">
          <button onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page === 1}
            className="p-2 rounded-lg border border-gray-200 text-gray-500 hover:bg-gray-50 disabled:opacity-40 transition-colors">
            <ChevronDown size={14} className="rotate-90" />
          </button>
          {Array.from({ length: Math.min(totalPages, 6) }, (_, i) => i + 1).map(n => (
            <button key={n} onClick={() => setPage(n)}
              className={`w-8 h-8 rounded-lg text-xs font-bold transition-colors ${page === n ? "text-white" : "border border-gray-200 text-gray-600 hover:bg-gray-50"}`}
              style={page === n ? { background: GRAD.blue } : {}}>
              {n}
            </button>
          ))}
          <button onClick={() => setPage(p => Math.min(totalPages, p + 1))} disabled={page >= totalPages}
            className="p-2 rounded-lg border border-gray-200 text-gray-500 hover:bg-gray-50 disabled:opacity-40 transition-colors">
            <ChevronDown size={14} className="-rotate-90" />
          </button>
        </div>
      </div>
    </>
  );
};

// ── Alur fitur: sama dengan yang ada di Simulator Alokasi Formasi ─────────────
const ALUR = [
  { judul: "Ukur", isi: "4 indikator jadi skor ketahanan" },
  { judul: "Urutkan", isi: "OPD dari skor terendah" },
  { judul: "Tindak lanjuti", isi: "Rekomendasi berbasis aturan per OPD" },
  { judul: "Simulasikan", isi: "Bagi formasi di Simulator" },
];

const AlurFitur = ({ aktif }: { aktif: number[] }) => (
  <ol className="grid grid-cols-2 md:grid-cols-4 gap-2 mb-3">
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

const fmtTanggal = (iso?: string) =>
  iso ? new Date(iso + "T00:00:00").toLocaleDateString("id-ID", { day: "numeric", month: "long", year: "numeric" }) : null;

// ── Main OPD Page ─────────────────────────────────────────────────────────────

const OPDPage = () => {
  const [mainTab, setMainTab] = useState<"prioritas" | "semua">("prioritas");
  const { data, loading, error } = usePerbandinganOpd();

  return (
    <div className="p-6">
      <PageHeader
        title="Perbandingan Antar OPD"
        subtitle={`Perbandingan kesiapan ${data.length || "..."} OPD Provinsi Jawa Timur dalam menghadapi pensiun dan regenerasi ASN.`}
        crumbs={["Perbandingan Antar OPD"]}
      />

      <AlurFitur aktif={[0, 1, 2]} />

      <div className="mb-5 bg-white border border-gray-100 rounded-xl shadow-sm overflow-hidden">
        <div className="flex items-start gap-3 px-4 py-3.5">
          <Info size={15} className="text-blue-600 flex-shrink-0 mt-0.5" />
          <div className="min-w-0 space-y-1.5">
            <p className="text-sm text-gray-700 leading-relaxed">
              <strong className="text-gray-900">Skor Ketahanan = 100 − rata-rata empat indikator</strong> (pensiun 1 tahun, pensiun 5 tahun, pejabat struktural pensiun, ketimpangan generasi). Semakin tinggi, semakin baik.
              {fmtTanggal(data[0]?.tanggal_acuan) && <> Pensiun dihitung mulai {fmtTanggal(data[0]?.tanggal_acuan)}.</>}
            </p>
            <p className="text-xs text-gray-500 leading-relaxed">
              Kelompok Bawah, Tengah, dan Atas hanya menunjukkan posisi sebuah OPD dibandingkan OPD lain (masing-masing sekitar sepertiga). Ini bukan batas aman atau bahaya: OPD dengan skor tinggi tetap bisa berada di Kelompok Bawah.
            </p>
          </div>
        </div>
        <div className="px-4 py-2 bg-amber-50 border-t border-amber-100">
          <p className="text-xs text-amber-800 leading-relaxed">
            <strong>Alat bantu pemantauan, bukan penilaian resmi.</strong>
          </p>
        </div>
      </div>

      <div className="flex gap-1 bg-gray-100 rounded-2xl p-1.5 w-fit mb-5">
        {([
          { key: "prioritas", label: "Prioritas Tindakan", desc: "OPD Kelompok Bawah" },
          { key: "semua", label: "Semua OPD", desc: `Skor & detail ${data.length || ""} OPD` },
        ] as const).map(({ key, label, desc }) => (
          <button key={key} onClick={() => setMainTab(key)}
            className={`px-4 py-2 rounded-xl transition-all text-left ${mainTab === key ? "bg-white shadow-sm" : "hover:bg-gray-50"}`}>
            <p className={`text-sm font-bold leading-none ${mainTab === key ? "text-blue-700" : "text-gray-600"}`}>{label}</p>
            <p className={`text-[11px] mt-0.5 ${mainTab === key ? "text-blue-500" : "text-gray-400"}`}>{desc}</p>
          </button>
        ))}
      </div>

      {loading && <LoadingState />}
      {!loading && error && <ErrorState message={error} />}
      {!loading && !error && (
        mainTab === "prioritas" ? <PrioritasTab data={data} /> : <SemuaOpdTab data={data} />
      )}
    </div>
  );
};

export default OPDPage;