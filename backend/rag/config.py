import os

from dotenv import load_dotenv

load_dotenv()

EMBED_MODEL = "gemini-embedding-001"
EMBED_DIM = 768  # harus sama dengan vector(768) di sql/002_documents.sql

# Model LLM di Groq. Daftar model Groq berubah cepat; cek dengan `python tests/groq_models.py`
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# Kuota token per menit (TPM) Groq dihitung PER MODEL. Dua pilihan di bawah memecah beban
# supaya chatbot tidak terkena 429 lalu menunggu:
#   GROQ_PLANNER_MODEL  : model untuk langkah perencana (JSON). Kosong = pakai GROQ_MODEL.
#                         Coba mis. openai/gpt-oss-20b, lalu cek akurasi dengan tests/eval_chatbot.py.
#   GROQ_FALLBACK_MODEL : model cadangan yang langsung dipakai saat model utama kena 429
#                         (tanpa menunggu). Kosong = tunggu lalu coba lagi di model yang sama.
GROQ_PLANNER_MODEL = os.getenv("GROQ_PLANNER_MODEL") or None
GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL") or None

# Batas kemiripan (cosine, 0-1) hasil pencarian dokumen. Nilai ini perlu dikalibrasi dengan
# `python tests/calibrate_similarity.py`; angka bawaan hanya titik awal yang konservatif.
#   MIN_SIMILARITY   : dokumen tambahan di bawah batas ini tidak dikirim ke LLM (konteks lebih kecil).
#   NO_ANSWER_SIM    : bila tidak ada hasil hitungan dan dokumen terbaik di bawah batas ini,
#                      chatbot langsung menjawab "tidak ada data" tanpa memanggil LLM lagi.
MIN_SIMILARITY = float(os.getenv("MIN_SIMILARITY", "0.50"))
NO_ANSWER_SIM = float(os.getenv("NO_ANSWER_SIM", "0.55"))

# Jawaban untuk pertanyaan tanpa riwayat disimpan sementara (detik). 0 = nonaktif.
ANSWER_CACHE_TTL = int(os.getenv("ANSWER_CACHE_TTL", "600"))
