from collections import defaultdict
import io
import re
import pandas as pd
import pdfplumber
import streamlit as st

st.set_page_config(
    page_title="Deteksi Duplikasi Perkembangan Studi",
    page_icon="🎓",
    layout="wide",
)


def normalisasi_teks_pdf(teks):
    """Mengubah karakter tanda hubung/minus khusus PDF (\ufffe, en-dash) menjadi '-' standar."""
    if not teks:
        return ""
    teks = teks.replace("\ufffe", "-").replace("–", "-").replace("—", "-")
    return teks


def normalisasi_nama_matkul(nama):
    """Menyamakan variasi penulisan angka romawi & spasi (misal 'I I' -> '2')."""
    teks = nama.lower()
    teks = re.sub(r"\bi\s*i\s*i\b", "3", teks)
    teks = re.sub(r"\bi\s*i\b", "2", teks)
    teks = re.sub(r"\bi\b$", "1", teks)
    teks = re.sub(r"\s+", " ", teks).strip()
    return teks


def parse_teks_kolom(teks_kolom, daftar_matkul):
    """Memproses baris teks dari satu sisi tabel (kiri atau kanan)."""
    pola_lengkap = re.compile(
        r"^(\d{5,12})\s*-\s*(.+?)\s+(\d{1,2})\s+(\d{1,2})\s+([A-E][+-]?|AB|BC|CD|DE|K|T)\s*$"
    )
    pola_awal_terpotong = re.compile(r"^(\d{5,12})\s*-\s*(.+)$")
    pola_akhir_terpotong = re.compile(
        r"^(.*?)\s*(\d{1,2})\s+(\d{1,2})\s+([A-E][+-]?|AB|BC|CD|DE|K|T)\s*$"
    )

    buffer_kode = None
    buffer_nama = ""

    for baris in teks_kolom.split("\n"):
        baris_bersih = re.sub(r"\s+", " ", baris).strip()
        if not baris_bersih:
            continue

        # 1. Cek baris mata kuliah yang utuh 1 baris
        m_lengkap = pola_lengkap.match(baris_bersih)
        if m_lengkap:
            kode = m_lengkap.group(1).strip()
            nama = m_lengkap.group(2).strip()
            sem = m_lengkap.group(3).strip()
            sks = m_lengkap.group(4).strip()
            nilai = m_lengkap.group(5).strip().upper()

            daftar_matkul.append({
                "id_baris": len(daftar_matkul),
                "kode": kode,
                "nama": nama,
                "nama_norm": normalisasi_nama_matkul(nama),
                "semester": sem,
                "sks": sks,
                "nilai": nilai,
            })
            buffer_kode = None
            buffer_nama = ""
            continue

        # 2. Tangani baris lanjutan untuk mata kuliah yang namanya terpotong ke bawah
        if buffer_kode:
            m_akhir = pola_akhir_terpotong.match(baris_bersih)
            if m_akhir:
                sisa_nama = m_akhir.group(1).strip()
                sem = m_akhir.group(2).strip()
                sks = m_akhir.group(3).strip()
                nilai = m_akhir.group(4).strip().upper()

                nama_lengkap = (
                    f"{buffer_nama} {sisa_nama}".strip()
                    if sisa_nama
                    else buffer_nama
                )
                daftar_matkul.append({
                    "id_baris": len(daftar_matkul),
                    "kode": buffer_kode,
                    "nama": nama_lengkap,
                    "nama_norm": normalisasi_nama_matkul(nama_lengkap),
                    "semester": sem,
                    "sks": sks,
                    "nilai": nilai,
                })
                buffer_kode = None
                buffer_nama = ""
                continue
            else:
                buffer_nama += " " + baris_bersih
                continue

        # 3. Deteksi awal baris yang namanya terpotong ke baris berikutnya
        m_awal = pola_awal_terpotong.match(baris_bersih)
        if m_awal:
            buffer_kode = m_awal.group(1).strip()
            buffer_nama = m_awal.group(2).strip()


def ekstrak_pdf_perkembangan_studi(file_buffer):
    """Membelah halaman PDF menjadi sisi kiri dan kanan agar pembacaan tidak tercampur."""
    daftar_matkul = []

    with pdfplumber.open(file_buffer) as pdf:
        for halaman in pdf.pages:
            lebar = halaman.width
            tinggi = halaman.height

            # Potong area tabel sisi kiri (0% s/d 50% lebar halaman)
            area_kiri = halaman.crop((0, 0, lebar * 0.5, tinggi))
            teks_kiri = normalisasi_teks_pdf(area_kiri.extract_text())
            parse_teks_kolom(teks_kiri, daftar_matkul)

            # Potong area tabel sisi kanan (50% s/d 100% lebar halaman)
            area_kanan = halaman.crop((lebar * 0.5, 0, lebar, tinggi))
            teks_kanan = normalisasi_teks_pdf(area_kanan.extract_text())
            parse_teks_kolom(teks_kanan, daftar_matkul)

    return daftar_matkul


def deteksi_duplikasi(daftar_matkul):
    map_kode = defaultdict(list)
    map_nama = defaultdict(list)

    for item in daftar_matkul:
        map_kode[item["kode"]].append(item)
        map_nama[item["nama_norm"]].append(item)

    hasil = []
    baris_terproses = set()

    # 1. Evaluasi Duplikasi Kode
    for kode, items in map_kode.items():
        if len(items) > 1:
            nama_berbeda = len(set(i["nama_norm"] for i in items)) > 1
            daftar_sem = ", ".join([i["semester"] for i in items])
            daftar_nilai = ", ".join([i["nilai"] for i in items])
            daftar_sks = list(dict.fromkeys([i["sks"] for i in items]))
            nama_unik = " / ".join(
                list(dict.fromkeys([i["nama"] for i in items]))
            )

            if nama_berbeda:
                kategori = "Konflik Kode"
                keterangan = f"Kode {kode} digunakan untuk mata kuliah berbeda ({nama_unik}) pada semester {daftar_sem}."
            elif len(daftar_sks) > 1:
                kategori = "Perbedaan SKS"
                keterangan = f"Muncul di semester {daftar_sem} dengan bobot SKS berbeda ({', '.join(daftar_sks)} SKS)."
            else:
                kategori = "Duplikat Penuh (Mengulang)"
                keterangan = f"Diambil ulang pada semester {daftar_sem} dengan riwayat nilai ({daftar_nilai}). Pastikan hanya nilai terbaik yang dihitung."

            detail = " | ".join([
                f"Sem {i['semester']} ({i['sks']} SKS, Nilai: {i['nilai']})"
                for i in items
            ])
            hasil.append({
                "Kode Mata Kuliah": kode,
                "Nama Mata Kuliah": nama_unik,
                "Kategori Notifikasi": kategori,
                "Detail Kemunculan": detail,
                "Keterangan": keterangan,
            })
            for i in items:
                baris_terproses.add(i["id_baris"])

    # 2. Evaluasi Duplikasi Nama (Kode Berbeda)
    for nama_norm, items in map_nama.items():
        if len(items) > 1 and any(
            i["id_baris"] not in baris_terproses for i in items
        ):
            kode_unik = " / ".join(
                list(dict.fromkeys([i["kode"] for i in items]))
            )
            nama_unik = " / ".join(
                list(dict.fromkeys([i["nama"] for i in items]))
            )
            daftar_sem = ", ".join([i["semester"] for i in items])
            daftar_nilai = ", ".join([i["nilai"] for i in items])

            detail = " | ".join([
                f"[{i['kode']}] Sem {i['semester']} ({i['sks']} SKS, Nilai: {i['nilai']})"
                for i in items
            ])
            hasil.append({
                "Kode Mata Kuliah": kode_unik,
                "Nama Mata Kuliah": nama_unik,
                "Kategori Notifikasi": "Duplikat Nama (Kode Beda)",
                "Detail Kemunculan": detail,
                "Keterangan": f"Nama mata kuliah sama/setara dengan kode berbeda ({kode_unik}) pada semester {daftar_sem} (Nilai: {daftar_nilai}). Periksa kesetaraan kurikulum/mengulang.",
            })

    df = pd.DataFrame(hasil)
    if not df.empty:
        df.index = df.index + 1
        df.index.name = "No"
    return df


# ==========================================
# ANTARMUKA WEB STREAMLIT
# ==========================================
st.title("🎓 Deteksi Duplikasi Perkembangan Studi")
st.markdown("Unggah file PDF **Perkembangan Studi** untuk memindai duplikasi.")

uploaded_file = st.file_uploader("Pilih file PDF Perkembangan Studi", type=["pdf"])

if uploaded_file is not None:
    with st.spinner("Memindai sisi kiri & kanan dokumen PDF..."):
        data_matkul = ekstrak_pdf_perkembangan_studi(uploaded_file)

        if not data_matkul:
            st.error(
                "Tidak ada mata kuliah yang terbaca. Pastikan PDF berisi teks asli (bukan hasil scan gambar)."
            )
        else:
            df_notif = deteksi_duplikasi(data_matkul)
            st.success(
                f"Berhasil memindai **{len(data_matkul)}** mata kuliah dari dokumen."
            )

            if df_notif.empty:
                st.info(
                    "✅ Tidak ditemukan duplikasi kode maupun nama mata kuliah."
                )
            else:
                st.subheader(f"⚠️ Ditemukan {len(df_notif)} Notifikasi Duplikasi")
                st.dataframe(df_notif, use_container_width=True)

                buffer = io.BytesIO()
                with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
                    df_notif.to_excel(writer, sheet_name="Notifikasi")

                st.download_button(
                    label="📥 Unduh Hasil Notifikasi (Excel)",
                    data=buffer.getvalue(),
                    file_name="Notifikasi_Perkembangan_Studi.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )

            with st.expander("Lihat Seluruh Data Mata Kuliah Hasil Ekstraksi"):
                st.dataframe(pd.DataFrame(data_matkul), use_container_width=True)