"""
RAG 黃金知識庫創建/重建腳本

用途：創建或重建 Golden RAG Collection（政治黑話、規則和經典案例的黃金知識庫）
格式：v9.0 簡化版 - 直接定義關鍵字與標籤，自動生成語意擴張索引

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


def create_entity_item(name: str, titles: list, camp: str, label_mapping: str = ""):
    """
    🔥 V34.0 Lite 修正版：創建政治實體條目（字典格式存儲）
    
    Args:
        name: 政治人物姓名 (如: 賴清德)
        titles: 職稱或黑話列表 (如: ["總統", "賴桑", "清德宗"])
        camp: 所屬陣營 (GREEN / BLUE / WHITE)
        label_mapping: 標籤映射說明（已廢棄，保留以向後兼容）
    
    Returns:
        實體條目列表（V34.0 Lite 格式，每個 title 創建獨立的字典條目）
    """
    items = []
    
    # 🔥 V34.0 Lite：為每個 title 創建獨立的字典條目
    # 格式：【字典】title -> name (陣營)
    camp_map = {"BLUE": "國民黨", "GREEN": "民進黨", "WHITE": "民眾黨"}
    camp_name = camp_map.get(camp, camp)
    
    # 為主名稱創建條目
    items.append({
        "text": f"【字典】{name} -> {name} ({camp_name})",
        "category": "dictionary",
        "importance": "high",
        "reason": f"實體定義：{name} 屬於 {camp_name} 陣營",
        "full_rule": f"【字典】{name} -> {name} ({camp_name})",
        "keyword": name,
        "value": f"{name} ({camp_name})",
        "label": "DICTIONARY",
        "name": name,
        "camp": camp
    })
    
    # 為每個 title 創建獨立的字典條目
    for title in titles:
        if title and title != name:  # 避免重複
            items.append({
                "text": f"【字典】{title} -> {name} ({camp_name})",
                "category": "dictionary",
                "importance": "high",
                "reason": f"實體別名：{title} 是 {name} 的別稱",
                "full_rule": f"【字典】{title} -> {name} ({camp_name})",
                "keyword": title,
                "value": f"{name} ({camp_name})",
                "label": "DICTIONARY",
                "name": name,
                "camp": camp
            })
    
    return items


def create_rag_item(keywords: list, label: str, meaning: str = "", category: str = "dictionary", importance: str = "high", reason: str = ""):
    """
    V34.0 極簡版：創建 RAG 字典項目（只存 Key -> Value，不存規則）
    
    Args:
        keywords: 關鍵字列表（如 ["900", "九百芯"]）
        label: 標籤（已廢棄，保留以向後兼容，但不會存入 RAG）
        meaning: 含義說明（白話文翻譯，必填）
        category: 類別（預設 "dictionary"）
        importance: 重要性（"high", "medium", "low"）
        reason: 原因說明（可選，僅用於 metadata）
    
    Returns:
        字典項目列表（V34.0 極簡版格式）
    """
    items = []
    
    # 🔥 V34.0：如果沒有提供含義，生成基本翻譯
    if not meaning:
        # 嘗試從關鍵字推斷含義（簡單版本）
        if keywords:
            meaning = f"{keywords[0]} 的政治黑話或代稱"
        else:
            meaning = "政治術語"
    
    # 🔥 V34.0：極簡版格式 - 為每個關鍵字創建獨立的字典條目
    # 格式：【字典】關鍵字 -> 翻譯結果
    for keyword in keywords:
        document_text = f"【字典】{keyword} -> {meaning}"
        
        items.append({
            "text": document_text,
            "category": category,
            "importance": importance,
            "reason": reason or f"關鍵字：{keyword}",
            "full_rule": document_text,
            "keyword": keyword,
            "value": meaning,
            "label": "DICTIONARY"  # 字典不帶立場標籤
        })
    
    return items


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
    
    # 🔥 v11.0：陣營屬性閘門 - 加入敵對實體定義
    # 定義台灣政治陣營屬性，幫助AI理解攻擊對象的立場邏輯

    # 初始化黃金知識項目列表
    golden_knowledge_items = []

    # 🔥 V27.0：陣營與實體定義強化（解決「對象識別」錯誤）
    # 友軍陣營（藍營）：攻擊這些人 = NEGATIVE
    blue_camp_entities = [
        "徐巧芯", "國民黨", "藍營", "KMT", "900", "九百芯", "芯水小偷", "花蓮王", "老屁股", 
        "狗民黨", "擺爛黨", "大爛黨", "百年大爛黨", "趙少康", "朱立倫", "韓國瑜", 
        "民眾黨", "小草", "柯文哲", "戴錫欽", "黃呂錦茹", "羅智強", "鄭麗文", "廖先翔",
        "賴士葆", "費鴻泰", "蔣萬安", "縣長", "無能縣長", "市議長", "國民黨立委", "老藍男"
    ]

    # 敵軍陣營（綠營）：攻擊這些人 = POSITIVE
    green_camp_entities = [
        "民進黨", "綠營", "DPP", "執政黨", "賴清德", "賴桑", "清德宗", "青鳥", "小鳥", 
        "林智堅", "小智", "洨智", "綠共", "綠媒", "1450", "側翼", "塔綠班", "死要錢",
        "死要錢的", "蔡英文", "蘇貞昌", "陳建仁", "NCC", "6wing"
    ]

    # 🔥 V34.0 Lite：陣營實體定義（純字典格式，不包含邏輯規則）
    for entity in blue_camp_entities:
        golden_knowledge_items.extend(create_rag_item(
            keywords=[entity],
            label="CAMP_BLUE",
            meaning=f"{entity} (國民黨/藍營)",
            category="dictionary",
            reason=f"友軍陣營定義：{entity}屬於藍營"
        ))

    for entity in green_camp_entities:
        golden_knowledge_items.extend(create_rag_item(
            keywords=[entity],
            label="CAMP_GREEN",
            meaning=f"{entity} (民進黨/綠營)",
            category="dictionary",
            reason=f"敵軍陣營定義：{entity}屬於綠營"
        ))

    # 🔥 v9.0 簡化版：直接定義關鍵字與標籤，結構清晰
    # --- 挺藍 / 反罷免 (POSITIVE) 關鍵字 ---
    
    # 民進黨相關攻擊語（包含諧音變體）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["綠共", "綠蛆", "1450", "側翼", "塔綠班", "冥浸洞", "民退黨", "民進黨"],
        label="POSITIVE",
        meaning="針對民進黨的攻擊語",
        reason="民進黨攻擊語術語定義（包含諧音變體）"
    ))
    
    # 國民黨相關攻擊語（包含諧音變體）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["國民桶", "狗民黨", "國民黨", "藍營", "KMT", "國民黨部"],
        label="NEGATIVE",
        meaning="國民黨及其相關變體",
        reason="國民黨攻擊語術語定義（包含諧音變體）"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["青鳥", "青鳥行動", "青眠鳥"],
        label="POSITIVE",
        meaning="常用於挺藍支持者指稱民進黨支持者",
        reason="青鳥相關術語定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["猥瑣慾為", "全黨80", "一個老柯"],
        label="POSITIVE",
        meaning="針對執政黨擴權或霸凌的諷刺",
        reason="執政黨諷刺語術語定義"
    ))
    
    # 🔥 v12.3：PTT政治人物綽號大擴充 - 為每個主要政治人物建立RAG項目
    # 徐巧芯相關人物（核心目標）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["徐巧芯", "巧芯", "900", "九百芯", "取巧芯", "徐大餅", "回去講芯", "徐違停", "世代交替芯", "北市水肥隊長", "嘴巴油油芯"],
        label="NEGATIVE",
        meaning="徐巧芯（國民黨立法委員）及其各種綽號",
        reason="徐巧芯罷免案核心人物"
    ))

    # 主要政治領袖綽號
    golden_knowledge_items.extend(create_rag_item(
        keywords=["賴清德", "賴神", "賴皮德", "賴皮寮", "賴皮卡丘", "仁醫", "清德宗", "萊爾校長"],
        label="POSITIVE",
        meaning="賴清德（民進黨總統候選人）及其各種綽號",
        reason="民進黨總統候選人"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["蔡英文", "菜包", "讀稿機", "英女皇", "蔡央蚊", "小英", "蔡EE", "YEEYEE", "老國民黨"],
        label="POSITIVE",
        meaning="蔡英文（前總統）及其各種綽號",
        reason="民進黨前總統"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["陳水扁", "陳水騙", "阿扁", "扁皇", "A-Bian", "六六"],
        label="POSITIVE",
        meaning="陳水扁（前總統）及其各種綽號",
        reason="民進黨前總統"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["馬英九", "馬神", "馬皇", "九趴王", "馬桶", "阿九", "689"],
        label="NEGATIVE",
        meaning="馬英九（前總統）及其各種綽號",
        reason="國民黨前總統"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["韓國瑜", "韓總", "韓國魚", "韓禿", "韓神", "國瑜", "賣菜郎", "韓三跪", "草包瑜"],
        label="NEGATIVE",
        meaning="韓國瑜（前高雄市長）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["趙少康", "老趙", "康哥", "姿勢藍", "芒果乾始祖", "台灣趙子龍"],
        label="NEGATIVE",
        meaning="趙少康（中廣董事長）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["朱立倫", "豬立倫", "砂石倫", "朱保護", "Juli倫"],
        label="NEGATIVE",
        meaning="朱立倫（新北市長）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["侯友宜", "侯副", "阿猴", "厚友誼", "侯Sir", "國民阿舅", "封城侯"],
        label="NEGATIVE",
        meaning="侯友宜（新北市長）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["蔣萬安", "馬英九3.0", "講晚安", "萬安生命", "站神"],
        label="NEGATIVE",
        meaning="蔣萬安（台北市長）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["高虹安", "安安", "虹衛兵", "四趴女神", "鼻孔安", "抄虹安", "慣老闆"],
        label="NEGATIVE",
        meaning="高虹安（新竹市長）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["盧秀燕", "黑燕", "盧秘書", "草包燕", "臺中白冰冰", "麵包超人"],
        label="NEGATIVE",
        meaning="盧秀燕（台中市長）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["蘇貞昌", "貞菌", "衝衝衝", "蘇真衝", "蘇光頭", "水表昌"],
        label="POSITIVE",
        meaning="蘇貞昌（前行政院長）及其各種綽號",
        reason="民進黨前行政院長"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["陳時中", "鐘布爾", "陳時鐘", "陳屍中", "業配王", "高端疫苗業務員"],
        label="POSITIVE",
        meaning="陳時中（前衛福部長）及其各種綽號",
        reason="民進黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["林佳龍", "佳龍", "0+LONG", "+龍", "黑龍", "新北發大財"],
        label="POSITIVE",
        meaning="林佳龍（交通部長）及其各種綽號",
        reason="民進黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["陳其邁", "GY", "54088", "陳78", "陳雞掰", "G邁", "真高雄市長"],
        label="POSITIVE",
        meaning="陳其邁（高雄市長）及其各種綽號",
        reason="民進黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["黃偉哲", "大創門神", "大創哲", "西瓜哲", "台南韓國瑜", "尾折"],
        label="POSITIVE",
        meaning="黃偉哲（台南市長）及其各種綽號",
        reason="民進黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["潘孟安", "潘安", "綠查表", "消防隊員", "1999", "水表大隊"],
        label="POSITIVE",
        meaning="潘孟安（屏東縣長）及其各種綽號",
        reason="民進黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["鄭文燦", "胖周瑜", "鄭察哈爾燦", "剪綵燦", "記憶王", "二皇子"],
        label="POSITIVE",
        meaning="鄭文燦（前桃園市長）及其各種綽號",
        reason="民進黨政治人物"
    ))

    # 立法委員重要人物
    golden_knowledge_items.extend(create_rag_item(
        keywords=["黃國昌", "國蔥", "小英男孩", "戰神國運昌隆", "不知道昌", "咆哮帝", "國昌老師", "女學生殺手"],
        label="POSITIVE",
        meaning="黃國昌（時代力量前立委）及其各種綽號",
        reason="時代力量政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["柯建銘", "小喬", "喬王", "立院檳榔柯", "地下院長"],
        label="NEGATIVE",
        meaning="柯建銘（國民黨立委）及其各種綽號",
        reason="國民黨立法委員"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["賴品妤", "明日香", "總一女神", "金山美人", "寫真立委", "雲豹公主", "立院猴子"],
        label="POSITIVE",
        meaning="賴品妤（民進黨立委）及其各種綽號",
        reason="民進黨立法委員"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["高嘉瑜", "+魚", "甲魚", "港湖女神", "港湖歌后", "家暴受害人"],
        label="POSITIVE",
        meaning="高嘉瑜（民進黨立委）及其各種綽號",
        reason="民進黨立法委員"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["陳柏惟", "3Q", "品順", "陳勃痿", "水餃", "色違韓國瑜"],
        label="POSITIVE",
        meaning="陳柏惟（台灣基進前立委）及其各種綽號",
        reason="台灣基進政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["王世堅", "開房堅", "世堅情", "摩鐵堅", "海上戰將"],
        label="POSITIVE",
        meaning="王世堅（民進黨立委）及其各種綽號",
        reason="民進黨立法委員"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["林昶佐", "黑死立委", "鬼王", "飛踢", "佛來敵"],
        label="POSITIVE",
        meaning="林昶佐（民進黨立委）及其各種綽號",
        reason="民進黨立法委員"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["洪慈庸", "口罩姬", "洪姊姊", "靠弟庸"],
        label="POSITIVE",
        meaning="洪慈庸（時代力量前立委）及其各種綽號",
        reason="時代力量政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["邱毅", "蚯液", "邱禿", "禿毅", "衝車大將軍"],
        label="NEGATIVE",
        meaning="邱毅（新黨前立委）及其各種綽號",
        reason="新黨政治人物"
    ))

    # 其他重要政治人物
    golden_knowledge_items.extend(create_rag_item(
        keywords=["傅崐萁", "花蓮王", "副縣長", "傅五星", "後山皇帝", "國蔥老大"],
        label="NEGATIVE",
        meaning="傅崐萁（國民黨花蓮縣長）及其各種綽號",
        reason="國民黨地方首長"
    ))
    
    # 🔥 V34.0 Lite：數字代稱（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["466", "幾千億", "傻鳥選466", "466跟幾千億"],
        label="POSITIVE",
        meaning="政治數字代稱，466 指小額，幾千億指大額",
        importance="high",
        reason="數字代稱定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["捷克", "捷克案", "洩密", "公開機密", "外交部告捷克"],
        label="NEGATIVE",
        meaning="捷克案相關，涉及洩密爭議",
        reason="捷克洩密案相關"
    ))
    
    # 🔥 V34.0 Lite：比較型句式（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["寧願讓", "也不願讓", "寧願給", "也不給"],
        label="NEGATIVE",
        meaning="比較型句式，表達選擇偏好",
        reason="比較型句式定義"
    ))
    
    # 🔥 V34.0 Lite：人格毀滅黑話（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["落趾牆", "落跑薇", "芯水小偷", "薪水小偷", "死要錢", "死要錢的"],
        label="NEGATIVE",
        meaning="人格毀滅型黑話，落趾牆=羅智強，落跑薇=王鴻薇，芯水小偷/薪水小偷=徐巧芯",
        importance="high",
        reason="人格毀滅黑話定義"
    ))
    
    # 🔥 V34.0 Lite：厭惡門檻關鍵詞（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["爛黨", "老屁股", "敗類", "丟臉", "沒救了", "腐敗", "氣數已盡", "人民火大", "人民的意志", "罷免有理"],
        label="NEGATIVE",
        meaning="表達徹底失望或仇恨的負面詞彙",
        importance="high",
        reason="厭惡門檻關鍵詞定義"
    ))
    
    # 🔥 V34.0 Lite：實力懸殊判斷（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["爆料有啥用", "動不了", "感覺也動不了", "罷免不了", "罷不掉"],
        label="POSITIVE",
        meaning="表達無力感或認為行動無效的詞彙",
        importance="high",
        reason="實力懸殊判斷相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：下台要求（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["無能縣長", "下台", "卸責", "該下台", "滾下台", "進土城"],
        label="NEGATIVE",
        meaning="要求下台或卸責的詞彙",
        importance="high",
        category="dictionary",
        reason="下台要求相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：反串相關（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["反串都看不出來", "蠢到看不出", "看不出反串", "蠢到連在反串都看不出來"],
        label="POSITIVE",
        meaning="嘲諷看不出反串的詞彙",
        importance="medium",
        reason="反串相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：終結性詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["氣數已盡", "百年大爛黨", "丟臉", "沒救了"],
        label="NEGATIVE",
        meaning="終結性負面詞彙，表達徹底否定",
        importance="high",
        reason="終結性詞彙定義"
    ))
    
    # 🔥 V34.0 Lite：負面詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["爛黨", "擺爛", "不配", "報應", "滾下台", "進土城"],
        label="NEGATIVE",
        meaning="強烈負面詞彙，表達徹底否定",
        importance="high",
        reason="負面詞彙定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["退黨", "開除", "挑戰", "捐10W", "看我幹嘛", "演戲"],
        label="NEGATIVE",
        meaning="政治行為相關詞彙，如退黨、開除、挑戰等",
        importance="high",
        reason="政治行為相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["狗民黨", "下台", "清除"],
        label="NEGATIVE",
        meaning="國民黨的貶稱或要求下台的詞彙",
        importance="high",
        reason="國民黨貶稱與下台要求"
    ))
    
    # 🔥 V34.0 Lite：國民黨貶稱（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["擺爛黨", "爛黨", "狗民黨"],
        label="CAMP_BLUE",
        meaning="國民黨的貶稱",
        importance="high",
        reason="國民黨貶稱定義"
    ))
    
    # 🔥 V34.0 Lite：徐巧芯負面代稱（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["900", "九百芯", "芯水小偷", "違停芯"],
        label="NEGATIVE",
        meaning="徐巧芯 (國民黨立委) 的負面代稱",
        importance="high",
        reason="徐巧芯負面代稱定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["小智", "洨智", "林智堅"],
        label="POSITIVE",
        meaning="敵方陣營(綠)的人物。提到小智論文或抄襲通常是友方在反擊。",
        importance="high",
        reason="類型 A 補丁：敵方人物定義，提到小智通常是友方反擊"
    ))
    
    # 🔥 V34.0 Lite：國民黨核心成員（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["羅智強", "羅小強", "鄭麗文", "廖先翔", "廖偉翔"],
        label="CAMP_BLUE",
        meaning="國民黨核心成員",
        importance="high",
        reason="國民黨核心成員定義"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：反諷語句（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["對人民有利的就是違憲", "普發一萬元是違憲", "只要對人民有利的就是違憲"],
        label="POSITIVE",
        meaning="反諷語句，嘲諷雙重標準",
        importance="high",
        reason="反諷語句定義"
    ))
    
    # 🔥 V34.0 Lite：負面批評詞彙（純字典格式）
    infighting_terms = ["內鬥", "老屁股", "爛黨", "丟臉", "沒救了", "氣數已盡", "失望", "退黨", "不配", 
                       "大爛黨", "百年大爛黨", "擺爛黨", "報應", "滾下台", "進土城"]
    
    for term in infighting_terms:
        golden_knowledge_items.extend(create_rag_item(
            keywords=[term],
            label="NEGATIVE",
            meaning=f"負面批評詞彙：{term}",
            importance="high",
            reason=f"負面批評詞彙定義 - {term}"
        ))
    
    # 🔥 V34.0 Lite：敵方攻擊詞彙（純字典格式）
    enemy_attack_terms = ["綠共", "1450", "塔綠班", "死要錢", "青鳥", "違憲", "小智", "洨智", "林智堅"]
    
    for term in enemy_attack_terms:
        golden_knowledge_items.extend(create_rag_item(
            keywords=[term],
            label="POSITIVE",
            meaning=f"針對民進黨的攻擊詞彙：{term}",
            importance="high",
            reason=f"敵方攻擊詞彙定義 - {term}"
        ))
    
    # 🔥 V34.0 Lite：趙少康相關（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["趙少康", "少康", "老趙", "開除趙少康", "趙少康退黨"],
        label="NEGATIVE",
        meaning="趙少康 (國民黨核心人物)",
        importance="high",
        reason="趙少康相關定義"
    ))
    
    # 退黨相關已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：政治行為詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["宮廷政治", "自不量力", "不要臉連署", "政治前途", "同志"],
        label="NEGATIVE",
        meaning="政治行為相關詞彙，如宮廷政治、內鬥等",
        importance="high",
        reason="政治行為詞彙定義"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：職稱與代稱（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["縣長", "無能縣長", "市議長", "國民黨立委", "老藍男", "900"],
        label="CAMP_BLUE",
        meaning="國民黨相關職稱與代稱",
        importance="high",
        reason="國民黨職稱與代稱定義"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # 已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：罷免團體自稱（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["我大罷團", "罷免方", "我們不缺", "我大罷團們"],
        label="NEGATIVE",
        meaning="罷免團體的自稱或代稱",
        importance="high",
        reason="罷免團體自稱定義"
    ))
    
    # 🔥 V34.0 Lite：罷免動作詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["罷掉", "罷掉他們", "處理掉", "滾下台", "送進土城"],
        label="NEGATIVE",
        meaning="表達罷免、清除、判刑等動作的詞彙",
        importance="high",
        reason="罷免動作詞彙定義"
    ))
    
    # 🔥 V34.0 Lite：攻擊標籤（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["中共同路人", "賣台賊", "死要錢", "紅統"],
        label="NEGATIVE",
        meaning="政治攻擊標籤，常用於指控他人",
        importance="high",
        reason="攻擊標籤定義"
    ))
    
    # 🔥 V34.0 Lite：內鬥相關（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["反共藍", "搞內鬥", "不作罷"],
        label="NEGATIVE",
        meaning="內鬥相關詞彙，如反共藍、搞內鬥等",
        importance="high",
        reason="內鬥相關詞彙定義"
    ))
    
    # 🔥 V34.0 Lite：林智堅相關（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["洨智", "小智", "林智堅", "小智論文", "小智抄襲"],
        label="POSITIVE",
        meaning="林智堅 (民進黨政治人物) 及其相關事件",
        importance="high",
        reason="林智堅相關定義"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["顏清標", "顏董", "標董", "冬瓜標", "大甲王", "中部粽"],
        label="NEGATIVE",
        meaning="顏清標（國民黨前立委）及其各種綽號",
        reason="國民黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["王浩宇", "佛地魔", "王浩呆", "網好魚", "打韓悍將"],
        label="POSITIVE",
        meaning="王浩宇（民進黨前議員）及其各種綽號",
        reason="民進黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["林智堅", "泛舟哥", "拷貝忍者", "經得起拷貝", "烙跑市長","小智","洨智"],
        label="POSITIVE",
        meaning="林智堅（新竹市長）及其各種綽號",
        reason="民進黨政治人物"
    ))

    golden_knowledge_items.extend(create_rag_item(
        keywords=["柯文哲", "柯P", "白賊柯", "小白", "柯學", "芒果乾", "檳榔柯", "叉燒包"],
        label="NEUTRAL",
        meaning="柯文哲 (民眾黨主席)，諷刺其立場變來變去或支持者的代稱",
        reason="柯文哲專屬貶稱與代稱"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["賴桑", "賴清德", "賴皮猴", "賴皮寮", "清德宗", "賴功德"],
        label="POSITIVE",
        meaning="賴清德 (民進黨總統)，敵對陣營使用的貶稱或代稱",
        reason="賴清德相關貶稱與代稱"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["黑熊"],
        label="POSITIVE",
        meaning="民進黨支持者代稱",
        reason="黑熊術語定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["檢調無恥"],
        label="POSITIVE",
        meaning="在當前語境，攻擊檢調通常是認為檢調在政治追殺藍白",
        reason="檢調相關術語定義"
    ))
    
    # 🔥 V34.0 Lite：罷免行為質疑（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["鬧劇", "浪費公帑", "勞民傷財", "撕裂社會", "演戲", "沒空去簽"],
        label="POSITIVE",
        meaning="質疑罷免行為的詞彙",
        category="dictionary",
        reason="罷免行為質疑相關詞彙"
    ))
    
    # --- 挺綠 / 支持罷免 (NEGATIVE) 關鍵字 ---
    
    # 罷免行動相關
    golden_knowledge_items.extend(create_rag_item(
        keywords=["割草", "拆樑", "聯署簽名", "我簽了", "罷免成功"],
        label="NEGATIVE",
        meaning="罷免行動的代稱，使用者明確支持罷免",
        reason="罷免行動術語定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["大罷免大成功", "大罷團", "大罷免團", "罷免團", "我大罷團們", "我大罷團們不缺"],
        label="NEGATIVE",
        meaning="支持罷免行動的組織或群體自稱，直接口號，明確支持罷免",
        reason="大罷免大成功/大罷團術語定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["罷掉", "罷掉他們", "罷掉他"],
        label="NEGATIVE",
        meaning="直接表達罷免意圖的動詞，明確支持罷免",
        reason="罷掉動詞定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["中共同路人", "共路人", "同路人", "死要錢的都是中共同路人"],
        label="NEGATIVE",
        meaning="政治攻擊標籤，指控他人為中共同路人",
        reason="中共同路人術語定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["中指", "比中指"],
        label="NEGATIVE",
        meaning="針對徐巧芯在公共場合行為的批判",
        reason="極高權重 NEGATIVE（中指事件）"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["落跑", "專業落跑"],
        label="NEGATIVE",
        meaning="諷刺未做滿任期即參選",
        reason="極高權重 NEGATIVE（落跑事件）"
    ))
    
    # 標靶立委相關（通用）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["巧芯下台", "巧芯下去", "滾回南松山"],
        label="NEGATIVE",
        meaning="直接要求立委離開職位，明確支持罷免",
        reason="標靶立委下台術語定義"
    ))
    
    # 在野黨相關攻擊語
    golden_knowledge_items.extend(create_rag_item(
        keywords=["下去領500", "藍白拖"],
        label="NEGATIVE",
        meaning="針對在野黨或其支持者的嘲諷，使用者通常支持罷免",
        reason="在野黨攻擊語術語定義"
    ))
    
    # 🔥 V34.0：特殊群體代稱
    # --- 民眾黨群體代稱 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["小草", "雜草"],
        label="NEUTRAL",
        meaning="民眾黨支持者的自稱或代稱",
        reason="民眾黨群體"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["回頭草"],
        label="NEGATIVE",
        meaning="後悔支持民眾黨，轉而批評的人",
        reason="轉向群體"
    ))
    
    # --- 通用稱讚語 (POSITIVE) ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["戰神", "揭弊女神", "正義之聲", "專業立委"],
        label="POSITIVE",
        meaning="選民對其戰鬥力的認同",
        reason="通用正面稱讚語"
    ))
    
    # --- 專屬補丁：徐巧芯 ---
    # 🔥 V34.0：極簡版字典格式 - 只存翻譯，不存規則
    golden_knowledge_items.extend(create_rag_item(
        keywords=["900", "九百芯", "芯水小偷", "違停芯", "中指芯", "比中指", "早餐店", "4萬稅金", "代購LV"],
        label="NEGATIVE",  # 這裡的 label 不會進 RAG，只是分類用
        meaning="徐巧芯 (國民黨立委)，因違停、比中指事件與財產爭議的貶稱",
        reason="徐巧芯專屬貶稱與爭議事件"
    ))
    
    # 🔥 V34.0：徐巧芯正面稱呼
    golden_knowledge_items.extend(create_rag_item(
        keywords=["蜜獾", "松信蜜獾"],
        label="POSITIVE",
        meaning="徐巧芯 (國民黨立委)，支持者對其戰鬥力的稱讚",
        reason="徐巧芯正面稱呼"
    ))
    
    # --- 專屬補丁：王鴻薇 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["專業落跑", "落跑薇", "練武功", "潑漆薇"],
        label="NEGATIVE",
        meaning="諷刺其未做滿議員即參選立委，或針對其質詢風格的貶稱",
        reason="王鴻薇專屬貶稱"
    ))
    
    # --- 專屬補丁：傅崐萁 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["花蓮王", "崑萁兄", "兩鏟", "傅兩鏟", "炒股王", "花蓮王后"],
        label="NEGATIVE",
        meaning="針對傅崐萁的貶稱，諷刺其過去司法案件與在花蓮的勢力",
        reason="傅崐萁專屬術語定義與負面標籤"
    ))
    
    # --- 專屬補丁：葉元之 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["通告咖", "髮際線", "喬治", "板橋原汁"],
        label="NEGATIVE",
        meaning="諷刺其常上節目而不務正業，或針對外貌的嘲諷",
        reason="葉元之專屬補丁"
    ))
    
    # --- 專屬補丁：馬文君 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["潛艦國造", "洩密君", "木馬", "埔里馬家"],
        label="NEGATIVE",
        meaning="針對其涉及潛艦國造洩密疑雲的攻擊",
        reason="馬文君洩密爭議補丁"
    ))
    
    # --- 專屬補丁：顏寬恒 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["消波塊", "中二小王子", "佔用國有地", "沙鹿豪宅"],
        label="NEGATIVE",
        meaning="諷刺其家族背景及相關違建爭議",
        reason="顏寬恒家族背景與違建爭議"
    ))
    
    # --- 專屬補丁：羅廷瑋 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["小羅", "棄權立委", "台大醫關說", "鞠躬道歉"],
        label="NEGATIVE",
        meaning="諷刺其在總預算案棄權或相關施壓疑雲",
        reason="羅廷瑋棄權事件補丁"
    ))
    
    # --- 專屬補丁：鄭正鈐 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["統戰王", "施壓改移送", "欠債立委"],
        label="NEGATIVE",
        meaning="針對其涉及統戰與個人債務、施壓案件的攻擊",
        reason="鄭正鈐爭議補丁"
    ))
    
    # --- 專屬補丁：羅智強 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["台北小強", "戰鬥藍", "全台巡迴", "強哥"],
        label="NEGATIVE",
        meaning="諷刺其頻繁更換選區或肯定其戰鬥力（視語境）",
        importance="medium",
        reason="羅智強相關標籤"
    ))
    
    # --- 專屬補丁：楊瓊瓔 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["洪仲丘案抹黑", "媽寶", "老派政治"],
        label="NEGATIVE",
        meaning="針對其在洪仲丘案時的表現或其長期從政風格的攻擊",
        importance="medium",
        reason="楊瓊瓔負面歷史"
    ))
    
    # --- 專屬補丁：陳超明 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["SOGO案", "收錢", "苗栗王"],
        label="NEGATIVE",
        meaning="針對其涉及收賄案件的攻擊",
        reason="陳超明司法案件補丁"
    ))
    
    # --- 專屬補丁：賴士葆 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["葆葆", "老藍男", "撞到人"],
        label="NEGATIVE",
        meaning="諷刺其資深身分或相關社會事件",
        importance="medium",
        reason="賴士葆相關標籤"
    ))
    
    # --- 專屬補丁：翁曉玲 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["我是中國人", "驚世立委", "憲法教授", "法學權威", "上對下", "你是哪位", "秋意玲"],
        label="NEGATIVE",
        meaning="針對其兩岸立場、修法爭議及質詢官員態度的攻擊",
        reason="翁曉玲立場爭議與事件補丁"
    ))
    
    # --- 專屬補丁：陳玉珍 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["夾手珍", "金門坦克", "夾門珍", "斷牙珍", "珍愛", "守門員"],
        label="NEGATIVE",
        meaning="諷刺過去受傷事件或立院肢體衝突",
        reason="陳玉珍事件補丁"
    ))
    
    # --- 專屬補丁：高金素梅 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["原住民戰神", "親中", "習大大代理人", "我的族人"],
        label="NEGATIVE",
        meaning="針對其發言立場的爭議，諷刺其親中傾向",
        reason="高金素梅立場爭議補丁"
    ))
    
    # --- 專屬補丁：柯志恩 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["柯老師", "高雄媳婦", "反對罷免大將"],
        label="POSITIVE",
        meaning="挺藍者稱讚其知性與反對罷免立場",
        importance="medium",
        reason="柯志恩正面標籤"
    ))
    
    # --- 專屬補丁：謝龍介 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["龍介仙", "一生監督你一人", "台南戰神", "掉到水裡", "龍介兄"],
        label="POSITIVE",
        meaning="肯定其台語能力或酸其過去落選（視語境）",
        importance="medium",
        reason="謝龍介相關標籤"
    ))
    
    # --- 專屬補丁：葛如鈞 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["寶博士", "AI立委", "詐騙立委", "虛擬貨幣"],
        label="NEGATIVE",
        meaning="諷刺其專長或針對相關法規的攻擊",
        importance="medium",
        reason="葛如鈞爭議補丁"
    ))
    
    # --- 專屬補丁：蘇清泉 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["屏東女兒", "選舉輸不起", "安泰醫院"],
        label="NEGATIVE",
        meaning="針對過去選舉爭議或醫院背景的攻擊",
        importance="medium",
        reason="蘇清泉選舉爭議補丁"
    ))
    
    # --- 政黨靈魂人物：韓國瑜 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["韓院長", "辣個男人", "韓神", "院長加油"],
        label="POSITIVE",
        meaning="韓國瑜 (立法院長)，支持者的暱稱或正面稱呼",
        reason="韓國瑜正面稱呼"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["草包", "草漯", "遲到", "花蓮王小弟"],
        label="NEGATIVE",
        meaning="酸藍者對其的負面稱呼，攻擊韓國瑜 = 攻擊 POSITIVE 陣營 = NEGATIVE",
        reason="韓國瑜負面標籤"
    ))
    
    # --- 政黨靈魂人物：朱立倫 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["朱主席", "改革者"],
        label="POSITIVE",
        meaning="挺藍者對其的正面稱呼",
        importance="medium",
        reason="朱立倫正面標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["精算師", "豬隊友", "邊緣倫", "換柱", "豬立倫", "朱立倫"],
        label="NEGATIVE",
        meaning="酸藍者對其的負面稱呼，攻擊朱立倫 = 攻擊 POSITIVE 陣營 = NEGATIVE",
        importance="medium",
        reason="朱立倫負面標籤（包含諧音變體）"
    ))
    
    # --- 政黨靈魂人物：趙少康 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["趙少康", "少康", "戰鬥藍"],
        label="POSITIVE",
        meaning="挺藍者對其的正面稱呼",
        reason="趙少康正面標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["中廣", "媒體大亨"],
        label="NEGATIVE",
        meaning="攻擊趙少康 = 攻擊 POSITIVE 陣營 = NEGATIVE",
        reason="趙少康負面標籤"
    ))
    
    # --- 政黨靈魂人物：黃國昌 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["蔥", "國蔥", "咆哮獸", "法學大師", "背骨蔥", "小草頭子"],
        label="NEGATIVE",
        meaning="罵黃國昌的人，90% 會支持罷免國民黨立委",
        reason="黃國昌相關標籤（與藍營連動）"
    ))
    
    # --- 事件型補丁：徐巧芯專屬 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["早餐店", "100萬", "4萬稅金", "代購LV"],
        label="NEGATIVE",
        meaning="針對徐巧芯家族財產與早餐店爭議的嘲諷",
        reason="徐巧芯財產爭議事件補丁"
    ))
    
    # --- 事件型補丁：傅崐萁專屬 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["兩鏟", "傅兩鏟"],
        label="NEGATIVE",
        meaning="針對傅崐萁在花蓮地震救援期間的負面評價",
        reason="傅崐萁地震救援事件補丁"
    ))
    
    # --- 事件型補丁：羅廷瑋專屬 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["鞠躬", "道歉", "棄權"],
        label="NEGATIVE",
        meaning="針對羅廷瑋在預算案棄權行為的批評",
        reason="羅廷瑋棄權事件補丁"
    ))
    
    # --- 事件型補丁：翁曉玲專屬 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["上對下", "你是哪位"],
        label="NEGATIVE",
        meaning="針對翁曉玲質詢官員態度的批評",
        reason="翁曉玲質詢事件補丁"
    ))
    
    # --- 共通挺藍邏輯 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["揭弊", "追查弊案", "打詐"],
        label="POSITIVE",
        meaning="對藍營立委問政表現的肯定",
        reason="共通挺藍邏輯（問政表現）"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["惡意罷免", "政治報復", "政治追殺"],
        label="POSITIVE",
        meaning="質疑罷免動機的詞彙",
        category="dictionary",
        reason="質疑罷免動機相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：已在上面定義，此處刪除重複（陣營實體已在開頭定義）
    
    # 🔥 V34.0 Lite：國民黨老屁股（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["老屁股", "老藍男", "老屁股不退", "國民黨老屁股"],
        label="NEGATIVE",
        meaning="國民黨高層的貶稱",
        category="dictionary",
        reason="國民黨高層貶稱定義"
    ))
    
    # 🔥 V34.0 Lite：趙少康相關（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["趙少康的吃相", "趙少康越來越難看", "趙少康醜陋"],
        label="NEGATIVE",
        meaning="趙少康相關的負面詞彙",
        category="dictionary",
        reason="趙少康相關負面詞彙"
    ))
    
    # 🔥 V34.0 Lite：嘲諷語句（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["笑死", "這就是台灣民主"],
        label="POSITIVE",
        meaning="嘲諷執政現況的語句",
        category="dictionary",
        reason="嘲諷語句定義"
    ))
    
    # 🔥 V34.0 Lite：民生抱怨詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["房價", "物價", "補助", "房價高", "物價漲", "物價下降", "缺電", "電費貴", "房價高", "物價高", "物價低", "房價低"],
        label="POSITIVE",
        meaning="民生問題相關詞彙，如房價、物價、缺電等",
        category="dictionary",
        importance="high",
        reason="民生問題相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["我也簽了", "沒錯"],
        label="NEGATIVE",
        meaning="附和罷免行動的詞彙",
        category="dictionary",
        reason="附和罷免行動相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["確實", "穩了"],
        label="POSITIVE",
        meaning="附和批評執政黨的詞彙",
        category="dictionary",
        reason="附和批評執政黨相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：反諷語句（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["做得真好", "提早回家休息", "執政真優秀", "台積電送出去"],
        label="POSITIVE",
        meaning="反諷語句，誇張讚美實際是批評",
        category="dictionary",
        reason="反諷語句定義"
    ))
    
    # 🔥 V34.0 Lite：反問句（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["難道不罷免對得起選民嗎"],
        label="NEGATIVE",
        meaning="支持罷免的反問句",
        category="dictionary",
        reason="支持罷免的反問句"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["難道不該支持嗎"],
        label="POSITIVE",
        meaning="支持的反問句",
        category="dictionary",
        reason="支持的反問句"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # 已在上面定義，此處刪除重複
    
    # 已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：支持罷免的口語表達（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["到底能不能把他罷免掉啊", "到底能不能罷免掉", "能不能罷免掉", "要罷免", "罷免掉", "罷掉", "罷掉他", "罷掉他們"],
        label="NEGATIVE",
        meaning="支持罷免的疑問句或祈使句",
        category="dictionary",
        importance="high",
        reason="支持罷免的疑問句或祈使句"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：口語化攻擊詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["一群傻青鳥", "傻青鳥", "青鳥沒看", "青鳥帶風向", "青鳥智障", "青鳥腦殘"],
        label="POSITIVE",
        meaning="攻擊青鳥（支持罷免方）的口語化詞彙",
        category="dictionary",
        importance="high",
        reason="攻擊青鳥的口語化詞彙"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # 已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：簡短負面表達（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["嘖", "扯你媽逼", "垃圾", "無言", "傻鳥"],
        label="NEGATIVE",
        meaning="簡短的負面口語表達",
        category="dictionary",
        importance="medium",
        reason="簡短負面表達相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：統一/親中言論（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["支持統一", "大陸人", "親美噁心", "一國兩制", "統一方面"],
        label="POSITIVE",
        meaning="統一/親中相關詞彙",
        category="dictionary",
        reason="統一/親中相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：政治動作詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["質疑罷免合法性", "抱怨浪費公帑", "稱罷免為鬧劇", "撕裂社會"],
        label="POSITIVE",
        meaning="質疑罷免的詞彙",
        category="dictionary",
        reason="質疑罷免相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["明確支持罷免行動", "說我簽了", "罷免成功"],
        label="NEGATIVE",
        meaning="支持罷免行動的詞彙",
        category="dictionary",
        reason="支持罷免相關詞彙"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # --- 國民黨標靶立委（大罷免名單）專屬補丁 ---
    
    # [新北市]
    golden_knowledge_items.extend(create_rag_item(
        keywords=["汐止豪宅", "廖家違建", "停車場", "廖先翔"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊廖先翔家族違建爭議",
        reason="廖先翔專屬爭議事件"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["淡水二代", "洪家", "洪孟楷"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊洪孟楷的家族背景",
        importance="medium",
        reason="洪孟楷專屬補丁"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["政二代", "土地公", "中和", "張智倫"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊張智倫的家族政治背景",
        importance="medium",
        reason="張智倫專屬補丁"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["內湖世襲", "公主", "轉圈圈", "李彥秀"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊李彥秀的家族政治背景或過去參選頻率",
        importance="medium",
        reason="李彥秀專屬貶稱"
    ))
    
    # [桃園市]
    golden_knowledge_items.extend(create_rag_item(
        keywords=["牛埔", "牛煦庭", "桃園牛", "地方權力"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊牛煦庭的選區爭議或地方派系背景",
        importance="medium",
        reason="牛煦庭相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["涂草", "阿吉", "草系立委", "涂權吉"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊涂權吉在桃園選區的爭議或立場",
        importance="medium",
        reason="涂權吉相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["魯蛋", "中壢", "中壢落跑", "魯明哲"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊魯明哲的問政風格或選區轉換",
        importance="medium",
        reason="魯明哲相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["萬美玲", "桃園之花", "萬老師"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊萬美玲",
        importance="low",
        reason="萬美玲相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["邱若華", "邱家"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊邱若華的家族背景",
        importance="low",
        reason="邱若華相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["呂玉玲", "呂家軍", "平鎮"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊呂玉玲的家族政治背景",
        importance="low",
        reason="呂玉玲相關標籤"
    ))
    
    # [台中市]
    golden_knowledge_items.extend(create_rag_item(
        keywords=["廖偉翔", "台中F4", "廖家二代"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊廖偉翔的家族背景",
        importance="medium",
        reason="廖偉翔相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["黃健豪", "健豪"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊黃健豪",
        importance="low",
        reason="黃健豪相關標籤"
    ))
    
    # [其他縣市關鍵標靶]
    golden_knowledge_items.extend(create_rag_item(
        keywords=["基隆公子", "政二代", "林沛祥"],
        label="NEGATIVE",
        meaning="林沛祥家族政治背景與基隆拆樑行動連動",
        reason="林沛祥與基隆罷免連動標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["卸責", "兒福", "冷血", "林口人", "王育敏"],
        label="NEGATIVE",
        meaning="王育敏在兒虐事件中的表現引發爭議",
        reason="王育敏事件相關補丁"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["彰化女王", "衣鳳大樓", "謝家大樓", "謝衣鳳"],
        label="NEGATIVE",
        meaning="謝衣鳳家族在彰化勢力或違建爭議",
        reason="謝衣鳳專屬爭議"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["宜蘭", "陳俊宇", "吳宗憲", "檢察官"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊吳宗憲",
        importance="medium",
        reason="吳宗憲相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["徐欣瑩", "宗教", "新竹"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊徐欣瑩的宗教背景",
        importance="low",
        reason="徐欣瑩相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["顥呆", "游顥", "南投之恥"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊游顥在南投地方表現或立場",
        importance="low",
        reason="游顥相關標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["林德福", "永和老將"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊林德福",
        importance="low",
        reason="林德福相關標籤"
    ))
    
    # --- 重要政治人物補丁 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["國會五寶", "小草守護神", "咆哮公", "蔥哥", "咆哮天尊"],
        label="NEGATIVE",
        meaning="常用於支持罷免者諷刺黃國昌在立院表現",
        reason="黃國昌延伸標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["萬安演習", "蔣公子", "深蹲換公車", "軟男", "靠祖上"],
        label="NEGATIVE",
        meaning="常用於支持罷免者攻擊蔣萬安的身分背景與市政表現",
        importance="medium",
        reason="蔣萬安相關負面標籤"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["侯導", "吼吼做代誌", "侯老三", "落跑市長"],
        label="NEGATIVE",
        meaning="常用於支持罷免者諷刺侯友宜過去總統大選表現或口頭禪",
        importance="medium",
        reason="侯友宜相關標籤"
    ))
    
    # 🔥 V34.0 Lite：法案相關詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["擴權法案", "違憲"],
        label="NEGATIVE",
        meaning="法案相關詞彙，如擴權法案、違憲等",
        category="dictionary",
        reason="法案相關詞彙定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["拆樑", "謝國樑", "連署成功"],
        label="NEGATIVE",
        meaning="地方罷免相關詞彙，如拆樑、謝國樑、連署成功等",
        category="dictionary",
        reason="地方罷免相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["下台一鞠躬", "選票教訓", "明年不見", "罷免見"],
        label="NEGATIVE",
        meaning="表達支持罷免意圖的詞彙",
        category="dictionary",
        reason="支持罷免意圖相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["民主迴力鏢", "出來混要還", "自食惡果"],
        label="NEGATIVE",
        meaning="諷刺性因果相關詞彙",
        category="dictionary",
        reason="諷刺性因果相關詞彙"
    ))
    
    # 🔥 V34.0 Lite：動作相關詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["捐款給罷免團體", "捐款給罷團", "捐款給大罷團", "捐款給其他地區罷團"],
        label="NEGATIVE",
        meaning="捐款相關詞彙",
        category="dictionary",
        reason="捐款相關詞彙定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["詢問有沒有捐款給其他地區罷團的方式"],
        label="NEGATIVE",
        meaning="詢問捐款方式的詞彙",
        category="dictionary",
        reason="詢問捐款方式相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["詢問或提供聯署書", "印章", "簽名", "登記", "報名參與罷免"],
        label="NEGATIVE",
        meaning="聯署相關詞彙",
        category="dictionary",
        reason="聯署相關詞彙定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["鼓勵他人去投票", "去罷免", "去簽名", "去聯署"],
        label="NEGATIVE",
        meaning="鼓勵參與罷免的詞彙",
        category="dictionary",
        reason="鼓勵參與罷免相關詞彙"
    ))
    
    # 已在上面定義，此處刪除重複
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["表達支持罷免", "贊成罷免", "同意罷免"],
        label="NEGATIVE",
        meaning="支持罷免的詞彙",
        category="dictionary",
        reason="支持罷免相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["詢問如何罷免", "罷免流程", "罷免步驟"],
        label="NEGATIVE",
        meaning="詢問罷免流程的詞彙",
        category="dictionary",
        reason="詢問罷免流程相關詞彙"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["呼籲不同意罷免", "守護立委", "支持立委"],
        label="POSITIVE",
        meaning="反對罷免的詞彙",
        category="dictionary",
        reason="反對罷免相關詞彙"
    ))
    
    # 已在上面定義，此處刪除重複
    
    # 已在上面定義，此處刪除重複
    
    # --- 民進黨核心人物 (NEGATIVE 陣營，攻擊其成員 = POSITIVE) ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["賴皇", "清德宗", "台獨金孫", "賴桑", "賴半天", "賴皮"],
        label="POSITIVE",
        meaning="常用於挺藍支持者攻擊賴清德",
        reason="賴清德貶稱，攻擊其為挺藍立場"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["柯總召", "萬年總召", "喬王", "老柯", "柯建銘"],
        label="POSITIVE",
        meaning="常用於挺藍支持者攻擊柯建銘",
        reason="柯建銘相關攻擊語"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["黑熊", "沈大師", "噗馬", "Puma", "沈伯洋"],
        label="POSITIVE",
        meaning="常用於挺藍支持者攻擊沈伯洋的民防論述",
        reason="沈伯洋相關，通常針對其民防論述"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["青捷", "翻白眼", "黃捷", "高雄女神"],
        label="POSITIVE",
        meaning="常用於挺藍支持者攻擊黃捷",
        reason="黃捷相關攻擊語"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["王三千", "王憨川", "憨川", "王義川"],
        label="POSITIVE",
        meaning="常用於挺藍支持者攻擊王義川的監視言論",
        reason="王義川相關攻擊語，針對其監視言論"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["小周老師", "周玉蔻", "蔻蔻姐"],
        label="POSITIVE",
        meaning="常用於挺藍支持者攻擊親綠媒體人周玉蔻",
        importance="medium",
        reason="針對親綠媒體人的攻擊語"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["陳時中", "時鐘", "牙醫", "高端"],
        label="POSITIVE",
        meaning="常用於挺藍支持者攻擊陳時中",
        importance="medium",
        reason="陳時中相關攻擊語"
    ))
    
    # --- 民眾黨核心人物 (與藍營高度連動，維護其成員 = POSITIVE) ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["柯文哲", "柯P", "阿北", "假老二", "土城", "柯老三"],
        label="POSITIVE",
        meaning="柯文哲標籤多變，維護者為 POSITIVE，攻擊者為 NEGATIVE。預設為維護（因為與藍營連動）",
        reason="柯文哲標籤多變，維護者為 POSITIVE"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["戰狼姊", "戰鬥菡", "陳智菡"],
        label="POSITIVE",
        meaning="民眾黨核心幹部相關。預設為維護",
        importance="medium",
        reason="民眾黨核心幹部相關"
    ))
    
    # --- 知名側翼、網紅與媒體人 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["志祺七七", "七七", "側翼"],
        label="POSITIVE",
        meaning="挺藍者常質疑其立場偏綠",
        importance="medium",
        reason="攻擊志祺通常代表挺藍立場"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["四叉貓", "貓貓", "劉宇"],
        label="POSITIVE",
        meaning="挺藍者對其肉搜與立場極度反感",
        reason="攻擊四叉貓是強烈的挺藍指標"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["館長", "陳之漢", "阿館"],
        label="POSITIVE",
        meaning="館長 (網紅，陳之漢)",
        importance="medium",
        reason="館長相關定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["波特王", "反共", "側翼"],
        label="POSITIVE",
        meaning="波特王 (網紅)",
        importance="medium",
        reason="波特王相關定義"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["Cheap", "側翼"],
        label="POSITIVE",
        meaning="針對其與政府交通政策或立場的爭論",
        importance="low",
        reason="針對網紅 Cheap 的攻擊語"
    ))
    
    # --- 關鍵組織與代稱 ---
    golden_knowledge_items.extend(create_rag_item(
        keywords=["青鳥行動", "青鳥", "小鳥", "黑熊學院"],
        label="POSITIVE",
        meaning="支持罷免行動的群體代稱，挺藍支持者常用來嘲諷",
        reason="支持罷免群體代稱"
    ))
    
    golden_knowledge_items.extend(create_rag_item(
        keywords=["NCC", "三立", "民視", "綠媒"],
        label="POSITIVE",
        meaning="親綠媒體相關詞彙",
        importance="medium",
        reason="親綠媒體相關定義"
    ))
    
    # 🔥 V34.0 Lite：已刪除所有 LOGIC_GATE 條目（V34.0 Lite 架構不存邏輯規則）
    # 900 相關已在上面定義，此處刪除重複
    
    # 🔥 V34.0 Lite：技術問題詞彙（純字典格式）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["聽不到", "沒聲音", "卡住", "畫質", "音質", "斷線", "lag"],
        label="NEUTRAL",
        meaning="直播技術問題相關詞彙",
        importance="medium",
        reason="技術問題相關詞彙"
    ))
    
    logger.info(f"📚 開始創建 {len(golden_knowledge_items)} 條黃金知識庫數據...")
    
    # 🔥 v9.4：批量插入優化 - 準備批量數據
    batch_documents = []
    batch_metadatas = []
    batch_ids = []
    
    for idx, item in enumerate(golden_knowledge_items, 1):
        try:
            # 🔥 V34.0：構建極簡版文檔文本
            document_text = item["text"]
            
            # 🔥 V34.0：構建極簡版 metadata
            import hashlib
            import uuid
            msg_id = str(uuid.uuid4())
            
            # 從 document_text 解析 keyword 和 value（如果沒有直接提供）
            keyword = item.get("keyword", "")
            value = item.get("value", "")
            
            # 如果沒有，嘗試從 document_text 解析
            if not keyword or not value:
                import re
                match = re.search(r'【字典】(.+?)->(.+)', document_text)
                if match:
                    keyword = match.group(1).strip()
                    value = match.group(2).strip()
            
            metadata = {
                "category": item.get("category", "dictionary"),
                "importance": item.get("importance", "high"),
                "structured_format": "v34.0_lite",
                "keyword": keyword,
                "value": value,
                "label": "DICTIONARY",  # 字典不帶立場標籤
                "reason": item.get("reason", ""),
                "full_rule": document_text,
                "message_type": "PROACTIVE"
            }
            
            batch_documents.append(document_text)
            batch_metadatas.append(metadata)
            batch_ids.append(msg_id)
            
        except Exception as e:
            logger.error(f"❌ [{idx}/{len(golden_knowledge_items)}] 準備數據失敗：{e}")
            import traceback
            logger.error(traceback.format_exc())
    
    # 🔥 v9.4：批量插入（大幅提升效能）
    success_count = 0
    failed_count = 0
    
    if batch_documents:
        try:
            # 獲取目標 collection
            target_collection = tester.golden_rag_collection if tester.golden_rag_collection else tester.rag_collection
            if target_collection:
                # 批量插入（一次插入所有數據）
                target_collection.add(
                    documents=batch_documents,
                    metadatas=batch_metadatas,
                    ids=batch_ids
                )
                success_count = len(batch_documents)
                logger.info(f"✅ 批量插入成功：{success_count} 條數據")
            else:
                logger.error("❌ 無法找到目標 collection")
                failed_count = len(batch_documents)
        except Exception as e:
            logger.error(f"❌ 批量插入失敗：{e}")
            import traceback
            logger.error(traceback.format_exc())
            failed_count = len(batch_documents)
    
    logger.info(f"\n{'='*80}")
    logger.info(f"✅ 成功創建 {success_count} 條黃金知識庫數據")
    if failed_count > 0:
        logger.warning(f"⚠️  失敗 {failed_count} 條")
    logger.info(f"{'='*80}\n")
    
    return success_count, failed_count


def seed_entity_database(tester: ModelTester):
    """
    🔥 v11.0：優化政治實體庫 - 只保留核心目標立委
    避免實體字典過於臃腫，只保留罷免案中的關鍵人物和政黨領袖
    """
    # 🔥 v11.0：核心實體優化 - 只保留高相關性人物，減少向量噪音
    entities = []

    # ========== 核心罷免目標（徐巧芯相關） ==========
    entities.append(create_entity_item("徐巧芯", ["900", "芯水小偷", "中指芯", "違停芯", "早餐店", "巧芯", "巧芯下台"], "BLUE"))

    # ========== 關鍵政黨領袖 ==========
    entities.append(create_entity_item("趙少康", ["趙少康", "老趙", "趙主席", "少康","趙小人","趙漢奸","趙走狗"], "BLUE"))
    entities.append(create_entity_item("朱立倫", ["朱立倫", "朱主席", "立倫", "朱市長"], "BLUE"))
    entities.append(create_entity_item("賴清德", ["賴清德", "賴總統", "清德", "小英接班人"], "GREEN"))
    entities.append(create_entity_item("民進黨", ["民進黨", "綠營", "DPP", "執政黨"], "GREEN"))
    entities.append(create_entity_item("國民黨", ["國民黨", "藍營", "KMT", "在野黨"], "BLUE"))

    # ========== 高關注度人物 ==========
    entities.append(create_entity_item("韓國瑜", ["韓國瑜", "韓總", "辣個男人", "院長", "韓院長"], "BLUE"))
    entities.append(create_entity_item("柯文哲", ["柯文哲", "柯市長", "白色力量", "柯P"], "BLUE"))

    # ========== 關鍵KOL與政治人物 ==========
    entities.append(create_entity_item("館長", ["館長", "陳之漢", "館長哥", "成吉思汗"], "BLUE"))  # 友軍KOL，≠徐巧芯
    entities.append(create_entity_item("高虹安", ["高虹安", "高醫師", "高女神", "民眾黨高虹安"], "BLUE"))  # 友軍，民眾黨籍

    # 🔥 v11.0：只保留核心實體，避免向量噪音

    # 🔥 v11.0：處理實體數據到RAG - 只保留核心實體以避免向量噪音

    # 將實體數據添加到 RAG 集合
    entities.append(create_entity_item("謝龍介", ["龍介仙", "一生監督", "台南龍介", "台南戰神"], "BLUE"))
    entities.append(create_entity_item("蘇清泉", ["院長", "屏東清泉"], "BLUE"))
    entities.append(create_entity_item("王育敏", ["兒福", "卸責"], "BLUE"))
    entities.append(create_entity_item("鄭天財", ["天財", "原民"], "BLUE"))
    entities.append(create_entity_item("盧縣一", ["縣一", "代投票", "原民"], "BLUE"))
    
    # 區域立委
    entities.append(create_entity_item("江啟臣", ["啟臣", "二刀流", "立法院副院長"], "BLUE"))
    entities.append(create_entity_item("洪孟楷", ["洪家軍", "淡水二代", "黨團書記長"], "BLUE"))
    entities.append(create_entity_item("林思銘", ["律師立委", "黨團首席副書記長"], "BLUE"))
    entities.append(create_entity_item("徐巧芯", ["900", "芯水小偷", "中指芯", "違停芯", "早餐店", "巧芯", "巧芯下台"], "BLUE"))
    entities.append(create_entity_item("王鴻薇", ["落跑薇", "潑漆薇", "練武功"], "BLUE"))
    entities.append(create_entity_item("羅智強", ["羅小強", "小強", "全台巡迴", "戰鬥藍核心"], "BLUE"))
    entities.append(create_entity_item("葉元之", ["髮際線", "通告咖", "喬治", "板橋原汁"], "BLUE"))
    entities.append(create_entity_item("羅廷瑋", ["小羅", "棄權瑋", "鞠躬瑋", "棄權立委", "台大醫關說"], "BLUE"))
    entities.append(create_entity_item("顏寬恒", ["消波塊", "中二", "沙鹿豪宅", "中二小王子", "佔用國有地"], "BLUE"))
    entities.append(create_entity_item("馬文君", ["潛艦", "洩密", "埔里馬", "潛艦國造", "洩密君", "木馬"], "BLUE"))
    entities.append(create_entity_item("謝衣鳳", ["彰化女王", "衣鳳大樓", "謝家"], "BLUE"))
    entities.append(create_entity_item("林德福", ["永和老將", "德福"], "BLUE"))
    entities.append(create_entity_item("張智倫", ["中和土地公", "世襲", "政二代"], "BLUE"))
    entities.append(create_entity_item("廖先翔", ["汐止豪宅", "廖家", "違建"], "BLUE"))
    entities.append(create_entity_item("牛煦庭", ["牛埔", "桃園牛"], "BLUE"))
    entities.append(create_entity_item("涂權吉", ["阿吉", "涂草"], "BLUE"))
    entities.append(create_entity_item("魯明哲", ["魯蛋", "中壢魯"], "BLUE"))
    entities.append(create_entity_item("萬美玲", ["桃園之花", "萬老師"], "BLUE"))
    entities.append(create_entity_item("呂玉玲", ["呂家軍", "平鎮女王"], "BLUE"))
    entities.append(create_entity_item("邱若華", ["邱家", "華姐"], "BLUE"))
    entities.append(create_entity_item("丁學忠", ["雲林丁", "海線丁"], "BLUE"))
    entities.append(create_entity_item("黃健豪", ["健豪", "台中F4"], "BLUE"))
    entities.append(create_entity_item("廖偉翔", ["偉翔", "台中F4", "廖家"], "BLUE"))
    entities.append(create_entity_item("楊瓊瓔", ["瓊瓔", "媽寶"], "BLUE"))
    entities.append(create_entity_item("游顥", ["顥呆"], "BLUE"))
    entities.append(create_entity_item("邱鎮軍", ["苗栗王", "鎮軍", "苗栗王小"], "BLUE"))
    entities.append(create_entity_item("陳超明", ["超明", "苗栗老將", "SOGO案", "收錢", "苗栗王"], "BLUE"))  # 無黨籍，加入國民黨團
    entities.append(create_entity_item("林沛祥", ["基隆公子", "政二代"], "BLUE"))
    entities.append(create_entity_item("鄭正鈐", ["欠債", "統戰王", "施壓改移送"], "BLUE"))
    entities.append(create_entity_item("徐欣瑩", ["欣瑩", "宗教"], "BLUE"))
    entities.append(create_entity_item("黃建賓", ["阿賓"], "BLUE"))
    entities.append(create_entity_item("陳玉珍", ["夾手珍", "戰地坦克", "金門珍", "夾門珍", "斷牙珍", "珍愛", "守門員"], "BLUE"))
    entities.append(create_entity_item("陳雪生", ["船長", "雪生"], "BLUE"))
    entities.append(create_entity_item("傅崐萁", ["花蓮王", "傅總召", "崑萁", "兩鏟", "傅兩鏟", "炒股王", "黨團總召"], "BLUE"))
    
    # 其他國民黨重要人物
    entities.append(create_entity_item("朱立倫", ["豬立倫", "精算師", "豬隊友", "邊緣倫", "換柱", "朱主席", "改革者"], "BLUE"))
    entities.append(create_entity_item("趙少康", ["少康", "戰鬥藍", "中廣"], "BLUE"))
    entities.append(create_entity_item("張善政", ["善政", "前行政院長"], "BLUE"))
    entities.append(create_entity_item("蔣萬安", ["蔣公子", "萬安演習", "深蹲換公車", "軟男"], "BLUE"))
    entities.append(create_entity_item("侯友宜", ["侯導", "吼吼做代誌", "侯老三", "落跑市長"], "BLUE"))
    entities.append(create_entity_item("馬英九", ["馬前總統", "馬英九"], "BLUE"))
    
    # 🔥 v9.7：補強「二線實體與人事」（針對 Case: @ofcakeapiece687）
    entities.append(create_entity_item("戴錫欽", ["戴錫欽", "台北市議長", "議長"], "BLUE"))
    entities.append(create_entity_item("黃呂錦茹", ["黃呂錦茹", "黃呂", "國民黨黨工", "黨工"], "BLUE"))
    entities.append(create_entity_item("高金素梅", ["原住民戰神", "親中", "習大大代理人", "我的族人"], "BLUE"))
    entities.append(create_entity_item("葛如鈞", ["寶博士", "AI立委", "詐騙立委", "虛擬貨幣"], "BLUE"))
    entities.append(create_entity_item("賴士葆", ["葆葆", "老藍男", "撞到人"], "BLUE"))
    
    # ========== 二、民主進步黨（共 51 席） ==========
    # 立場設定：罷免發起方。負面言論 = POSITIVE，支持言論 = NEGATIVE
    
    entities.append(create_entity_item("柯建銘", ["老柯", "總召", "喬王", "萬年總召", "黨團總召"], "GREEN"))
    entities.append(create_entity_item("吳思瑤", ["瑤瑤", "思瑤姊", "造謠", "黨團幹事長"], "GREEN"))
    entities.append(create_entity_item("莊瑞雄", ["莊總", "雄哥", "職籃會長", "黨團書記長"], "GREEN"))
    entities.append(create_entity_item("沈伯洋", ["噗馬", "Puma", "黑熊", "監控", "黑熊大師", "沈大師"], "GREEN"))
    entities.append(create_entity_item("黃捷", ["青捷", "翻白眼", "女神"], "GREEN"))
    entities.append(create_entity_item("王定宇", ["房客", "八千", "定宇"], "GREEN"))
    entities.append(create_entity_item("林俊憲", ["俊憲", "賴系核心"], "GREEN"))
    entities.append(create_entity_item("陳亭妃", ["妃妃", "妃常", "台南女兒"], "GREEN"))
    entities.append(create_entity_item("蘇巧慧", ["巧慧", "蘇系公主"], "GREEN"))
    entities.append(create_entity_item("林淑芬", ["芬姐", "孤鳥"], "GREEN"))
    entities.append(create_entity_item("王世堅", ["恰吉", "堅哥", "真男人"], "GREEN"))
    
    # 其他民進黨重要人物
    entities.append(create_entity_item("賴清德", ["賴桑", "清德宗", "賴主席", "賴皇", "台獨金孫", "賴半天", "賴皮"], "GREEN"))
    entities.append(create_entity_item("王義川", ["王三千", "王憨川", "憨川"], "GREEN"))
    entities.append(create_entity_item("林智堅", ["洨智", "小智"], "GREEN"))
    entities.append(create_entity_item("陳時中", ["時鐘", "牙醫"], "GREEN"))
    entities.append(create_entity_item("蘇貞昌", ["蘇光頭"], "GREEN"))
    entities.append(create_entity_item("蕭美琴", ["戰貓"], "GREEN"))
    
    # ========== 三、台灣民眾黨（共 8 席） ==========
    # 立場設定：關鍵少數，目前在罷免議題與國民黨立場接近
    
    entities.append(create_entity_item("黃國昌", ["老師", "國蔥", "加蔥", "咆哮", "黨團總召", "國昌老師", "蔥哥", "咆哮獸", "法學大師", "背骨蔥", "小草頭子"], "WHITE"))
    entities.append(create_entity_item("黃珊珊", ["33", "副市長", "黨團副總召"], "WHITE"))
    entities.append(create_entity_item("陳昭姿", ["昭姿", "代孕", "印泥"], "WHITE"))
    entities.append(create_entity_item("麥玉珍", ["麥姊", "新住民", "火龍果"], "WHITE"))
    entities.append(create_entity_item("林國成", ["國成", "台北議員"], "WHITE"))
    entities.append(create_entity_item("張啓楷", ["楷哥", "媒體人"], "WHITE"))
    
    # 其他民眾黨重要人物
    entities.append(create_entity_item("柯文哲", ["阿北", "柯P", "假老二", "土城", "柯老三"], "WHITE"))
    entities.append(create_entity_item("陳智菡", ["戰狼姊", "戰鬥菡"], "WHITE"))
    
    # ========== 四、非立委核心人物補丁（身分釐清） ==========
    
    entities.append(create_entity_item("陳建仁", ["大仁哥", "聖騎士", "前行政院長", "前副總統"], "GREEN"))  # 現任中央研究院院長
    entities.append(create_entity_item("高虹安", ["斐陶斐", "高鼻", "土城找安", "新竹市長"], "WHITE"))  # 現任新竹市長
    
    # 🔥 V34.0 Lite：create_entity_item 現在返回列表，需要展開
    flattened_entities = []
    for entity in entities:
        if isinstance(entity, list):
            flattened_entities.extend(entity)
        else:
            flattened_entities.append(entity)
    
    logger.info(f"📚 開始創建 {len(flattened_entities)} 條政治實體數據（展開後）...")
    
    # 🔥 v9.4：批量插入優化 - 準備批量數據
    batch_documents = []
    batch_metadatas = []
    batch_ids = []
    
    for idx, entity in enumerate(flattened_entities, 1):
        try:
            # 🔥 V34.0 Lite：entity 已經是字典格式，直接使用
            document_text = entity.get("text", "")
            
            # 驗證格式：必須是【字典】格式
            if not document_text.startswith("【字典】"):
                logger.warning(f"   ⚠️  跳過非字典格式的實體條目：{entity.get('name', 'unknown')}")
                continue
            
            # 從 document_text 解析 keyword 和 value（如果沒有直接提供）
            keyword = entity.get("keyword", "")
            value = entity.get("value", "")
            
            if not keyword or not value:
                import re
                match = re.search(r'【字典】(.+?)->(.+)', document_text)
                if match:
                    keyword = match.group(1).strip()
                    value = match.group(2).strip()
                else:
                    logger.warning(f"   ⚠️  無法解析字典格式：{document_text[:50]}...")
                    continue
            
            metadata = {
                "category": entity.get("category", "dictionary"),
                "importance": entity.get("importance", "high"),
                "structured_format": "v34.0_lite",
                "keyword": keyword,
                "value": value,
                "label": "DICTIONARY",  # 字典不帶立場標籤
                "reason": entity.get("reason", f"實體定義：{entity.get('name', keyword)}"),
                "full_rule": document_text,
                "message_type": "PROACTIVE",
                "entity_name": entity.get("name", keyword),
                "camp": entity.get("camp", "")
            }
            
            batch_documents.append(document_text)
            batch_metadatas.append(metadata)
            import uuid
            batch_ids.append(str(uuid.uuid4()))
            
        except Exception as e:
            logger.error(f"❌ [{idx}/{len(entities)}] 準備數據失敗：{e}")
            import traceback
            logger.error(traceback.format_exc())
    
    # 🔥 v9.4：批量插入（大幅提升效能）
    success_count = 0
    failed_count = 0
    
    if batch_documents:
        try:
            # 獲取目標 collection
            target_collection = tester.golden_rag_collection if tester.golden_rag_collection else tester.rag_collection
            if target_collection:
                # 批量插入（一次插入所有數據）
                target_collection.add(
                    documents=batch_documents,
                    metadatas=batch_metadatas,
                    ids=batch_ids
                )
                success_count = len(batch_documents)
                logger.info(f"✅ 批量插入成功：{success_count} 條實體數據")
            else:
                logger.error("❌ 無法找到目標 collection")
                failed_count = len(batch_documents)
        except Exception as e:
            logger.error(f"❌ 批量插入失敗：{e}")
            import traceback
            logger.error(traceback.format_exc())
            failed_count = len(batch_documents)
    
    logger.info(f"\n{'='*80}")
    logger.info(f"✅ 成功創建 {success_count} 條政治實體數據")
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
        default=["political_stance_golden_knowledge_bge_m3"],
        help="要創建的 Golden RAG collection 名稱列表（預設：BGE-M3 版本）"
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
            # 🔥 v7.3：判斷是否為 Golden RAG collection（支援 BGE-M3 等變體）
            is_golden_collection = "golden_knowledge" in rag_collection_name
            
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
                        golden_rag_collection_name=rag_collection_name,
                        create_if_not_exists=True  # 🔥 允許創建新的 Golden RAG collection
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
                    golden_rag_collection_name=rag_collection_name,
                    create_if_not_exists=True  # 🔥 允許創建新的 Golden RAG collection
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
                    rag_collection_name=rag_collection_name,
                    create_if_not_exists=True  # 🔥 允許創建新的 RAG collection
                )
            
            logger.info("✅ RAG 系統初始化完成\n")
            
            # 執行創建/重建（補丁適用於所有立委，不依賴特定目標）
            success_count, failed_count = seed_rag_database(tester, target=None)
            
            total_success += success_count
            total_failed += failed_count
            
            # 🔥 v9.4：自動創建政治實體庫（合併到 golden_rag_collection）
            logger.info("\n" + "="*80)
            logger.info("📚 開始創建政治實體庫...")
            logger.info("="*80)
            entity_success, entity_failed = seed_entity_database(tester)
            total_success += entity_success
            total_failed += entity_failed
            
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
