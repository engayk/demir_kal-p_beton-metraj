# -*- coding: utf-8 -*-
import streamlit as st
import ezdxf
from ezdxf.path import from_hatch
import pandas as pd
import re
import tempfile
import io
import os
import math

# --- SAYFA AYARLARI ---
st.set_page_config(page_title="Tümleşik Metraj Motoru", page_icon="🏗️", layout="wide")

st.title("🚀 Tümleşik Şantiye Metraj Motoru v3.0")
st.markdown("""
Bu araç, DXF formatındaki statik planlardan otomatik olarak metraj çıkarır.
* **Demir Metrajı:** Poz yazılarını okuyarak 130+60Ø kuralıyla donatı icmali hazırlar.
* **Kalıp ve Beton:** Geometrik nesneleri (Hatch, Polyline) tarayarak net alan, çevre ve hacim hesaplar.
""")

# --- YARDIMCI FONKSİYONLAR ---
def eleman_tipi_belirle(poz_no, ham_metin):
    poz_upper = str(poz_no).upper()
    metin_upper = str(ham_metin).upper()

    if "DAİRESEL" in metin_upper or "DAIRESEL" in metin_upper or "DK" in poz_upper:
        return "1 - Dairesel Kolon"
    elif "KOLON" in metin_upper or poz_upper.startswith("S"):
        return "2 - Dikdörtgen Kolon"
    elif "KİRİŞ" in metin_upper or "KIRIS" in metin_upper or poz_upper.startswith("K"):
        return "3 - Kiriş"
    elif "PERDE" in metin_upper or poz_upper.startswith("P"):
        return "4 - Perde Duvar"
    elif "DÖŞEME" in metin_upper or "DOSEME" in metin_upper or poz_upper.startswith("D"):
        return "5 - Döşeme"
    elif "RADYE" in metin_upper or "TEMEL" in metin_upper:
        return "6 - Temel / Radye"
    
    harf_ozeti = re.match(r"([A-ZÇĞİÖŞÜ]+)", poz_upper)
    if harf_ozeti and harf_ozeti.group(1) not in ["", "X", "Y"]:
        return f"7 - Özel Grup: {harf_ozeti.group(1)}"
    return "8 - Genel / Belirtilmemiş"

def koordinatlardan_alan_hesapla(noktalar):
    """Gauss Alan Formülü (Shoelace) ile 2D poligon alanı hesaplar"""
    if len(noktalar) < 3: 
        return 0.0
    alan = 0.0
    n = len(noktalar)
    for i in range(n):
        j = (i + 1) % n
        x1 = noktalar[i].x if hasattr(noktalar[i], 'x') else noktalar[i][0]
        y1 = noktalar[i].y if hasattr(noktalar[i], 'y') else noktalar[i][1]
        x2 = noktalar[j].x if hasattr(noktalar[j], 'x') else noktalar[j][0]
        y2 = noktalar[j].y if hasattr(noktalar[j], 'y') else noktalar[j][1]
        alan += (x1 * y2) - (x2 * y1)
    return abs(alan) / 2.0

# --- DOSYA YÜKLEME (ORTAK ALAN) ---
uploaded_file = st.file_uploader("📂 DXF Dosyasını Yükleyin (Her iki metraj için de geçerlidir)", type=['dxf'])

if uploaded_file is not None:
    # DXF dosyasını okuyup hafızaya alma (İşlem bitince geçici dosyayı anında sileriz)
    with tempfile.NamedTemporaryFile(delete=False, suffix=".dxf") as tmp:
        tmp.write(uploaded_file.getvalue())
        tmp_path = tmp.name

    try:
        doc = ezdxf.readfile(tmp_path)
        msp = doc.modelspace()
        tum_layerlar = [layer.dxf.name for layer in doc.layers]
        tum_layerlar.sort()
        olasi_demir_layerlar = [l for l in tum_layerlar if any(k in l.upper() for k in ["POZ", "DONATI", "YAZI", "METRAJ"])]
    except Exception as e:
        st.error(f"❌ DXF okuma hatası: {e}")
        st.stop()
    finally:
        os.remove(tmp_path) # Hafızaya aldıktan sonra temizle

    st.success("Dosya başarıyla yüklendi! Lütfen yapmak istediğiniz işlemi aşağıdaki sekmelerden seçin.")

    # --- SEKMELER (TABS) OLUŞTURMA ---
    tab_demir, tab_kalip_beton = st.tabs(["🔴 Demir Metrajı (Poz Okuyucu)", "🏗️ Kalıp ve Beton Metrajı (Geometri)"])

    # ==========================================
    # SEKME 1: DEMİR METRAJI SİSTEMİ
    # ==========================================
    with tab_demir:
        st.subheader("🔴 Otomatik Demir Metrajı ve İcmal")
        
        col_d1, col_d2 = st.columns(2)
        with col_d1:
            gosterilecek_layerlar = olasi_demir_layerlar + [l for l in tum_layerlar if l not in olasi_demir_layerlar]
            hedef_layer = st.selectbox("🔍 Poz Yazılarının Bulunduğu Layer", options=gosterilecek_layerlar, key="demir_layer")
        
        with col_d2:
            birim_secim_demir = st.selectbox("📏 Çizim Birimi (Ölçek)", ["Santimetre (cm)", "Milimetre (mm)", "Metre (m)"], key="demir_birim")
            
            if "mm" in birim_secim_demir:
                birim_carpani = 0.1
            elif "m" in birim_secim_demir and "cm" not in birim_secim_demir and "mm" not in birim_secim_demir:
                birim_carpani = 100.0
            else:
                birim_carpani = 1.0

        if st.button("⚙️ Demir Metrajını Hesapla ve Excel Oluştur", type="primary", key="btn_demir"):
            with st.spinner("Donatılar analiz ediliyor..."):
                blok_verileri = []
                okunamayan_metinler = []
                sembol_havuzu = r"(?:Ø|∅|fi|fı|Fİ|FI|ƒ|f)"
                cap_regex_kalibi = rf"(\d+[xX]\d*|\d+)\s*{sembol_havuzu}\s*(\d+)"

                for e in msp:
                    if hasattr(e.dxf, 'layer') and str(e.dxf.layer).upper() == hedef_layer.upper():
                        ham_metin = ""
                        poz_no = "-"
                        
                        if e.dxftype() == 'INSERT':
                            if hasattr(e, 'attribs') and e.attribs:
                                for att in e.attribs:
                                    etiket = str(att.dxf.tag).upper()
                                    deger = str(att.dxf.text).strip()
                                    if "POZ" in etiket:
                                        poz_no = deger
                                    ham_metin += deger + " "
                        elif e.dxftype() in ['TEXT', 'MTEXT']:
                            ham_metin = e.dxf.text if e.dxftype() == 'TEXT' else e.plain_text()
                                    
                        ham_metin = ham_metin.strip()
                        
                        if ham_metin:
                            match_cap = re.search(cap_regex_kalibi, ham_metin)
                            if match_cap:
                                adet_str = match_cap.group(1).lower()
                                cap = int(match_cap.group(2))
                                
                                if 'x' in adet_str:
                                    parts = adet_str.split('x')
                                    c1 = int(parts[0]) if parts[0].strip() else 1
                                    c2 = int(parts[1]) if parts[1].strip() else 1
                                    adet = c1 * c2
                                else:
                                    adet = int(adet_str)
                                
                                if poz_no == "-" or poz_no == "":
                                    start_idx = match_cap.start()
                                    onceki_metin = ham_metin[:start_idx]
                                    poz_bul = re.findall(r"\d+", onceki_metin)
                                    if poz_bul:
                                        poz_no = poz_bul[-1] 
                                
                                match_boy = re.search(r"[lL]\s*=?\s*(\d+\.?\d*)", ham_metin)
                                if match_boy:
                                    okunan_deger = float(match_boy.group(1))
                                    boy_cm = okunan_deger * birim_carpani
                                    kural = f"L={okunan_deger} okundu"
                                else:
                                    cap_cm = cap / 10.0
                                    boy_cm = 130.0 + (60.0 * cap_cm)
                                    kural = "130+60Ø Formülü"
                                
                                boy_m = boy_cm / 100.0
                                agirlik = ((cap**2) / 162.2) * boy_m * adet if boy_m > 0 else 0.0
                                eleman_tipi = eleman_tipi_belirle(poz_no, ham_metin)
                                
                                blok_verileri.append({
                                    "Eleman Tipi": eleman_tipi,
                                    "Poz": poz_no,
                                    "Çap (Φ)": cap,
                                    "Adet": adet,
                                    "Boy (m)": round(boy_m, 2),
                                    "Ağırlık (kg)": round(agirlik, 2),
                                    "Hesap Kaynağı": kural,
                                    "Ham Metin": ham_metin
                                })
                            else:
                                okunamayan_metinler.append({"Hatalı Format": ham_metin})

                if blok_verileri:
                    st.success(f"🎉 Toplam {len(blok_verileri)} adet donatı kalemi işlendi.")
                    
                    df = pd.DataFrame(blok_verileri)
                    try:
                        df['Poz_Siralama'] = pd.to_numeric(df['Poz'], errors='coerce')
                        df = df.sort_values(by=['Eleman Tipi', 'Poz_Siralama']).drop(columns=['Poz_Siralama'])
                    except:
                        df = df.sort_values(by=['Eleman Tipi', 'Poz'])

                    pivot_icmal = df.pivot_table(
                        values='Ağırlık (kg)', 
                        index='Eleman Tipi', 
                        columns='Çap (Φ)', 
                        aggfunc='sum', 
                        margins=True, 
                        margins_name='GENEL TOPLAM'
                    ).fillna(0).round(2)

                    d_tab1, d_tab2 = st.tabs(["📊 Eleman Bazlı İcmal (Pivot)", "📋 Tüm Poz Kayıtları"])
                    with d_tab1: st.dataframe(pivot_icmal, use_container_width=True)
                    with d_tab2: st.dataframe(df, use_container_width=True)

                    if okunamayan_metinler:
                        st.warning(f"⚠️ {len(okunamayan_metinler)} adet yazının formatı anlaşılamadı.")
                        with st.expander("Okunamayan Metinleri Gör"):
                            st.dataframe(pd.DataFrame(okunamayan_metinler))

                    excel_buffer = io.BytesIO()
                    with pd.ExcelWriter(excel_buffer, engine='xlsxwriter') as writer:
                        df.to_excel(writer, sheet_name="TUM_KAYITLAR", index=False)
                        pivot_icmal.to_excel(writer, sheet_name="ELEMAN_BAZLI_ICMAL")
                        if okunamayan_metinler:
                            pd.DataFrame(okunamayan_metinler).to_excel(writer, sheet_name="KAYIP_VERILER", index=False)
                    
                    st.download_button(
                        label="⬇️ Excel İcmal Raporunu İndir",
                        data=excel_buffer.getvalue(),
                        file_name=uploaded_file.name.replace(".dxf", "_Demir_Metraj.xlsx"),
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        type="primary"
                    )
                else:
                    st.error("Seçilen layer'da donatı formatına uygun metin bulunamadı.")

    # ==========================================
    # SEKME 2: KALIP VE BETON METRAJI MOTORU
    # ==========================================
    with tab_kalip_beton:
        st.subheader("🏗️ Geometrik Kalıp ve Beton Hesabı")
        
        col_k1, col_k2, col_k3 = st.columns(3)
        with col_k1:
            secilen_kalip = st.multiselect("🔨 Kalıp Layerları (Çevre Hsr.)", options=tum_layerlar, key="kalip_layer")
        with col_k2:
            secilen_beton = st.multiselect("🧊 Beton Layerları (Alan/Hacim Hsr.)", options=tum_layerlar, key="beton_layer")
        with col_k3:
            cizim_birimi_kb = st.selectbox("📏 Çizim Birimi", ["Metre (m)", "Santimetre (cm)", "Milimetre (mm)"], index=1, key="kb_birim")
            kat_yuksekligi = st.number_input("Kat Yüksekliği (m)", min_value=0.0, value=3.0, step=0.1, key="kb_yukseklik")

        # Katsayı hesaplamaları
        uzunluk_katsayisi = {"Metre (m)": 1.0, "Santimetre (cm)": 0.01, "Milimetre (mm)": 0.001}[cizim_birimi_kb]
        alan_katsayisi = uzunluk_katsayisi ** 2 

        if st.button("⚙️ Kalıp ve Beton Metrajını Hesapla", type="primary", key="btn_kalip"):
            if not secilen_kalip and not secilen_beton:
                st.warning("👈 Lütfen Kalıp veya Beton için en az bir layer seçin.")
            else:
                with st.spinner("Geometrik nesneler taranıyor..."):
                    toplam_cevre = 0.0
                    toplam_alan = 0.0
                    sayac_kalip = 0
                    sayac_beton = 0

                    kalip_upper = [s.upper() for s in secilen_kalip]
                    beton_upper = [s.upper() for s in secilen_beton]

                    for entity in msp:
                        if not hasattr(entity.dxf, 'layer'): continue
                        layer_adi = entity.dxf.layer.upper()
                        
                        is_kalip = layer_adi in kalip_upper
                        is_beton = layer_adi in beton_upper

                        if not (is_kalip or is_beton): continue

                        # HATCH NESNELERİ
                        if entity.dxftype() == 'HATCH':
                            try:
                                paths = from_hatch(entity)
                                for path in paths:
                                    points = list(path.flattening(distance=0.01))
                                    if is_kalip:
                                        for i in range(len(points) - 1):
                                            toplam_cevre += math.dist((points[i].x, points[i].y), (points[i+1].x, points[i+1].y))
                                        sayac_kalip += 1
                                    if is_beton:
                                        toplam_alan += koordinatlardan_alan_hesapla(points)
                                        sayac_beton += 1
                            except: continue
                        
                        # POLYLINE NESNELERİ
                        elif entity.dxftype() == 'LWPOLYLINE':
                            points = entity.get_points('xy')
                            if is_kalip:
                                p_len = 0.0
                                for i in range(len(points) - 1):
                                    p_len += math.dist(points[i], points[i+1])
                                if entity.closed:
                                    p_len += math.dist(points[-1], points[0])
                                toplam_cevre += p_len
                                sayac_kalip += 1
                                
                            if is_beton and entity.closed:
                                toplam_alan += koordinatlardan_alan_hesapla(points)
                                sayac_beton += 1

                    # --- SONUÇLAR ---
                    net_cevre_m = toplam_cevre * uzunluk_katsayisi
                    net_alan_m2 = toplam_alan * alan_katsayisi
                    toplam_kalip_m2 = net_cevre_m * kat_yuksekligi
                    toplam_beton_m3 = net_alan_m2 * kat_yuksekligi

                    st.success("Tüm Geometrik Hesaplamalar Tamamlandı!")
                    
                    res_c1, res_c2 = st.columns(2)
                    with res_c1:
                        st.info("### 🔨 KALIP METRAJI")
                        st.metric("Toplam Kalıp Alanı", f"{toplam_kalip_m2:.2f} m²")
                        st.write(f"Okunan Geometri: **{sayac_kalip} Adet**")
                        st.write(f"Net Çevre Uzunluğu: **{net_cevre_m:.2f} m**")
                        
                    with res_c2:
                        st.info("### 🧊 BETON METRAJI")
                        st.metric("Toplam Beton Hacmi", f"{toplam_beton_m3:.2f} m³")
                        st.write(f"Okunan Geometri: **{sayac_beton} Adet**")
                        st.write(f"Net Zemin Alanı: **{net_alan_m2:.2f} m²**")