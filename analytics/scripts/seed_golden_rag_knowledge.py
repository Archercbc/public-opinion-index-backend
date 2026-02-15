#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RAG 黃金知識庫建置腳本 - v10.2 身分與黑話分離版

核心邏輯：
1. 【身分定義】：純粹的人名與職稱 (中性) -> 讓 AI 知道「他是誰」
2. 【黑話評價】：綽號、貶稱、事件 (帶立場) -> 讓 AI 知道「這句話是褒是貶」

涵蓋範圍：國民黨 726/823 罷免行動重點名單、各黨領袖、政治術語
用法：python seed_golden_rag_knowledge.py --clear
"""

import sys
import uuid
import logging
import argparse
from pathlib import Path
import chromadb

# ================= 1. 環境設定 =================

_SCRIPT_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _SCRIPT_DIR.parent.parent
_REPO_ROOT = _BACKEND_DIR.parent

for _p in (_SCRIPT_DIR, _REPO_ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger(__name__)

RAG_PATH = _BACKEND_DIR / "rag_memory"
GOLDEN_PATH = RAG_PATH / "political_stance_golden_knowledge_bge_m3"
COLLECTION_NAME = "political_stance_golden_knowledge_bge_m3"

KMT = "國民黨"
DPP = "民進黨"
TPP = "民眾黨"

# ================= 2. 資料來源 (分為兩大區塊) =================

# -------------------------------------------------------------
# 【區塊 A：身分定義 (IDENTITY)】
# 用途：建立實體檔案，內容必須是「中性」的職稱、選區或本名
# 格式：([關鍵字], "標準名", 陣營, "【身分】說明")
# -------------------------------------------------------------
IDENTITY_DATA = [
    # 國民黨 - 罷免高風險名單 (726/823 重點)
    (["徐巧芯"], "徐巧芯", KMT, "【身分】國民黨立委，台北市松山信義區，戰鬥藍成員"),
    (["葉元之"], "葉元之", KMT, "【身分】國民黨立委，新北市板橋區"),
    (["羅廷瑋"], "羅廷瑋", KMT, "【身分】國民黨立委，台中市第六選區 (中西東南區)"),
    (["廖偉翔"], "廖偉翔", KMT, "【身分】國民黨立委，台中市西屯南屯區"),
    (["涂權吉"], "涂權吉", KMT, "【身分】國民黨立委，桃園市楊梅選區"),
    (["丁學忠"], "丁學忠", KMT, "【身分】國民黨立委，雲林縣海線選區"),
    (["魯明哲"], "魯明哲", KMT, "【身分】國民黨立委，桃園市中壢選區"),
    (["王鴻薇"], "王鴻薇", KMT, "【身分】國民黨立委，台北市北松山區"),
    (["凌濤"], "凌濤", KMT, "【身分】國民黨智庫副執行長，桃園市議員"),

    # 國民黨 - 核心與其他立委
    (["韓國瑜", "韓院長"], "韓國瑜", KMT, "【身分】中華民國立法院長"),
    (["傅崐萁", "傅總召"], "傅崐萁", KMT, "【身分】國民黨立法院黨團總召，花蓮縣立委"),
    (["朱立倫", "朱主席"], "朱立倫", KMT, "【身分】國民黨黨主席"),
    (["趙少康"], "趙少康", KMT, "【身分】中廣前董事長，戰鬥藍發起人"),
    (["江啟臣", "立法院副院長"], "江啟臣", KMT, "【身分】中華民國立法院副院長，台中市立委"),
    (["謝龍介"], "謝龍介", KMT, "【身分】國民黨不分區立委"),
    (["顏寬恒"], "顏寬恒", KMT, "【身分】國民黨立委，台中市沙鹿/大烏龍區"),
    (["馬文君"], "馬文君", KMT, "【身分】國民黨立委，南投縣選區"),
    (["陳玉珍"], "陳玉珍", KMT, "【身分】國民黨立委，金門縣選區"),
    (["謝衣鳳"], "謝衣鳳", KMT, "【身分】國民黨立委，彰化縣選區，國民黨副秘書長"),
    (["賴士葆"], "賴士葆", KMT, "【身分】國民黨立委，台北市文山區"),
    (["洪孟楷"], "洪孟楷", KMT, "【身分】國民黨立委，新北市淡水區"),
    (["馬英九", "馬前總統"], "馬英九", KMT, "【身分】中華民國前總統"),
    (["國民黨", "KMT", "藍營", "在野黨"], "國民黨", KMT, "【身分】政黨組織，泛藍陣營"),

    # 民進黨 - 核心領袖
    (["賴清德", "賴總統"], "賴清德", DPP, "【身分】中華民國總統，民進黨主席"),
    (["柯建銘", "總召"], "柯建銘", DPP, "【身分】民進黨立法院黨團總召"),
    (["吳思瑤", "幹事長"], "吳思瑤", DPP, "【身分】民進黨立法院黨團幹事長，台北市士林北投立委"),
    (["沈伯洋"], "沈伯洋", DPP, "【身分】民進黨不分區立委，臺北大學犯罪學研究所副教授"),
    (["黃捷"], "黃捷", DPP, "【身分】民進黨立委，高雄市第六選區"),
    (["王義川"], "王義川", DPP, "【身分】民進黨政策會執行長"),
    (["林智堅"], "林智堅", DPP, "【身分】前新竹市長"),
    (["蔡英文", "蔡前總統"], "蔡英文", DPP, "【身分】中華民國前總統"),
    (["蘇貞昌"], "蘇貞昌", DPP, "【身分】前行政院長"),
    (["民進黨", "DPP", "綠營", "執政黨"], "民進黨", DPP, "【身分】政黨組織，泛綠陣營"),
    
    # 民眾黨 - 核心領袖
    (["柯文哲", "柯主席"], "柯文哲", TPP, "【身分】民眾黨主席，前台北市長"),
    (["黃國昌"], "黃國昌", TPP, "【身分】民眾黨立法院黨團總召"),
    (["黃珊珊"], "黃珊珊", TPP, "【身分】民眾黨立委，前台北市副市長"),
    (["高虹安", "新竹市長"], "高虹安", TPP, "【身分】新竹市長 (停職中)"),
    (["陳智菡"], "陳智菡", TPP, "【身分】民眾黨立法院黨團主任"),
    (["館長", "陳之漢"], "館長(友軍)", TPP, "【身分】網紅，成吉思汗健身俱樂部創辦人"),
    (["民眾黨", "TPP", "白營"], "民眾黨", TPP, "【身分】政黨組織，泛白陣營"),
]

# -------------------------------------------------------------
# 【區塊 B：黑話與評價 (SLANG & SENTIMENT)】
# 用途：建立「語意連結」，內容是「褒/貶/戲稱」或「特定事件」
# 格式：([關鍵字], "對象", 陣營, "【性質】含義與語氣")
# -------------------------------------------------------------
SLANG_DATA = [
    # 國民黨被罷免名單 - 攻擊與爭議點
    (["900", "九百芯", "違停芯", "徐違停"], "徐巧芯", KMT, "【貶稱】源自違停紅線施壓員警與罰單900元爭議"),
    (["芯水小偷", "薪水小偷", "回去講芯", "取巧芯"], "徐巧芯", KMT, "【貶稱】諷刺其缺席委員會、不務正業"),
    (["中指芯", "比中指"], "徐巧芯", KMT, "【貶稱】指其在立法院衝突中比中指的行為"),
    (["洩密", "捷克案", "公開機密"], "徐巧芯", KMT, "【事件】被指控洩漏外交部機密文件，罷免理由之一"),
    (["松信蜜獾", "蜜獾", "巧芯", "美鳳", "早餐店女孩"], "徐巧芯", KMT, "【褒稱/暱稱】支持者讚賞其出身平凡且戰鬥力強、死咬不放"),
    
    (["原汁", "板橋原汁", "板橋葉師傅"], "葉元之", KMT, "【暱稱/雙關】名字諧音，中性或帶有戲謔意味"),
    (["髮際線", "通告咖", "通告藝人", "還有點餓"], "葉元之", KMT, "【貶稱】諷刺其頻繁上節目疏於問政，或外型特徵"),
    
    (["棄權瑋", "鞠躬瑋", "軟腳蝦", "小羅", "台大醫關說"], "羅廷瑋", KMT, "【貶稱】諷刺其在表決時投棄權票又道歉，立場搖擺"),
    (["乾媽"], "羅廷瑋", KMT, "【貶稱】影射其依靠盧秀燕的政治關係"),
    
    (["違建翔", "翔翔", "台中F4", "廖家"], "廖偉翔", KMT, "【貶稱】涉及家族違建爭議"),
    (["涂草", "阿吉"], "涂權吉", KMT, "【貶稱/暱稱】諷刺其言行或臨時提案爭議"),
    (["海線丁", "雲林丁"], "丁學忠", KMT, "【標籤】強調其地方派系背景"),
    (["魯蛋", "中壢魯"], "魯明哲", KMT, "【暱稱】名字諧音"),
    
    (["落跑薇", "專業落跑"], "王鴻薇", KMT, "【貶稱】諷刺其剛選上議員即參選立委"),
    (["潑漆薇", "練武功"], "王鴻薇", KMT, "【貶稱】指其攻擊性強，或過去衝突事件"),
    (["靈逃", "凌濤"], "凌濤", KMT, "【貶稱】名字諧音，諷刺其言論"),

    # 國民黨核心 - 黑話
    (["韓總", "辣個男人"], "韓國瑜", KMT, "【褒稱】支持者對其的熱情尊稱"),
    (["總機", "遲刻魔", "韓導", "草包"], "韓國瑜", KMT, "【貶稱】諷刺其轉接問題、遲到或能力不足"),
    (["花蓮王", "傅皇", "崑萁"], "傅崐萁", KMT, "【貶稱】諷刺其在花蓮如封建領主般的長期執政"),
    (["病毒", "兩鏟", "傅兩鏟", "炒股王"], "傅崐萁", KMT, "【貶稱】源自過去徐巧芯稱其為病毒，或作秀爭議"),
    (["精算師", "邊緣倫", "豬立倫", "換柱", "保護費"], "朱立倫", KMT, "【貶稱】諷刺其政治算計多、黨內被邊緣化"),
    (["少康", "戰鬥藍", "金童"], "趙少康", KMT, "【稱號】政治金童為早期稱號，戰鬥藍為其派系"),
    (["消波塊", "中二小王子", "土地公"], "顏寬恒", KMT, "【黑話】消波塊暗示海線勢力處理事情的方式"),
    (["潛艦", "洩密君", "埔里馬", "木馬"], "馬文君", KMT, "【貶稱】指控其阻擋國防預算與洩密"),
    (["夾手珍", "戰地坦克", "金門珍", "斷牙珍"], "陳玉珍", KMT, "【貶稱/褒稱】諷刺其作秀(夾手)或讚賞其戰鬥力(坦克)"),
    (["藍共", "狗民黨", "擺爛黨", "百年大爛黨", "國民桶"], "國民黨", KMT, "【貶稱】敵對陣營對國民黨的攻擊性稱呼"),
    
    # 民進黨 - 黑話
    (["清德宗", "賴皇", "賴神"], "賴清德", DPP, "【貶稱】諷刺其獨斷獨行或造神"),
    (["賴皮", "賴皮寮", "賴皮獸", "萊爾", "萊爾校長"], "賴清德", DPP, "【貶稱】攻擊其萬里老家違建不拆"),
    (["台獨金孫", "賴半天"], "賴清德", DPP, "【標籤】早期獨派標籤或颱風假決策爭議"),
    (["喬王", "萬年總召", "地下院長", "老柯基", "立院檳榔柯"], "柯建銘", DPP, "【貶稱】諷刺其密室協商與長期把持權力"),
    (["吳需要", "造謠", "吳造謠"], "吳思瑤", DPP, "【貶稱】諧音攻擊其發言內容"),
    (["黑熊", "黑熊部隊", "Puma"], "沈伯洋", DPP, "【標籤】敵方用來諷刺抗中保台立場或其支持者"),
    (["翻白眼", "捷特", "青捷"], "黃捷", DPP, "【貶稱/暱稱】源自翻白眼事件"),
    (["王三千", "憨川", "氣炸王"], "王義川", DPP, "【貶稱】諷刺其言論或行事風格"),
    (["小智", "洨智", "抄襲堅"], "林智堅", DPP, "【貶稱】攻擊其論文抄襲案"),
    (["綠共", "塔綠班", "哥布林", "冥浸洞", "民退黨", "蟾蜍"], "民進黨", DPP, "【貶稱】攻擊民進黨及其支持者如狂熱份子"),

    # 民眾黨 - 黑話
    (["阿北", "柯P", "師父"], "柯文哲", TPP, "【暱稱】支持者對其的尊稱"),
    (["文哲大A", "土城找安", "假老二", "柯老三", "白賊柯"], "柯文哲", TPP, "【貶稱】諷刺涉黑、入獄(土城)、民調失準"),
    (["國昌老師", "蔥哥"], "黃國昌", TPP, "【暱稱】支持者推崇其法學與揭弊"),
    (["咆哮獸", "國蔥", "背骨蔥", "加蔥", "拍桌黃"], "黃國昌", TPP, "【貶稱】諷刺其情緒化質詢與立場變更"),
    (["小草", "白營"], "民眾黨", TPP, "【代稱】年輕支持者自稱"),
    (["邪教", "小草頭子", "洨草"], "民眾黨", TPP, "【貶稱】諷刺該黨支持結構"),

    # 通用政治術語與罷免行動
    (["洗地", "護航", "歐噴醬"], "護航行為", "", "【動作】替政治人物辯解、掩蓋錯誤"),
    (["反串", "好棒棒", "太神了", "天才", "德政", "世界偉人"], "反諷", "", "【語氣】表面稱讚，實際諷刺，需結合上下文判讀"),
    (["死要錢"], "貪財", KMT, "【攻擊】通常用於攻擊徐巧芯或其他涉及金錢爭議的立委"),
    (["割草", "拆樑", "罷免", "連署", "我簽了", "罷掉"], "罷免行動", DPP, "【行動】針對國民黨立委(草/樑)的罷免連署"),
    (["大罷免大成功", "我大罷團", "大罷團"], "罷免口號", DPP, "【口號】罷免支持者的自稱；若藍營說出則為反串"),
    (["猥瑣慾為", "全黨80", "一個老柯"], "反擴權口號", DPP, "【口號】諷刺藍白陣營擴權或霸凌"),
    (["青鳥", "青鳥行動"], "反擴權運動", DPP, "【行動】民進黨/反藍白陣營發起的群眾運動"),
]

# ================= 3. 核心功能 =================

def _get_embedding_function():
    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError:
        logger.error("❌ 缺少套件: pip install sentence-transformers torch")
        sys.exit(1)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    logger.info(f"🔌 載入模型中 (Device: {device})...")
    
    model = SentenceTransformer("BAAI/bge-m3", device=device)

    class _EmbFn:
        def __init__(self, m):
            self.model = m
            self._model_name = "BAAI/bge-m3"
        
        def __call__(self, input):
            if isinstance(input, str): input = [input]
            emb = self.model.encode(input, normalize_embeddings=True, show_progress_bar=False)
            return emb.tolist() if hasattr(emb, "tolist") else emb

        def embed_query(self, input): return self.__call__(input)
        def embed_documents(self, input): return self.__call__(input)
        def name(self): return self._model_name

    return _EmbFn(model)

def _prepare_data():
    """合併身分與黑話資料，轉換為 RAG Document"""
    documents = []
    metadatas = []
    ids = []

    # 合併兩個列表進行處理
    ALL_DATA = IDENTITY_DATA + SLANG_DATA

    for keywords, subject, camp, description in ALL_DATA:
        for kw in keywords:
            # Document 格式：【字典】關鍵字 -> 對象 (陣營) [說明]
            doc_text = f"【字典】{kw} -> {subject} ({camp}) [{description}]"
            
            # 判斷是身分還是黑話 (透過 description 內容)
            entry_type = "IDENTITY" if "【身分】" in description else "SLANG"

            documents.append(doc_text)
            metadatas.append({
                "keyword": kw,
                "value": f"{subject} ({camp})",
                "description": description,
                "camp": camp,
                "type": entry_type,
                "standard_name": subject
            })
            ids.append(str(uuid.uuid4()))

    return documents, metadatas, ids

def seed_database(collection_name, clear=False):
    emb_fn = _get_embedding_function()
    GOLDEN_PATH.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(GOLDEN_PATH))
    
    try:
        collection = client.get_or_create_collection(name=collection_name, embedding_function=emb_fn)
    except:
        client.delete_collection(collection_name)
        collection = client.create_collection(name=collection_name, embedding_function=emb_fn)

    if clear:
        try:
            ids = collection.get().get("ids", [])
            if ids:
                collection.delete(ids=ids)
                logger.info(f"🗑️  已清空 Collection: {len(ids)} 筆資料")
        except: pass

    docs, metas, ids = _prepare_data()
    
    if docs:
        batch_size = 200
        for i in range(0, len(docs), batch_size):
            end = min(i + batch_size, len(docs))
            collection.add(documents=docs[i:end], metadatas=metas[i:end], ids=ids[i:end])
            logger.info(f"   ✍️  寫入進度: {end}/{len(docs)}")
            
    return len(docs), client, emb_fn


def run_seed_golden_rag(tester=None, clear=False, collection_name=None):
    """供 ai_model_benchmark_test 呼叫。回傳 (total_success, total_failed)。"""
    cname = collection_name or COLLECTION_NAME
    try:
        count, _, _ = seed_database(cname, clear=clear)
        return count, 0
    except Exception as e:
        logger.warning("run_seed_golden_rag 失敗: %s", e)
        return 0, 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clear", action="store_true", help="清空重建")
    args = parser.parse_args()

    logger.info("🚀 開始執行 RAG 黃金知識庫建置 (v10.2 身分與黑話分離版)...")
    
    try:
        count, client, emb_fn = seed_database(COLLECTION_NAME, clear=args.clear)
        logger.info(f"✅ 建置完成！共 {count} 筆資料。")
        
        # 測試：查詢本名 vs 黑話
        logger.info("\n🔎 測試 1: '徐巧芯' (應為身分)")
        coll = client.get_collection(name=COLLECTION_NAME, embedding_function=emb_fn)
        res1 = coll.query(query_texts=["徐巧芯"], n_results=1)
        if res1['documents']: logger.info(f"   結果: {res1['documents'][0][0]}")

        logger.info("\n🔎 測試 2: '900' (應為貶稱)")
        res2 = coll.query(query_texts=["900"], n_results=1)
        if res2['documents']: logger.info(f"   結果: {res2['documents'][0][0]}")

    except Exception as e:
        logger.error(f"❌ 錯誤: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 1

    return 0

if __name__ == "__main__":
    sys.exit(main())