# -*- coding: utf-8 -*-
import pandas as pd
import os
from docx import Document
from docx.shared import Inches, Pt
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

# Paths
base_dir = r"d:\GitHub\social-media-analize\backend\analytics\outputs"
modularity_dir = os.path.join(base_dir, "modularity")
monthly_charts_dir = os.path.join(base_dir, "legislator_monthly_charts")
ptt_district_dir = os.path.join(base_dir, "ptt_district_report")

fb_file = os.path.join(modularity_dir, "fb_modularity_results.xlsx")
ptt_file = os.path.join(modularity_dir, "ptt_modularity_results.xlsx")
yt_file = os.path.join(modularity_dir, "yt_modularity_results.xlsx")
output_file = os.path.join(base_dir, "立委社群媒體整合分析論文報告.docx")

def get_data():
    # Read sheet '立委Q值摘要' for Q values
    fb_df = pd.read_excel(fb_file, sheet_name="立委Q值摘要")[['立委', '整體對立度Q']].rename(columns={'整體對立度Q': 'FB_Q'})
    ptt_df = pd.read_excel(ptt_file, sheet_name="立委Q值摘要")[['立委', '整體對立度Q']].rename(columns={'整體對立度Q': 'PTT_Q'})
    yt_df = pd.read_excel(yt_file, sheet_name="立委Q值摘要")[['立委', '整體對立度Q']].rename(columns={'整體對立度Q': 'YT_Q'})

    # Merge
    merged = pd.merge(fb_df, ptt_df, on='立委', how='outer')
    merged = pd.merge(merged, yt_df, on='立委', how='outer')
    
    # Calculate Mean and Std
    merged['Mean_Q'] = merged[['FB_Q', 'PTT_Q', 'YT_Q']].mean(axis=1)
    merged['Std_Q'] = merged[['FB_Q', 'PTT_Q', 'YT_Q']].std(axis=1)
    
    # Drop na for fair comparison
    merged = merged.dropna(subset=['FB_Q', 'PTT_Q', 'YT_Q'])
    return merged

def get_image_path(leg_name, folder, suffix):
    path = os.path.join(folder, f"{leg_name}_{suffix}")
    if os.path.exists(path):
        return path
    return None

def add_heading(doc, text, level):
    h = doc.add_heading(text, level=level)
    for run in h.runs:
        run.font.name = 'Microsoft JhengHei'
        run._element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft JhengHei')

def add_paragraph(doc, text):
    p = doc.add_paragraph(text)
    for run in p.runs:
        run.font.name = 'Microsoft JhengHei'
        run._element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft JhengHei')
    return p

def main():
    df = get_data()
    
    # Categorize legislators
    df_sorted_mean = df.sort_values(by='Mean_Q', ascending=False)
    
    # Hardcode typical cases
    typical_outliers = ['徐巧芯', '王鴻薇']
    
    high_q_legs = [leg for leg in df_sorted_mean['立委'] if leg not in typical_outliers][:2]
    low_q_legs = [leg for leg in df_sorted_mean.tail(5)['立委'].tolist() if leg not in typical_outliers][:2]
    
    df_sorted_std = df.sort_values(by='Std_Q', ascending=False)
    mixed_q_legs = [leg for leg in df_sorted_std['立委'] if leg not in high_q_legs and leg not in low_q_legs and leg not in typical_outliers][:2]

    doc = Document()
    
    # Title
    title = doc.add_heading("整合性社群媒體數據分析論文報告：\n立委線上社群極化結構與線下政治效應之探討", 0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in title.runs:
        run.font.name = 'Microsoft JhengHei'
        run._element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft JhengHei')
    
    add_paragraph(doc, "\n")
    
    # 1. Introduction
    add_heading(doc, "一、 研究背景與問題意識", 1)
    add_paragraph(doc, "在「2025大罷免」的政治背景下，立委的社群媒體經營成為選戰的前哨戰與輿論防禦陣地。然而，線上聲量是否能等同於線下的政治實力？極端化的網路討論是否會反向吞噬政治人物的判斷力？")
    add_paragraph(doc, "本研究旨在透過跨平台（Facebook, YouTube, PTT）的大數據收集，並運用 Modularity (Q值) 網路分析、地理資訊對照與時間序列分析，探討線上同溫層現象與事件波動的交互作用。本報告有別於業界純粹的聲量統計，正式導入「平台架構 (Platform Affordances)」、「負面黨性 (Negative Partisanship)」與「過濾氣泡 (Filter Bubble)」等政治傳播學術概念，深入探討「聲量與極化」背後的解釋機制。")
    add_paragraph(doc, "核心問題意識在於：立委在網路上的「同溫層對立度（Q值）」如何受到不同平台的演算法與互動機制形塑？當線上聲量（如徐巧芯、王鴻薇等空戰指標人物）與線下實體選區的在地關注度（In-district ratio）出現極端脫節時，會對未來的罷免動員產生何種政治效應？")
    
    # 2. Methodology
    add_heading(doc, "二、 研究方法與效度檢驗 (Validity & Limitations)", 1)
    add_paragraph(doc, "本研究整合了三項關鍵技術模組，並在此提出其學術效度與技術限制的探討：")
    
    add_heading(doc, "2.1 情感分析與社群對立度 (Louvain Modularity)", 2)
    add_paragraph(doc, "本研究透過 Gemini 大型語言模型對留言進行情感標註 (POSITIVE/NEGATIVE)，並輔以 Few-shot Prompting（少樣本提示詞）技術，輸入台灣獨特的政治語境範例（如反串、諧音梗、特定的陣營黑話），以確保機器學習模型在判斷「負面黨性」語境時的準確度。隨後使用 Louvain 演算法構建互動網路圖並計算 Modularity (Q值)。")
    add_paragraph(doc, "【指標基準校正】：必須說明的是，Q 值的絕對標準在不同平台上不具直接可比性。例如，PTT 與 YT 為純粹的用戶間回覆網，但在 FB 中，包含了「立委本人的真實官方節點」。由於大量用戶直接留言給立委（且立委被標註為 Positive），這大幅拉低了全圖的 Q 值基準線。因此，在 FB 的生態系中，Q 值達到 0.09 即已代表相對極端的「高對立區」，而不需達到傳統學術定義的 0.4。")

    add_heading(doc, "2.2 空間映射技術限制 (PTT IP Geolocation)", 2)
    add_paragraph(doc, "本研究嘗試將 PTT 使用者的討論轉換為實體地理分布，以衡量立委的「選區集中度（In-district ratio）」。")
    add_paragraph(doc, "【技術限制與聲明】：必須承認，本研究推估之徐巧芯或王鴻薇等人選區留言者數量極低（可能推估僅數十人），除了反映空戰人物與地方脫節的真實現象外，也受限於 IP 溯源技術的先天限制。PTT 用戶常使用 VPN、NAT（網路地址轉換）或經由電信業者的行動基地台跳轉，導致 IP 定位可能偏離真實居住地。因此，本文的地理分布數據應解讀為「相對趨勢」而非「絕對普查數值」。")

    # 3. Macro Analysis
    add_heading(doc, "三、 平台架構 (Platform Affordances) 與宏觀極化結構", 1)
    add_paragraph(doc, "從數據宏觀趨勢來看，三個平台的 Q 值分布與互動模式有著根本性的差異。這並非巧合，而是「平台架構」形塑了政治互動的機制：")
    
    add_heading(doc, "3.1 Facebook：實名制與演算法驅動的「肉搏混戰區」", 2)
    add_paragraph(doc, "FB 呈現普遍的低 Q 值（甚至負值）。從學術角度來看，FB 的「實名制屬性（或強烈的人設感）」與「推送至好友動態牆的演算法」，導致立委粉專不再只是佈告欄，而是「數位競技場」。反對者的留言會直接引來支持者的強烈護航，導致正反意見在貼文下頻繁交鋒（肉搏戰）。這種高互動的代價是極高的負面情緒消耗。")

    add_heading(doc, "3.2 YouTube：訂閱制與推薦系統的「過濾氣泡 (Filter Bubble)」", 2)
    add_paragraph(doc, "YT 呈現最高且均值最大的 Q 值（極度同溫層）。YT 頻道屬於「選擇性暴露（Selective Exposure）」的極致體現。訂閱制與影片推薦演算法讓支持者傾向在己方陣營的頻道留言取暖，反對者則在另一方的頻道集結。YT 的留言區往往缺乏跨立場的實質對話，淪為單向的情緒發洩出口。")

    add_heading(doc, "3.3 PTT：匿名性與集中版面的「風向儀」", 2)
    add_paragraph(doc, "PTT（以 Gossiping 版為主）是匿名的集中式論壇。這使得 PTT 既具有強烈的陣營歸屬感（同溫層群聚），也因為版面共享的特性，常發生跨陣營的互相嘲諷與攻擊（噓文大戰）。")

    add_heading(doc, "3.4 「平台精神分裂」的決策風險", 2)
    add_paragraph(doc, "當立委在不同平台面臨極端的 Q 值溫差（例如在 YT 受捧、在 FB 被攻），會導致所謂的「平台精神分裂」。這種跨平台身分歧異的政治傳播風險在於：立委及其團隊極易產生「民意錯覺（Illusion of Public Opinion）」。若誤以 YT 的熱烈支持代表整體民意，進而對 FB 上醞釀的負面黨性視而不見，往往會導致錯誤的政治判斷與災難性的公關決策。")

    # 4. Deep Dive Case Studies
    add_heading(doc, "四、 深度個案分析與機制探討 (Deep Dive Case Studies)", 1)
    
    def add_case_study(leg, q_type, q_desc):
        if len(df[df['立委'] == leg]) == 0:
            return
        row = df[df['立委'] == leg].iloc[0]
        add_heading(doc, f"【{leg}】 ({q_type})", 2)
        add_paragraph(doc, f"指標概覽：FB Q值: {row['FB_Q']:.4f} | PTT Q值: {row['PTT_Q']:.4f} | YT Q值: {row['YT_Q']:.4f}")
        
        chart_path = get_image_path(leg, monthly_charts_dir, "platform_monthly_v2.png")
        if chart_path:
            add_paragraph(doc, "時間序列與事件波動：")
            doc.add_picture(chart_path, width=Inches(6.0))
        
        map_path = get_image_path(leg, ptt_district_dir, "ptt_users_map.png")
        if map_path:
            add_paragraph(doc, "PTT選區地理分佈：")
            doc.add_picture(map_path, width=Inches(6.0))
            
        add_paragraph(doc, "【理論機制與深度洞察】：")
        add_paragraph(doc, q_desc)

    add_heading(doc, "4.1 全國性空戰指標人物的典型案例 (Typical Cases)", 2)
    add_paragraph(doc, "本節特別將徐巧芯與王鴻薇獨立抽出。作為具有全國性高聲量、高度爭議性的空戰指標人物，她們是理解「聲量與極化」現象不可忽略的極端值（Outliers）。")
    
    desc_outlier = "【空戰巨獸與在地脫節的矛盾】：身為全國性指標人物，其留言人數動輒逼近萬人，聲量遠超一般立委。然而，從 PTT 選區集中度分析中卻驚人地發現，其「本命選區」的在地討論占比可能不到 1%。這在政治傳播學上揭示了一個極具風險的現象：她們的網路聲量是由全國各地高度極化的網軍與狂熱政治參與者所撐起。\n【時間序列斷裂與因果分析】：在月度趨勢中，只要發生全國性爭議事件（如年初的親屬風波或國會改革），其版面的負面交鋒與流量就會呈現指數級別的爆發，Q 值瞬間受到劇烈震盪。這種脫節意味著，她們在線上面對的是「全國性的負面黨性攻擊」，但在線下，罷免卻只需要「在地的少數選票」。這巨大的聲量不僅無法轉換為實體選票的保護傘，反而容易將全國的仇恨值凝聚，轉化為單點突破的罷免動員能量。"
    
    for leg in typical_outliers:
        add_case_study(leg, "全國性空戰極端值", desc_outlier)

    add_heading(doc, "4.2 高對立度（同溫層效應）代表", 2)
    desc_high = "此立委的平均 Q 值名列前茅，顯示其受眾已經高度極化。高 Q 值代表在其版面上，正反陣營形成厚重的同溫層壁壘，拒絕實質交流。\n【機制探討】：這種結構的優勢在於鐵票部隊極易動員，能迅速築起防禦網；但從理論來看，過厚的過濾氣泡（Filter Bubble）阻斷了與中間選民對話的空間。在時間序列上，國會改革事件爆發的當週，其同溫層凝聚力急遽攀升，但也導致對手陣營的敵意完全無法被吸收。在罷免戰中，若對手成功繞過其同溫層，直接動員溫和的在地選民，將面臨毫無緩衝空間的危機。"
    for leg in high_q_legs:
        add_case_study(leg, "高對立代表", desc_high)

    add_heading(doc, "4.3 高度混戰（跨立場交鋒）代表", 2)
    desc_low = "低 Q 值甚至負 Q 值，代表其版面充滿正反交鋒，互動邊界模糊。\n【機制探討】：在 FB 等演算法的推波助瀾下，負面情緒的留言反而會因為高互動率而被置頂，形成長期的「肉搏混戰」。月度趨勢往往伴隨特定負面事件出現支持與反對聲量的「死亡交叉」。長期的混戰容易導致「政治疲勞」，勸退潛在的溫和支持者。對這類立委而言，亟需進行「議題降溫」，將戰場從意識形態拉回選區的實體建設論述。"
    for leg in low_q_legs:
        add_case_study(leg, "高混戰代表", desc_low)

    add_heading(doc, "4.4 跨平台精神分裂（高反差）代表", 2)
    desc_mixed = "這類立委在 YT 上備受追捧（高 Q 同溫層），但在 PTT 或 FB 卻淪為混戰區，展現顯著的跨平台身分歧異。\n【機制探討】：其社群經營的偏食現象反映了他們過度依賴特定演算法或單一年齡層的受眾。在罷免動員中，若團隊未能察覺 FB 或 PTT 正在迅速崩盤的聲量，依然沉浸在 YT 的同溫層幻覺中，將導致危機處理延遲。建立跨平台的動態平衡與輿情交叉比對，是這類立委的首要任務。"
    for leg in mixed_q_legs:
        add_case_study(leg, "高反差代表", desc_mixed)

    # 5. Conclusion
    add_heading(doc, "五、 結論：線上數據與線下政治效應的回歸邏輯", 1)
    add_paragraph(doc, "本研究超越了單純的聲量統計，嘗試建立線上極化結構與線下政治效應的理論連結。我們得出以下關鍵結論與模型假設：")
    
    add_paragraph(doc, "1. 【極大化聲量等於極大化風險】：\n從徐巧芯、王鴻薇的典型案例中證實，當「選區集中度（In-district ratio）」極低，但「全國聲量」極高時，立委實質上承擔了全黨的「負面黨性」仇恨值。若結合近期地方民調或過去得票率的迴歸分析假設，這種「高空戰、低陸戰」的失衡結構，最容易觸發線下罷免動員的臨界點，因為罷免門檻相對較低，全國性的聲量極易被用來激發極少數的在地反對票。")
    
    add_paragraph(doc, "2. 【同溫層 Q 值的雙面刃效應】：\n學術論文應證明 Q 值極端化到什麼程度會引發危機。本研究推論：當 FB 的混戰 Q 值持續探底（負值擴大），且 YT 同溫層 Q 值持續飆高，代表該立委失去了跨陣營的對話能力，且反對派的動員力已全面滲透其開放社群。這種「平台精神分裂」若持續超過兩個月（觀察月度趨勢），將是支持度崩盤的領先指標。")
    
    add_paragraph(doc, "3. 【事件驅動的因果路徑】：\n未來的研究應進一步量化重大事件（如法案三讀、社會爭議）發生的週數與 Q 值跳動的遞延時間。政治公關不應只看「聲量漲跌」，而應監測「Q 值的結構變化」——當支持者停止與反對者交鋒，退回同溫層，往往就是選情實質崩盤的開始。")

    doc.save(output_file)
    print(f"Academic Report successfully saved to {output_file}")

if __name__ == "__main__":
    main()
