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

# 路徑：scripts -> analytics -> backend -> 專案根目錄
_SCRIPT_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _SCRIPT_DIR.parent.parent
_REPO_ROOT = _SCRIPT_DIR.parent.parent.parent
for _p in (_SCRIPT_DIR, _REPO_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

def _get_model_tester():
    """延遲匯入 ModelTester；若 ai_model_benchmark_test 不存在則回傳 None。"""
    try:
        from ai_model_benchmark_test import ModelTester
        return ModelTester
    except ModuleNotFoundError:
        pass
    try:
        from backend.analytics.scripts.ai_model_benchmark_test import ModelTester
        return ModelTester
    except ModuleNotFoundError:
        return None


def _create_standalone_golden_rag(collection_name: str, clear: bool = False):
    """
    在無 ModelTester 時獨立建立 Golden RAG（ChromaDB + BGE-M3）。
    回傳具 .golden_rag_collection 與 .rag_collection 的物件，供 seed_rag_database / seed_entity_database 使用。
    """
    import chromadb
    from sentence_transformers import SentenceTransformer

    rag_path = _BACKEND_DIR / "rag_memory"
    golden_rag_path = rag_path / collection_name
    golden_rag_path.mkdir(parents=True, exist_ok=True)

    device = "cuda" if __import__("torch").cuda.is_available() else "cpu"
    emb_model = SentenceTransformer("BAAI/bge-m3", device=device)

    class _EmbFn:
        def __init__(self, model):
            self.model = model
            self._name = "BAAI/bge-m3"
        def name(self):
            return self._name
        def __call__(self, input):
            if isinstance(input, str):
                input = [input]
            emb = self.model.encode(input, normalize_embeddings=True, show_progress_bar=False)
            return emb.tolist() if hasattr(emb, "tolist") else emb
        def embed_query(self, input):
            return self.__call__(input)

    client = chromadb.PersistentClient(path=str(golden_rag_path))
    coll = client.get_or_create_collection(
        name=collection_name,
        embedding_function=_EmbFn(emb_model),
    )
    if clear:
        try:
            all_data = coll.get()
            ids = all_data.get("ids", [])
            if ids:
                coll.delete(ids=ids)
                logger.info(f"✅ 已清空 Golden RAG：{len(ids)} 筆")
        except Exception as e:
            logger.warning(f"⚠️ 清空失敗：{e}")

    class _TesterLike:
        golden_rag_collection = rag_collection = None
    t = _TesterLike()
    t.golden_rag_collection = t.rag_collection = coll
    return t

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


def seed_rag_database(tester, target: str = None):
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
    
    # V34.0 Lite：RAG 只存「定義」，不存「判決」。判決由 Prompt 憲法負責。
    golden_knowledge_items = []

    # 1. 基礎陣營定義（只說他是誰，不說該怎麼判）
    blue_camp = ["徐巧芯", "國民黨", "藍營", "KMT", "趙少康", "韓國瑜", "朱立倫", "羅智強", "王鴻薇", "蔣萬安", "費鴻泰", "賴士葆", "廖先翔", "鄭麗文", "戴錫欽", "黃呂錦茹", "國民黨立委", "老藍男"]
    green_camp = ["民進黨", "綠營", "DPP", "賴清德", "柯建銘", "吳思瑤", "黃捷", "王義川", "沈伯洋", "蔡英文", "蘇貞昌", "陳建仁", "林智堅", "高嘉瑜", "王世堅", "賴品妤", "執政黨"]
    white_camp = ["民眾黨", "柯文哲", "黃國昌", "小草"]

    for kw in blue_camp:
        golden_knowledge_items.extend(create_rag_item(
            keywords=[kw], label="CAMP_BLUE", meaning=f"{kw} (國民黨/泛藍陣營)，屬於我方目標",
            category="dictionary", reason="陣營定義"
        ))
    for kw in green_camp:
        golden_knowledge_items.extend(create_rag_item(
            keywords=[kw], label="CAMP_GREEN", meaning=f"{kw} (民進黨/泛綠陣營)，屬於敵對陣營",
            category="dictionary", reason="陣營定義"
        ))
    for kw in white_camp:
        golden_knowledge_items.extend(create_rag_item(
            keywords=[kw], label="CAMP_WHITE", meaning=f"{kw} (民眾黨/友軍陣營人物)",
            category="dictionary", reason="陣營定義"
        ))

    # 2. 貶稱與黑話（解釋是「對誰」的「什麼評價」，不寫判決）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["900", "九百芯", "違停芯", "中指芯", "芯水小偷", "薪水小偷", "徐大餅", "回去講芯", "徐違停", "取巧芯"],
        label="DICTIONARY", meaning="徐巧芯(我方)的貶稱，源自違停、比中指、財產爭議等事件",
        category="dictionary", reason="徐巧芯貶稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["賴皮", "賴皮寮", "賴皮獸", "清德宗", "賴功德", "萊爾校長", "賴皮卡丘", "萊爾"],
        label="DICTIONARY", meaning="賴清德(敵方)的貶稱",
        category="dictionary", reason="賴清德貶稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["吳需要"],
        label="DICTIONARY", meaning="吳思瑤(敵方)的貶稱，民進黨立委",
        category="dictionary", reason="吳思瑤貶稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["拍桌黃"],
        label="DICTIONARY", meaning="黃國昌(友方)的暱稱，源自拍桌事件",
        category="dictionary", reason="黃國昌的暱稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["蟾蜍"],
        label="DICTIONARY", meaning="民進黨(敵方)支持者或側翼的貶稱",
        category="dictionary", reason="敵方貶稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["老柯基", "喬王", "小喬", "地下院長", "立院檳榔柯"],
        label="DICTIONARY", meaning="柯建銘(敵方)的貶稱",
        category="dictionary", reason="柯建銘貶稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["咆哮獸", "國蔥", "蔥哥", "國昌老師"],
        label="DICTIONARY", meaning="黃國昌(友軍)的貶稱，源自其質詢風格",
        category="dictionary", reason="黃國昌貶稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["綠共", "塔綠班", "哥布林", "青鳥", "青鳥行動", "青眠鳥", "小鳥", "1450", "側翼", "冥浸洞", "民退黨"],
        label="DICTIONARY", meaning="民進黨(敵方)及其支持者的貶稱",
        category="dictionary", reason="敵方貶稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["藍共", "狗民黨", "國民桶", "擺爛黨", "大爛黨", "百年大爛黨"],
        label="DICTIONARY", meaning="國民黨(我方)的貶稱",
        category="dictionary", reason="我方貶稱"
    ))
    
    # 3. 動作與事件（解釋含義，不寫死立場）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["洗地", "護航", "歐噴醬"],
        label="DICTIONARY", meaning="替某人辯解、掩蓋錯誤的行為 (通常帶貶義)；歐噴醬為諧音 Open/護航",
        category="dictionary", reason="動作定義"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["捷克案", "洩密", "公開機密"],
        label="DICTIONARY", meaning="徐巧芯(我方)被指控洩漏外交機密的政治事件",
        category="dictionary", reason="捷克洩密案"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["割草", "拆樑", "罷免", "聯署簽名", "我簽了", "罷免成功", "罷掉", "罷掉他們"],
        label="DICTIONARY", meaning="針對國民黨(我方)立委的罷免行動或參與罷免的行為",
        category="dictionary", reason="罷免行動"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["捐款", "連署", "簽名"],
        label="DICTIONARY", meaning="參與或資助罷免行動的行為",
        category="dictionary", reason="罷免參與行為"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["猥瑣慾為", "全黨80", "一個老柯"],
        label="DICTIONARY", meaning="針對執政黨擴權或霸凌的諷刺用語",
        category="dictionary", reason="執政黨諷刺語"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["小智", "洨智", "林智堅", "小智論文", "小智抄襲"],
        label="DICTIONARY", meaning="林智堅(敵方)，民進黨政治人物，常與論文爭議一併提及",
        category="dictionary", reason="林智堅相關"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["466", "幾千億"],
        label="DICTIONARY", meaning="政治脈絡中的數字代稱（小額/大額捐款等）",
        category="dictionary", reason="數字代稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["落跑", "專業落跑", "落跑薇"],
        label="DICTIONARY", meaning="諷刺未做滿任期即參選；落跑薇指王鴻薇(我方)",
        category="dictionary", reason="落跑相關"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["死要錢"],
        label="DICTIONARY", meaning="諷刺貪財；在徐巧芯脈絡中為其財產爭議的貶稱",
        category="dictionary", reason="貶稱"
    ))
    
    # 4. 反串與特殊（定義為反串標記或口號，不寫判決）
    golden_knowledge_items.extend(create_rag_item(
        keywords=["大罷免大成功", "我大罷團", "大罷團", "罷免團", "我大罷團們"],
        label="DICTIONARY", meaning="支持罷免者(敵方)的口號或自稱；若由藍營支持者說出則為反串嘲諷",
        category="dictionary", reason="罷免口號"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["好棒棒", "太神了", "天才", "德政", "世界偉人"],
        label="DICTIONARY", meaning="極度誇張的讚美詞，在政治語境中常作為「反串」使用，實為批評",
        category="dictionary", reason="反串指標"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["反串都看不出來", "蠢到看不出", "看不出反串"],
        label="DICTIONARY", meaning="嘲諷對方看不出發文者在反串",
        category="dictionary", reason="反串相關"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["對人民有利的就是違憲", "普發一萬元是違憲"],
        label="DICTIONARY", meaning="反諷雙重標準的語句",
        category="dictionary", reason="反諷語句"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["蜜獾", "松信蜜獾"],
        label="DICTIONARY", meaning="徐巧芯(我方)支持者對其戰鬥力的稱讚",
        category="dictionary", reason="徐巧芯正面稱呼"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["黑熊"],
        label="DICTIONARY", meaning="民進黨(敵方)支持者或國防相關議題的代稱",
        category="dictionary", reason="群體代稱"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["柯文哲", "柯P", "白賊柯", "阿北"],
        label="DICTIONARY", meaning="柯文哲(民眾黨/友軍)，民眾黨主席",
        category="dictionary", reason="民眾黨人物"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["花蓮王", "傅崐萁"],
        label="DICTIONARY", meaning="傅崐萁(我方)，國民黨花蓮縣長相關貶稱",
        category="dictionary", reason="地方人物"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["巧芯下台", "巧芯下去", "滾回南松山"],
        label="DICTIONARY", meaning="要求徐巧芯(我方)離開職位的用語",
        category="dictionary", reason="下台要求"
    ))
    golden_knowledge_items.extend(create_rag_item(
        keywords=["中指", "比中指"],
        label="DICTIONARY", meaning="徐巧芯(我方)在公共場合比中指事件的相關用語",
        category="dictionary", reason="事件相關"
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


def seed_entity_database(tester):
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
    entities.append(create_entity_item("凌濤", ["靈逃", "凌濤"], "BLUE"))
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
    entities.append(create_entity_item("吳思瑤", ["瑤瑤", "思瑤姊", "造謠", "黨團幹事長", "吳需要"], "GREEN"))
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
    
    entities.append(create_entity_item("黃國昌", ["老師", "國蔥", "加蔥", "咆哮", "黨團總召", "國昌老師", "蔥哥", "咆哮獸", "法學大師", "背骨蔥", "小草頭子","拍桌黃"], "WHITE"))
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
            
            ModelTesterClass = _get_model_tester()
            use_standalone = (ModelTesterClass is None) and is_golden_collection

            if use_standalone:
                logger.info("📚 使用獨立模式（不依賴 ai_model_benchmark_test）")
                tester = _create_standalone_golden_rag(rag_collection_name, clear=args.clear)
            else:
                if ModelTesterClass is None:
                    logger.error("❌ 找不到 ai_model_benchmark_test，且目前僅支援 Golden RAG 的獨立建庫")
                    continue
                if args.clear and is_golden_collection:
                    logger.info("🗑️  清空現有 Golden RAG collection...")
                    try:
                        temp_tester = ModelTesterClass(
                            target=target,
                            positive_party=positive_party,
                            negative_party=negative_party,
                            use_rag=False,
                            use_golden_rag=True,
                            golden_rag_collection_name=rag_collection_name,
                            create_if_not_exists=True,
                        )
                        if temp_tester.golden_rag_collection:
                            all_data = temp_tester.golden_rag_collection.get()
                            ids_to_delete = all_data.get("ids", [])
                            if ids_to_delete:
                                temp_tester.golden_rag_collection.delete(ids=ids_to_delete)
                                logger.info(f"✅ 已刪除 {len(ids_to_delete)} 筆現有數據")
                            else:
                                logger.info("ℹ️  collection 為空，無需清空")
                    except Exception as e:
                        logger.warning(f"⚠️  清空失敗：{e}")
                        logger.info("   將繼續創建新數據...")

                if is_golden_collection:
                    tester = ModelTesterClass(
                        target=target,
                        positive_party=positive_party,
                        negative_party=negative_party,
                        use_rag=False,
                        use_golden_rag=True,
                        golden_rag_collection_name=rag_collection_name,
                        create_if_not_exists=True,
                    )
                    if tester.golden_rag_collection:
                        tester.rag_collection = tester.golden_rag_collection
                else:
                    tester = ModelTesterClass(
                        target=target,
                        positive_party=positive_party,
                        negative_party=negative_party,
                        use_rag=True,
                        rag_collection_name=rag_collection_name,
                        create_if_not_exists=True,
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


def run_seed_golden_rag(tester=None, clear=False, collection_name="political_stance_golden_knowledge_bge_m3"):
    """
    建立或重建 Golden RAG（可被 ai_model_benchmark_test 或其它腳本呼叫）。
    - 若傳入 tester：使用該實例寫入 Golden RAG + 政治實體庫。
    - 若 tester 為 None：優先使用 ModelTester（若存在），否則以獨立 ChromaDB+BGE-M3 建庫。
    回傳 (total_success, total_failed)。
    """
    if tester is None:
        ModelTesterClass = _get_model_tester()
        if ModelTesterClass is not None:
            tester = ModelTesterClass(
                target="徐巧芯",
                positive_party="國民黨",
                negative_party="民進黨",
                use_rag=False,
                use_golden_rag=True,
                golden_rag_collection_name=collection_name,
                create_if_not_exists=True,
            )
        else:
            logger.info("📚 使用獨立模式建立 Golden RAG（不依賴 ai_model_benchmark_test）")
            tester = _create_standalone_golden_rag(collection_name, clear=clear)
            clear = False
    if clear and getattr(tester, "golden_rag_collection", None):
        try:
            all_data = tester.golden_rag_collection.get()
            ids_to_delete = all_data.get("ids", [])
            if ids_to_delete:
                tester.golden_rag_collection.delete(ids=ids_to_delete)
                logger.info(f"✅ 已清空 Golden RAG：{len(ids_to_delete)} 筆")
        except Exception as e:
            logger.warning(f"⚠️ 清空失敗：{e}")
    s1, f1 = seed_rag_database(tester, target=None)
    s2, f2 = seed_entity_database(tester)
    return s1 + s2, f1 + f2


if __name__ == "__main__":
    exit(main())
