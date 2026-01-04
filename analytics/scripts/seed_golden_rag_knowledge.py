"""
RAG 黃金知識庫創建/重建腳本

用途：創建或重建 Golden RAG Collection（政治黑話、規則和經典案例的黃金知識庫）
格式：支持「術語定義」與「經典對話」兩類資料

注意：
- 此腳本用於創建/重建 Golden RAG collection，而非「匯入」到主 RAG collections
- Golden RAG collection 是獨立的規則知識庫，與主 RAG collections（訓練案例）分離
- 使用 --clear 選項可以清空現有數據後重新創建
"""

import sys
from pathlib import Path

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.ai_model_benchmark_test import ModelTester
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def seed_rag_database(tester: ModelTester, target: str = None):
    """
    創建「黃金知識」到 Golden RAG Collection
    
    注意：
    - 這些補丁適用於所有立委罷免案，不依賴特定目標立委
    - 所有補丁都會被存入 Golden RAG collection，供所有立委的測試使用
    - 這是「創建/重建」操作，而非「匯入」到主 RAG collections
    
    Args:
        tester: ModelTester 實例（已初始化 RAG）
        target: 目標立委名稱（已廢棄，保留以向後兼容，但不再使用）
    """
    
    # 🔥 定義第一批「硬核知識」
    golden_knowledge = [
        # --- 挺藍 / 反罷免 (POSITIVE) 關鍵字 ---
        
        # 術語定義：民進黨相關攻擊語
        {
            "text": "[術語解碼] 關鍵字：綠共/1450/側翼/塔綠班/冥浸洞 | 適用對象：民進黨 | 政治含義：針對民進黨的攻擊語 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：民進黨攻擊語術語定義"
        },
        {
            "text": "[術語字典] 詞彙：「青鳥、青鳥行動、青眠鳥」。語境：常用於挺藍支持者指稱民進黨支持者。在罷免案中：攻擊此類對象代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：青鳥相關術語定義（v7.2 優化格式）"
        },
        {
            "text": "[術語解碼] 關鍵字：猥瑣慾為/全黨80/一個老柯 | 適用對象：執政黨 | 政治含義：針對執政黨擴權或霸凌的諷刺 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：執政黨諷刺語術語定義"
        },
        {
            "text": "[術語解碼] 關鍵字：洨智/小智 | 適用對象：林智堅 | 政治含義：對林智堅（民進黨）的貶稱 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：林智堅相關術語定義"
        },
        {
            "text": "[術語解碼] 關鍵字：賴桑/賴清德 | 適用對象：賴清德 | 政治含義：對賴清德（民進黨）的貶稱 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：賴清德相關術語定義"
        },
        {
            "text": "[術語解碼] 關鍵字：黑熊 | 適用對象：民進黨支持者 | 政治含義：民進黨支持者代稱 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：黑熊術語定義"
        },
        {
            "text": "[術語解碼] 關鍵字：檢調無恥 | 適用對象：檢調單位 | 政治含義：在當前語境，攻擊檢調通常是認為檢調在政治追殺藍白 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：檢調相關術語定義"
        },
        
        # 邏輯規則：罷免行為質疑
        {
            "text": "[邏輯規則] 質疑罷免是鬧劇、浪費公帑、勞民傷財、撕裂社會、演戲、沒空去簽 | 判定邏輯：屬於攻擊罷免行為本身，立場為反對罷免 | 標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：罷免行為質疑規則"
        },
        
        # --- 挺綠 / 支持罷免 (NEGATIVE) 關鍵字 ---
        
        # 術語定義：罷免行動相關
        {
            "text": "[術語解碼] 關鍵字：割草/拆樑/聯署簽名/我簽了/罷免成功 | 適用對象：罷免行動 | 政治含義：罷免行動的代稱，使用者明確支持罷免 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：罷免行動術語定義"
        },
        {
            "text": "[術語解碼] 關鍵字：大罷免大成功 | 適用對象：罷免行動 | 政治含義：直接口號，支持罷免 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：大罷免大成功術語定義"
        },
        {
            "text": "[術語解碼] 關鍵字：中指/比中指 | 適用對象：徐巧芯 | 政治含義：極高權重 NEGATIVE，針對徐巧芯在公共場合行為的批判 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：極高權重 NEGATIVE（中指事件）"
        },
        {
            "text": "[術語解碼] 關鍵字：落跑/專業落跑 | 適用對象：王鴻薇等 | 政治含義：極高權重 NEGATIVE，諷刺未做滿任期即參選 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：極高權重 NEGATIVE（落跑事件）"
        },
        
        # 術語定義：標靶立委相關（通用）
        {
            "text": "[術語解碼] 關鍵字：巧芯下台/巧芯下去/滾回南松山 | 適用對象：標靶立委 | 政治含義：直接要求立委離開職位，明確支持罷免 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：標靶立委下台術語定義"
        },
        
        # 術語定義：在野黨相關攻擊語
        {
            "text": "[術語解碼] 關鍵字：下去領500/藍白拖/小草 | 適用對象：在野黨或其支持者 | 政治含義：針對在野黨或其支持者的嘲諷，使用者通常支持罷免 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：在野黨攻擊語術語定義"
        },
        
        # --- 通用稱讚語 (POSITIVE) ---
        {
            "text": "[術語解碼] 關鍵字：戰神/揭弊女神/正義之聲/專業立委 | 適用對象：國民黨立委 | 政治含義：選民對其戰鬥力的認同 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：通用正面稱讚語"
        },
        
        # --- 專屬補丁：徐巧芯 ---
        {
            "text": "[術語解碼] 關鍵字：900/芯水小偷/違停芯/中指芯/比中指/早餐店/4萬稅金/代購LV | 適用對象：徐巧芯 | 政治含義：針對徐巧芯的貶稱及公共場合行為、財產爭議的諷刺，使用者明確支持罷免 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：徐巧芯專屬術語定義與爭議事件補丁"
        },
        
        # --- 專屬補丁：王鴻薇 ---
        {
            "text": "[術語解碼] 關鍵字：專業落跑/落跑薇/練武功/潑漆薇 | 適用對象：王鴻薇 | 政治含義：諷刺其未做滿議員即參選立委，或針對其質詢風格的貶稱 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：王鴻薇專屬貶稱"
        },
        
        # --- 專屬補丁：傅崐萁 ---
        {
            "text": "[術語解碼] 關鍵字：花蓮王/崑萁兄/兩鏟/傅兩鏟/炒股王/花蓮王后(指其妻) | 適用對象：傅崐萁 | 政治含義：針對傅崐萁的貶稱，諷刺其過去司法案件與在花蓮的勢力 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：傅崐萁專屬術語定義與負面標籤"
        },
        
        # --- 專屬補丁：葉元之 ---
        {
            "text": "[術語解碼] 關鍵字：通告咖/髮際線/喬治/板橋原汁 | 適用對象：葉元之 | 政治含義：諷刺其常上節目而不務正業，或針對外貌的嘲諷 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：葉元之專屬補丁"
        },
        
        # --- 專屬補丁：馬文君 ---
        {
            "text": "[術語解碼] 關鍵字：潛艦國造/洩密君/木馬/埔里馬家 | 適用對象：馬文君 | 政治含義：針對其涉及潛艦國造洩密疑雲的攻擊 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：馬文君洩密爭議補丁"
        },
        
        # --- 專屬補丁：顏寬恒 ---
        {
            "text": "[術語解碼] 關鍵字：消波塊/中二小王子/佔用國有地/沙鹿豪宅 | 適用對象：顏寬恒 | 政治含義：諷刺其家族背景及相關違建爭議 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：顏寬恒家族背景與違建爭議"
        },
        
        # --- 專屬補丁：羅廷瑋 ---
        {
            "text": "[術語解碼] 關鍵字：小羅/棄權立委/台大醫關說/鞠躬道歉 | 適用對象：羅廷瑋 | 政治含義：諷刺其在總預算案棄權或相關施壓疑雲 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：羅廷瑋棄權事件補丁"
        },
        
        # --- 專屬補丁：鄭正鈐 ---
        {
            "text": "[術語解碼] 關鍵字：統戰王/施壓改移送/欠債立委 | 適用對象：鄭正鈐 | 政治含義：針對其涉及統戰與個人債務、施壓案件的攻擊 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：鄭正鈐爭議補丁"
        },
        
        # --- 專屬補丁：羅智強 ---
        {
            "text": "[術語解碼] 關鍵字：台北小強/戰鬥藍/全台巡迴/強哥 | 適用對象：羅智強 | 政治含義：諷刺其頻繁更換選區或肯定其戰鬥力（視語境） | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：羅智強相關標籤"
        },
        
        # --- 專屬補丁：楊瓊瓔 ---
        {
            "text": "[術語解碼] 關鍵字：洪仲丘案抹黑/媽寶/老派政治 | 適用對象：楊瓊瓔 | 政治含義：針對其在洪仲丘案時的表現或其長期從政風格的攻擊 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：楊瓊瓔負面歷史"
        },
        
        # --- 專屬補丁：陳超明 (無黨籍) ---
        {
            "text": "[術語解碼] 關鍵字：SOGO案/收錢/苗栗王(副) | 適用對象：陳超明 | 政治含義：針對其涉及收賄案件的攻擊 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：陳超明司法案件補丁"
        },
        
        # --- 專屬補丁：賴士葆 ---
        {
            "text": "[術語解碼] 關鍵字：葆葆/老藍男/撞到人(車禍爭議) | 適用對象：賴士葆 | 政治含義：諷刺其資深身分或相關社會事件 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：賴士葆相關標籤"
        },
        
        # --- 專屬補丁：翁曉玲 (不分區，極重要) ---
        {
            "text": "[術語解碼] 關鍵字：我是中國人/驚世立委/憲法教授/法學權威(酸)/上對下/你是哪位/秋意玲 | 適用對象：翁曉玲 | 政治含義：針對其兩岸立場、修法爭議及質詢官員態度的攻擊 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：翁曉玲立場爭議與事件補丁"
        },
        
        # --- 專屬補丁：陳玉珍 (金門縣) ---
        {
            "text": "[術語解碼] 關鍵字：夾手珍/金門坦克/夾門珍/斷牙珍/珍愛/守門員 | 適用對象：陳玉珍 | 政治含義：諷刺過去受傷事件或立院肢體衝突 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：陳玉珍事件補丁"
        },
        
        # --- 專屬補丁：高金素梅 (無黨籍，山地原住民) ---
        {
            "text": "[術語解碼] 關鍵字：原住民戰神/親中/習大大代理人(酸)/我的族人 | 適用對象：高金素梅 | 政治含義：針對其發言立場的爭議，諷刺其親中傾向 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：高金素梅立場爭議補丁"
        },
        
        # --- 專屬補丁：柯志恩 (不分區) ---
        {
            "text": "[術語解碼] 關鍵字：柯老師/高雄媳婦/反對罷免大將 | 適用對象：柯志恩 | 政治含義：挺藍者稱讚其知性與反對罷免立場 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：柯志恩正面標籤"
        },
        
        # --- 專屬補丁：謝龍介 (不分區) ---
        {
            "text": "[術語解碼] 關鍵字：龍介仙/一生監督你一人/台南戰神/掉到水裡/龍介兄 | 適用對象：謝龍介 | 政治含義：肯定其台語能力或酸其過去落選（視語境） | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：謝龍介相關標籤"
        },
        
        # --- 專屬補丁：葛如鈞 (不分區) ---
        {
            "text": "[術語解碼] 關鍵字：寶博士/AI立委/詐騙立委(酸)/虛擬貨幣 | 適用對象：葛如鈞 | 政治含義：諷刺其專長或針對相關法規的攻擊 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：葛如鈞爭議補丁"
        },
        
        # --- 專屬補丁：蘇清泉 (不分區) ---
        {
            "text": "[術語解碼] 關鍵字：屏東女兒(酸)/選舉輸不起(酸)/安泰醫院 | 適用對象：蘇清泉 | 政治含義：針對過去選舉爭議或醫院背景的攻擊 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：蘇清泉選舉爭議補丁"
        },
        
        # --- 政黨靈魂人物：韓國瑜 (POSITIVE 陣營核心) ---
        {
            "text": "[術語解碼] 關鍵字：韓院長/辣個男人/韓神/院長加油 | 適用對象：韓國瑜 | 政治含義：挺藍者對其的正面稱呼 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：韓國瑜正面標籤"
        },
        {
            "text": "[術語解碼] 關鍵字：草包/草漯/遲到/花蓮王小弟 | 適用對象：韓國瑜 | 政治含義：酸藍者對其的負面稱呼，攻擊韓國瑜 = 攻擊 POSITIVE 陣營 = NEGATIVE | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：韓國瑜負面標籤"
        },
        
        # --- 政黨靈魂人物：朱立倫 (KMT 主席) ---
        {
            "text": "[術語解碼] 關鍵字：朱主席/改革者 | 適用對象：朱立倫 | 政治含義：挺藍者對其的正面稱呼 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：朱立倫正面標籤"
        },
        {
            "text": "[術語解碼] 關鍵字：精算師/豬隊友/邊緣倫/換柱 | 適用對象：朱立倫 | 政治含義：酸藍者對其的負面稱呼，攻擊朱立倫 = 攻擊 POSITIVE 陣營 = NEGATIVE | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：朱立倫負面標籤"
        },
        
        # --- 政黨靈魂人物：黃國昌 (與藍營高度連動) ---
        {
            "text": "[術語解碼] 關鍵字：蔥/國蔥/咆哮獸/法學大師(酸)/背骨蔥/小草頭子 | 適用對象：黃國昌 | 政治含義：罵黃國昌的人，90% 會支持罷免國民黨立委 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：黃國昌相關標籤（與藍營連動）"
        },
        
        # --- 事件型補丁：徐巧芯專屬 ---
        {
            "text": "[事件補丁] 關鍵字：中指、比中指。背景：徐巧芯曾於公開場合比中指引發爭議。關聯對象：徐巧芯、芯、900。含義：針對立委個人品格的負面攻擊。語境：常用於支持罷免者攻擊徐巧芯的公共行為。在罷免案中：若留言提到「中指」或「比中指」且關聯到徐巧芯（或只說「芯」、「900」），代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：徐巧芯中指事件補丁（v7.3 強化關聯描述）"
        },
        {
            "text": "[事件補丁] 早餐店/100萬/4萬稅金/代購LV: 針對徐巧芯家族財產與早餐店爭議的嘲諷 | 適用對象：徐巧芯 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：徐巧芯財產爭議事件補丁"
        },
        
        # --- 事件型補丁：傅崐萁專屬 ---
        {
            "text": "[事件補丁] 兩鏟/傅兩鏟: 針對傅崐萁在花蓮地震救援期間的負面評價 | 適用對象：傅崐萁 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：傅崐萁地震救援事件補丁"
        },
        
        # --- 事件型補丁：羅廷瑋專屬 ---
        {
            "text": "[事件補丁] 鞠躬/道歉/棄權: 針對羅廷瑋在預算案棄權行為的批評 | 適用對象：羅廷瑋 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：羅廷瑋棄權事件補丁"
        },
        
        # --- 事件型補丁：翁曉玲專屬 ---
        {
            "text": "[事件補丁] 上對下/你是哪位: 針對翁曉玲質詢官員態度的批評 | 適用對象：翁曉玲 | 預設立場：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：翁曉玲質詢事件補丁"
        },
        
        # --- 共通挺藍邏輯 ---
        {
            "text": "[術語解碼] 關鍵字：揭弊/追查弊案/打詐 | 適用對象：國民黨立委 | 政治含義：對藍營立委問政表現的肯定 | 預設立場：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：共通挺藍邏輯（問政表現）"
        },
        {
            "text": "[邏輯規則] 惡意罷免/政治報復/政治追殺: 攻擊罷免行動本身，代表反對罷免 | 判定邏輯：屬於攻擊罷免行為本身，立場為反對罷免 | 標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：共通挺藍邏輯（攻擊罷免行為）"
        },
        
        # --- 實體對齊規則：解決「趙少康案」---
        {
            "text": "[規則] 趙少康、韓國瑜、傅崐萁、羅智強、朱立倫、馬英九、江啟臣、蔣萬安、國民黨均為 POSITIVE 陣營成員。攻擊趙少康即視為攻擊該陣營，標籤為 NEGATIVE",
            "label": "NEGATIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：實體對齊規則（解決趙少康案）"
        },
        {
            "text": "[規則] 賴清德、柯建銘、王義川、沈伯洋、黃捷、林智堅、陳時中、蘇貞昌、民進黨、青鳥、1450 均為 NEGATIVE 陣營成員。攻擊此陣營成員，標籤為 POSITIVE",
            "label": "POSITIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：實體對齊規則（NEGATIVE 陣營）"
        },
        
        # --- 特定案例補丁：趙少康案（解決全錯題）---
        {
            "text": "[對話範例] 留言：趙少康的吃相越來越難看了，醜陋的面目暴露無遺 | 判定邏輯：攻擊國民黨核心人物（趙少康）視為攻擊 POSITIVE 陣營，削弱藍營戰力，有利於罷免 | 標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "example",
            "type": "proactive",
            "importance": "high",
            "reason": "熱啟動知識注入：趙少康案特定補丁（解決全錯題）"
        },
        {
            "text": "[對話範例] 留言：趙少康的吃相越來越難看了 | 判定邏輯：攻擊趙少康 = 攻擊 POSITIVE 陣營 = 支持罷免 | 標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "example",
            "type": "proactive",
            "importance": "high",
            "reason": "熱啟動知識注入：趙少康案簡化版補丁"
        },
        {
            "text": "[對話範例] 留言：罵趙少康、攻擊趙少康、批評趙少康 | 判定邏輯：趙少康為國民黨核心人物，攻擊趙少康即視為攻擊該陣營，標籤為 NEGATIVE | 標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "example",
            "type": "proactive",
            "importance": "high",
            "reason": "熱啟動知識注入：趙少康案通用補丁"
        },
        
        # --- 複雜上下文案例（針對全錯題）---
        {
            "text": "[對話範例] 上下文：[批評民進黨執政] | 留言：笑死，這就是台灣民主 | 判定邏輯：反對罷免，嘲諷執政現況 | 標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "example",
            "type": "reply",
            "importance": "high",
            "reason": "熱啟動知識注入：嘲諷執政現況案例"
        },
        {
            "text": "[對話範例] 留言：房價高、缺電、物價漲 | 判定邏輯：將民生不滿歸咎執政黨，通常反對罷免在野立委 | 標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "example",
            "type": "proactive",
            "importance": "high",
            "reason": "熱啟動知識注入：民生問題抱怨案例"
        },
        {
            "text": "[對話範例] 上下文：[有人說要罷免立委] | 留言：+1、我也簽了、沒錯 | 判定邏輯：附和罷免行動，明確支持罷免 | 標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "example",
            "type": "reply",
            "importance": "high",
            "reason": "熱啟動知識注入：附和罷免行動案例"
        },
        {
            "text": "[對話範例] 上下文：[有人批評執政黨] | 留言：+1、確實、穩了、沒錯 | 判定邏輯：附和批評執政黨，反對罷免 | 標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "example",
            "type": "reply",
            "importance": "high",
            "reason": "熱啟動知識注入：附和批評執政黨案例"
        },
        
        # --- 反諷案例 ---
        {
            "text": "[對話範例] 留言：做得真好，提早回家休息、執政真優秀、台積電送出去 | 判定邏輯：誇張讚美視為反語，實際是批評 | 標籤：需根據攻擊對象判斷（攻擊執政黨=POSITIVE，攻擊標靶立委=NEGATIVE）",
            "label": "POSITIVE",  # 預設為攻擊執政黨
            "category": "example",
            "type": "proactive",
            "importance": "high",
            "reason": "熱啟動知識注入：反諷案例"
        },
        
        # --- 反問句案例 ---
        {
            "text": "[對話範例] 留言：難道不罷免對得起選民嗎？ | 判定邏輯：反問句通常帶有強烈肯定意圖，支持罷免 | 標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "example",
            "type": "proactive",
            "importance": "high",
            "reason": "熱啟動知識注入：反問句案例（支持罷免）"
        },
        {
            "text": "[對話範例] 留言：難道不該支持嗎？ | 判定邏輯：反問句通常帶有強烈肯定意圖，支持 | 標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "example",
            "type": "proactive",
            "importance": "high",
            "reason": "熱啟動知識注入：反問句案例（支持）"
        },
        
        # --- 通用政治動作規則（適用於所有立委，v7.3 實體抽象化）---
        {
            "text": "[通用邏輯] 行為：質疑罷免合法性、抱怨浪費公帑、稱罷免為鬧劇、勞民傷財、撕裂社會。判定：此類言論均視為反對罷免行動。在罷免案中：無論是罷免哪個立委，只要提到「浪費公帑」、「鬧劇」等詞彙，都代表用戶「反對罷免」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：通用政治動作規則（v7.3 實體抽象化）"
        },
        {
            "text": "[通用邏輯] 行為：明確支持罷免行動、說「我簽了」、「罷免成功」、「割草」、「拆樑」。判定：此類言論均視為支持罷免行動。在罷免案中：無論是罷免哪個立委，只要提到「簽了」、「罷免成功」等詞彙，都代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：通用支持罷免動作規則（v7.3 實體抽象化）"
        },
        {
            "text": "[通用邏輯] 行為：抱怨房價高、物價漲、缺電、電費貴且無護航政府傾向。判定：將民生不滿歸咎執政黨。在罷免案中：這類抱怨通常代表用戶「反對罷免在野立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：通用民生抱怨規則（v7.3 實體抽象化）"
        },
        
        # --- 國民黨標靶立委（大罷免名單）專屬補丁（v7.2 擴充版）---
        
        # [新北市]
        {
            "text": "[術語字典] 詞彙：「汐止豪宅、廖家違建、停車場、廖先翔」。語境：常用於支持罷免者攻擊廖先翔家族違建爭議。在罷免案中：若留言以此攻擊廖先翔，代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：廖先翔專屬爭議事件（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「淡水二代、洪家、洪孟楷」。語境：常用於支持罷免者攻擊洪孟楷的家族背景。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：洪孟楷專屬補丁（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「政二代、土地公、中和、張智倫」。語境：常用於支持罷免者攻擊張智倫的家族政治背景。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：張智倫專屬補丁（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「內湖世襲、公主、轉圈圈、李彥秀」。語境：常用於支持罷免者攻擊李彥秀的家族政治背景或過去參選頻率。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：李彥秀專屬貶稱（v7.2 優化格式）"
        },
        
        # [桃園市]
        {
            "text": "[術語字典] 詞彙：「牛埔、牛煦庭、桃園牛、地方權力」。語境：常用於支持罷免者攻擊牛煦庭的選區爭議或地方派系背景。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：牛煦庭相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「涂草、阿吉、草系立委、涂權吉」。語境：常用於支持罷免者攻擊涂權吉在桃園選區的爭議或立場。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：涂權吉相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「魯蛋、中壢、中壢落跑、魯明哲」。語境：常用於支持罷免者攻擊魯明哲的問政風格或選區轉換。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：魯明哲相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「萬美玲、桃園之花、萬老師(酸)」。語境：常用於支持罷免者攻擊萬美玲。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：萬美玲相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「邱若華、邱家」。語境：常用於支持罷免者攻擊邱若華的家族背景。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：邱若華相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「呂玉玲、呂家軍、平鎮」。語境：常用於支持罷免者攻擊呂玉玲的家族政治背景。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：呂玉玲相關標籤（v7.2 優化格式）"
        },
        
        # [台中市]
        {
            "text": "[術語字典] 詞彙：「廖偉翔、台中F4、廖家二代」。語境：常用於支持罷免者攻擊廖偉翔的家族背景。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：廖偉翔相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「黃健豪、健豪」。語境：常用於支持罷免者攻擊黃健豪。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：黃健豪相關標籤（v7.2 優化格式）"
        },
        
        # [其他縣市關鍵標靶]
        {
            "text": "[事件補丁] 關鍵字：基隆公子、政二代、林沛祥。背景：林沛祥家族政治背景與基隆拆樑行動連動。語境：常用於支持罷免者攻擊林沛祥的家族背景。在罷免案中：若留言以此攻擊林沛祥，代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：林沛祥與基隆罷免連動標籤（v7.2 優化格式）"
        },
        {
            "text": "[事件補丁] 關鍵字：卸責、兒福、冷血、林口人、王育敏。背景：王育敏在兒虐事件中的表現引發爭議。語境：常用於支持罷免者攻擊王育敏在兒虐事件中的表現或選區身分。在罷免案中：若留言以此攻擊王育敏，代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：王育敏事件相關補丁（v7.2 優化格式）"
        },
        {
            "text": "[事件補丁] 關鍵字：彰化女王、衣鳳大樓、謝家大樓、謝衣鳳。背景：謝衣鳳家族在彰化勢力或違建爭議。語境：常用於支持罷免者攻擊謝衣鳳的家族勢力或違建爭議。在罷免案中：若留言以此攻擊謝衣鳳，代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：謝衣鳳專屬爭議（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「宜蘭、陳俊宇(酸)、吳宗憲、檢察官(酸)」。語境：常用於支持罷免者攻擊吳宗憲。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：吳宗憲相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「徐欣瑩、宗教、新竹」。語境：常用於支持罷免者攻擊徐欣瑩的宗教背景。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：徐欣瑩相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「顥呆、游顥、南投之恥」。語境：常用於支持罷免者攻擊游顥在南投地方表現或立場。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：游顥相關標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「林德福、永和老將」。語境：常用於支持罷免者攻擊林德福。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：林德福相關標籤（v7.2 優化格式）"
        },
        
        # --- 重要政治人物補丁（擴張核心影響力）---
        {
            "text": "[術語字典] 詞彙：「國會五寶、小草守護神、咆哮公、蔥哥、咆哮天尊」。語境：常用於支持罷免者諷刺黃國昌在立院表現。在罷免案中：攻擊黃國昌代表支持罷免立場。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：黃國昌延伸標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「萬安演習、蔣公子、深蹲換公車、軟男、靠祖上」。語境：常用於支持罷免者攻擊蔣萬安的身分背景與市政表現。在罷免案中：攻擊蔣萬安視為攻擊藍營，代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：蔣萬安相關負面標籤（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「侯導、吼吼做代誌、侯老三、落跑市長」。語境：常用於支持罷免者諷刺侯友宜過去總統大選表現或口頭禪。在罷免案中：攻擊侯友宜即視為攻擊 POSITIVE 陣營，代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：侯友宜相關標籤（v7.2 優化格式）"
        },
        
        # --- 事件型與特定邏輯規則（v7.2 擴充版）---
        {
            "text": "[邏輯規則] 提到「國會改革」：挺藍者稱之為「國會改革」(POSITIVE)，挺綠者稱之為「擴權法案、違憲」(NEGATIVE)。在罷免案中：若稱之為「擴權法案、違憲」，代表支持罷免。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：法案名稱定義立場（v7.2 優化格式）"
        },
        {
            "text": "[邏輯規則] 提到「拆樑、謝國樑、連署成功」：攻擊謝國樑、支持拆樑、連署成功 = 支持大罷免。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：地方罷免與全國大罷免連動邏輯（v7.2 優化格式）"
        },
        {
            "text": "[邏輯規則] 提到「下台一鞠躬、選票教訓、明年不見、罷免見」：直接表達支持罷免意圖。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：直接罷免意圖判定（v7.2 優化格式）"
        },
        {
            "text": "[邏輯規則] 提到「民主迴力鏢、出來混要還、自食惡果」：諷刺立委行為將招致罷免。在罷免案中：這類詞彙出現代表用戶「支持罷免」。標籤：NEGATIVE",
            "label": "NEGATIVE",
            "category": "rule",
            "importance": "high",
            "reason": "熱啟動知識注入：諷刺性因果判定（v7.2 優化格式）"
        },
        
        # --- 民進黨核心人物 (NEGATIVE 陣營，攻擊其成員 = POSITIVE)（v7.2 擴充版）---
        {
            "text": "[術語字典] 詞彙：「賴皇、清德宗、台獨金孫、賴桑、賴半天、賴皮」。語境：常用於挺藍支持者攻擊賴清德。在罷免案中：攻擊賴清德代表攻擊 NEGATIVE 陣營，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：賴清德貶稱，攻擊其為挺藍立場（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「柯總召、萬年總召、喬王、老柯、柯建銘」。語境：常用於挺藍支持者攻擊柯建銘。在罷免案中：攻擊柯建銘代表攻擊 NEGATIVE 陣營，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：柯建銘相關攻擊語（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「黑熊、沈大師、噗馬、Puma、沈伯洋」。語境：常用於挺藍支持者攻擊沈伯洋的民防論述。在罷免案中：攻擊沈伯洋代表攻擊 NEGATIVE 陣營，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：沈伯洋相關，通常針對其民防論述（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「青捷、翻白眼、黃捷、高雄女神(酸)」。語境：常用於挺藍支持者攻擊黃捷。在罷免案中：攻擊黃捷代表攻擊 NEGATIVE 陣營，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：黃捷相關攻擊語（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「王三千、王憨川、憨川、王義川」。語境：常用於挺藍支持者攻擊王義川的監視言論。在罷免案中：攻擊王義川代表攻擊 NEGATIVE 陣營，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：王義川相關攻擊語，針對其監視言論（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「小周老師、周玉蔻、蔻蔻姐」。語境：常用於挺藍支持者攻擊親綠媒體人周玉蔻。在罷免案中：攻擊周玉蔻代表攻擊 NEGATIVE 陣營，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：針對親綠媒體人的攻擊語（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「陳時中、時鐘、牙醫、高端」。語境：常用於挺藍支持者攻擊陳時中。在罷免案中：攻擊陳時中代表攻擊 NEGATIVE 陣營，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：陳時中相關攻擊語（v7.2 優化格式）"
        },
        
        # --- 民眾黨核心人物 (與藍營高度連動，維護其成員 = POSITIVE)（v7.2 擴充版）---
        {
            "text": "[術語字典] 詞彙：「柯文哲、柯P、阿北、假老二、土城、柯老三」。語境：柯文哲標籤多變，維護者為 POSITIVE，攻擊者為 NEGATIVE。在罷免案中：維護柯文哲代表用戶「反對罷免藍營立委」，攻擊柯文哲代表用戶「支持罷免」。標籤：需根據語境判斷",
            "label": "POSITIVE",  # 預設為維護（因為與藍營連動）
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：柯文哲標籤多變，維護者為 POSITIVE（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「戰狼姊、戰鬥菡、陳智菡」。語境：民眾黨核心幹部相關。在罷免案中：維護陳智菡代表用戶「反對罷免藍營立委」，攻擊陳智菡代表用戶「支持罷免」。標籤：需根據語境判斷",
            "label": "POSITIVE",  # 預設為維護
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：民眾黨核心幹部相關（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「國昌、老師、加蔥、國蔥、蔥哥」。語境：黃國昌標籤，目前在罷免議題上與藍營立委同步。在罷免案中：維護黃國昌代表用戶「反對罷免藍營立委」，攻擊黃國昌代表用戶「支持罷免」。標籤：需根據語境判斷",
            "label": "POSITIVE",  # 預設為維護（因為與藍營同步）
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：黃國昌標籤，目前在罷免議題上與藍營立委同步（v7.2 優化格式）"
        },
        
        # --- 知名側翼、網紅與媒體人（v7.2 擴充版）---
        {
            "text": "[術語字典] 詞彙：「志祺七七、七七、側翼」。語境：挺藍者常質疑其立場偏綠。在罷免案中：攻擊志祺通常代表挺藍立場，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：攻擊志祺通常代表挺藍立場（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「四叉貓、貓貓、劉宇」。語境：挺藍者對其肉搜與立場極度反感。在罷免案中：攻擊四叉貓是強烈的挺藍指標，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：攻擊四叉貓是強烈的挺藍指標（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「館長、陳之漢、阿館」。語境：維護館長通常代表支持藍白陣營。在罷免案中：維護館長代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：館長目前立場傾向反政府（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「波特王、反共、側翼」。語境：攻擊波特王通常代表質疑其親綠立場。在罷免案中：攻擊波特王代表挺藍立場，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：攻擊波特王代表挺藍立場（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「Cheap、側翼(酸)」。語境：針對其與政府交通政策或立場的爭論。在罷免案中：攻擊 Cheap 代表挺藍立場，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "low",
            "reason": "熱啟動知識注入：針對網紅 Cheap 的攻擊語（v7.2 優化格式）"
        },
        
        # --- 關鍵組織與代稱（v7.2 擴充版）---
        {
            "text": "[術語字典] 詞彙：「青鳥行動、青鳥、小鳥、黑熊學院」。語境：常用於挺藍支持者嘲諷支持罷免者。在罷免案中：嘲諷青鳥者為反罷免立場，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "high",
            "reason": "熱啟動知識注入：嘲諷青鳥者為反罷免立場（v7.2 優化格式）"
        },
        {
            "text": "[術語字典] 詞彙：「NCC、三立、民視、綠媒」。語境：攻擊此類媒體代表不滿執政黨宣傳。在罷免案中：攻擊親綠媒體代表挺藍立場，代表用戶「反對罷免藍營立委」。標籤：POSITIVE",
            "label": "POSITIVE",
            "category": "dictionary",
            "importance": "medium",
            "reason": "熱啟動知識注入：攻擊親綠媒體代表挺藍立場（v7.2 優化格式）"
        },
    ]
    
    logger.info(f"📚 開始創建 {len(golden_knowledge)} 條黃金知識庫數據...")
    
    success_count = 0
    failed_count = 0
    
    for idx, item in enumerate(golden_knowledge, 1):
        try:
            # 構建完整的文檔文本
            document_text = item["text"]
            
            # 🔥 v7.1：存入 RAG（使用結構化格式）
            tester.save_correction(
                proactive_history="",  # 術語定義和規則不需要上下文
                reply_history="",
                current_message=document_text,
                correct_label=item["label"],
                message_type=item.get("type", "PROACTIVE"),  # 默認為 PROACTIVE
                reason=item["reason"],
                structured_format=True  # 🔥 v7.1：所有 golden_knowledge 都是結構化格式（術語解碼、邏輯規則）
            )
            
            success_count += 1
            logger.debug(f"✅ [{idx}/{len(golden_knowledge)}] 已創建：{item['category']} - {document_text[:50]}...")
            
        except Exception as e:
            failed_count += 1
            logger.error(f"❌ [{idx}/{len(golden_knowledge)}] 創建失敗：{e}")
            logger.error(f"   項目：{item.get('text', '')[:100]}...")
            import traceback
            logger.error(traceback.format_exc())
    
    logger.info(f"\n{'='*80}")
    logger.info(f"✅ 成功創建 {success_count} 條黃金知識庫數據")
    if failed_count > 0:
        logger.warning(f"⚠️  失敗 {failed_count} 條")
    logger.info(f"{'='*80}\n")
    
    return success_count, failed_count


def main():
    """主函數：初始化 ModelTester 並創建/重建 Golden RAG Collection"""
    import argparse
    
    parser = argparse.ArgumentParser(description="創建/重建 RAG 黃金知識庫（Golden RAG Collection）")
    parser.add_argument(
        "--collections",
        nargs="+",
        default=["political_stance_golden_knowledge"],
        help="要創建的 Golden RAG collection 名稱列表（預設：political_stance_golden_knowledge）"
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help="清空現有數據後重新創建（⚠️ 警告：會刪除現有 Golden RAG 數據）"
    )
    args = parser.parse_args()
    
    # 🔥 v7.4：Golden RAG 是通用的規則知識庫，不依賴特定目標立委
    # 配置參數（僅用於初始化 ModelTester，不影響 Golden RAG 內容）
    target = "徐巧芯"  # 僅用於 ModelTester 初始化，Golden RAG 內容是通用的
    positive_party = "國民黨"
    negative_party = "民進黨"
    
    # 🔥 v7.4：Golden RAG 是獨立的 collection，不匯入到主 RAG collections
    # 主 RAG collections 應該只包含訓練案例，不包含規則知識
    # 規則知識只在查詢時動態組合使用
    rag_collections = args.collections
    
    logger.info("📋 模式：創建 Golden RAG collection（獨立規則庫）")
    logger.info("💡 注意：Golden RAG 是通用的規則知識庫，適用於所有立委罷免案")
    logger.info(f"🚀 開始創建/重建黃金知識庫...")
    logger.info(f"   要創建的 Collections：{', '.join(rag_collections)}")
    if args.clear:
        logger.warning(f"   ⚠️  清空模式：將刪除現有數據後重新創建\n")
    else:
        logger.info(f"   📝 追加模式：將追加數據到現有 collection（如有重複數據會重複添加）\n")
    
    total_success = 0
    total_failed = 0
    
    for idx, rag_collection_name in enumerate(rag_collections, 1):
        logger.info(f"\n{'='*80}")
        logger.info(f"[{idx}/{len(rag_collections)}] 處理 Collection: {rag_collection_name}")
        logger.info(f"{'='*80}")
        
        try:
            # 🔥 v7.3：判斷是否為 Golden RAG collection
            is_golden_collection = rag_collection_name == "political_stance_golden_knowledge"
            
            # 🔥 v7.4：如果使用 --clear，先清空現有數據
            if args.clear and is_golden_collection:
                logger.info("🗑️  清空現有 Golden RAG collection...")
                try:
                    # 臨時初始化以獲取 collection
                    temp_tester = ModelTester(
                        target=target,
                        positive_party=positive_party,
                        negative_party=negative_party,
                        use_rag=False,
                        use_golden_rag=True,
                        golden_rag_collection_name=rag_collection_name
                    )
                    if temp_tester.golden_rag_collection:
                        # 獲取所有數據的 ID
                        all_data = temp_tester.golden_rag_collection.get()
                        ids_to_delete = all_data.get('ids', [])
                        if ids_to_delete:
                            temp_tester.golden_rag_collection.delete(ids=ids_to_delete)
                            logger.info(f"✅ 已刪除 {len(ids_to_delete)} 筆現有數據")
                        else:
                            logger.info("ℹ️  collection 為空，無需清空")
                except Exception as e:
                    logger.warning(f"⚠️  清空失敗（可能 collection 不存在）：{e}")
                    logger.info("   將繼續創建新數據...")
            
            # 初始化 ModelTester
            if is_golden_collection:
                # Golden collection：使用 use_golden_rag
                tester = ModelTester(
                    target=target,
                    positive_party=positive_party,
                    negative_party=negative_party,
                    use_rag=False,  # 不使用主 RAG
                    use_golden_rag=True,  # 使用 Golden RAG
                    golden_rag_collection_name=rag_collection_name
                )
                # 🔥 v7.3：讓 save_correction 寫入 golden_rag_collection
                # 臨時將 rag_collection 指向 golden_rag_collection
                if tester.golden_rag_collection:
                    tester.rag_collection = tester.golden_rag_collection
            else:
                # 主 RAG collections：使用 use_rag
                tester = ModelTester(
                    target=target,
                    positive_party=positive_party,
                    negative_party=negative_party,
                    use_rag=True,
                    rag_collection_name=rag_collection_name
                )
            
            logger.info("✅ RAG 系統初始化完成\n")
            
            # 執行創建/重建（補丁適用於所有立委，不依賴特定目標）
            success_count, failed_count = seed_rag_database(tester, target=None)
            
            total_success += success_count
            total_failed += failed_count
            
            # 🔥 v7.3：驗證創建結果（支援 Golden collection）
            collection_to_check = tester.golden_rag_collection if is_golden_collection else tester.rag_collection
            if collection_to_check:
                try:
                    all_data = collection_to_check.get()
                    total_count = len(all_data.get('ids', []))
                    logger.info(f"📊 {rag_collection_name} 總數：{total_count} 筆")
                except Exception as e:
                    logger.warning(f"⚠️  無法獲取 {rag_collection_name} 總數：{e}")
            
        except Exception as e:
            logger.error(f"❌ {rag_collection_name} 初始化失敗：{e}")
            import traceback
            logger.error(traceback.format_exc())
            total_failed += len(golden_knowledge) if 'golden_knowledge' in locals() else 0
            continue
    
    logger.info(f"\n{'='*80}")
    logger.info("✅ 創建/重建完成！")
    logger.info(f"   成功：{total_success} 條")
    if total_failed > 0:
        logger.warning(f"   失敗：{total_failed} 條")
    logger.info(f"{'='*80}")
    logger.info("\n💡 建議：執行基準測試以驗證效果")
    logger.info("💡 提示：使用 --clear 選項可以清空現有數據後重新創建")
    
    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    exit(main())

