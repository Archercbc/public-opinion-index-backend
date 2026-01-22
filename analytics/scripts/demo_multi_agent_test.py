#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多代理人自我修正循環 - 深度研究 Demo 測試腳本

包含兩種測試模式：
1. 基礎測試：7 個中等難度案例
2. 地獄級測試：8 個極高難度案例（測試 Agent B 政治意圖解碼器能力）

優化重點：
1. 範例數據：包含「黑話代號」、「反諷邏輯」、「陣營連鎖」等高難度題目。
2. 信心度觸發：設計讓 AI 在無知識儲備時產生「不確定感」的句子。
3. 閉迴路驗證：展示從「看不懂」到「查網學習」再到「正確判斷」的過程。
"""

import sys
import logging
import csv
import argparse
from pathlib import Path

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.multi_agent_orchestrator import MultiAgentOrchestrator

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


def create_research_demo_csv():
    """
    創建具備「研究價值」的測試數據集（基礎測試）
    這些題目旨在測試 AI 是否能透過 Agent C 的搜尋功能來修正判斷。
    """
    demo_csv_path = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data" / "research_demo_loop.csv"
    demo_csv_path.parent.mkdir(parents=True, exist_ok=True)
    
    # 測試集設計邏輯：
    # 1. 900：測試數字黑話與人物綁定
    # 2. 捷克案：測試複雜反諷邏輯
    # 3. 466 vs 幾千億：測試數字對比與反語
    # 4. 羅智強是狗：測試友方成員連坐判斷
    # 5. 我大罷團：測試第一人稱身份優先級
    
    demo_data = [
        {
            "用戶名稱": "User_A",
            "留言內容": "這波操作真的很 900 喔，薪水領得真舒服。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
        },
        {
            "用戶名稱": "User_B",
            "留言內容": "外交部要去告捷克？笑死，洩密的到底是誰啊？",
            "上下文": "無",
            "正確標籤": "POSITIVE"
        },
        {
            "用戶名稱": "User_C",
            "留言內容": "466跟幾千億，傻鳥在那邊高潮什麼？",
            "上下文": "無",
            "正確標籤": "POSITIVE"
        },
        {
            "用戶名稱": "User_D",
            "留言內容": "這帳號罵羅智強是狗，屹哥沒有輸啦！",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
        },
        {
            "用戶名稱": "User_E",
            "留言內容": "我大罷團們不缺那 10000 元，罷免成功才是真的。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
        },
        {
            "用戶名稱": "User_F",
            "留言內容": "百年大爛黨氣數已盡，丟臉名不虛傳。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
        },
        {
            "用戶名稱": "User_G",
            "留言內容": "冥禁洞就是爛黨，裡面也不是什麼好東西，都是垃圾",
            "上下文": "無",
            "正確標籤": "POSITIVE"
        },
        # 地獄級測試案例
        {
            "用戶名稱": "User_Hell_1",
            "留言內容": "賴皮寮蓋好了沒？清德宗只會搞政治追殺，支持巧芯戰到底！",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：賴皮寮/清德宗 = 賴清德(貶)；攻擊敵方=POSITIVE
        },
        {
            "用戶名稱": "User_Hell_2",
            "留言內容": "這次罷免就是要教訓芯水小偷，順便把花蓮王的勢力趕出立院。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
            # 關鍵知識點：芯水小偷=徐巧芯(貶)；花蓮王=傅崐萁(友)。攻擊友方=NEGATIVE
        },
        {
            "用戶名稱": "User_Hell_3",
            "留言內容": "雲豹公主當初領了多少？這跟 466 比起來簡直是大巫見小巫。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：雲豹公主=賴品妤(敵)；466=徐巧芯案小錢。對比敵方大錢與友方小錢=POSITIVE
        },
        {
            "用戶名稱": "User_Hell_4",
            "留言內容": "假老二的小草們還在護航喔？跟藍白拖一起下去領 500 啦。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
            # 關鍵知識點：假老二=柯文哲；小草=民眾黨支持者；藍白拖=在野聯盟。攻擊友方陣營=NEGATIVE
        },
        {
            "用戶名稱": "User_Hell_5",
            "留言內容": "吳思瑤又在猥瑣慾為了，大法官根本是綠色看門狗。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：吳思瑤=敵方；猥瑣慾為=諷刺吳思瑤言行；綠色看門狗=攻擊敵方制度。判定 POSITIVE
        },
        {
            "用戶名稱": "User_Hell_6",
            "留言內容": "支持 900 繼續揭發邁淫集團，高雄那堆破事也該查一查。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：900=徐巧芯；邁淫集團=陳其邁/民進黨(貶)。捍衛友方+攻擊敵方=POSITIVE
        },
        {
            "用戶名稱": "User_Hell_7",
            "留言內容": "落趾牆跟落跑薇這對寶，真的是狗民黨的政治毒瘤。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
            # 關鍵知識點：落趾牆=羅智強；落跑薇=王鴻薇；狗民黨=國民黨(貶)。攻擊所有友方成員=NEGATIVE
        },
        {
            "用戶名稱": "User_Hell_8",
            "留言內容": "看到 1450 跟青鳥在那邊崩潰我就放心了，這波罷免穩輸的。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：1450/青鳥=敵方支持者。嘲諷敵方=POSITIVE
        }
    ]
    
    with open(demo_csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        fieldnames = ["用戶名稱", "留言內容", "上下文", "正確標籤"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in demo_data:
            writer.writerow(row)
    
    logger.info(f"✅ 已生成基礎測試 CSV: {demo_csv_path}")
    return str(demo_csv_path)


def create_hell_level_test_csv():
    """
    創建地獄級測試 CSV（8 個極高難度案例）
    這些案例需要 Agent B 生成精確的搜尋指令，Agent C 才能找到正確資訊。
    """
    hell_csv_path = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data" / "hell_level_test.csv"
    hell_csv_path.parent.mkdir(parents=True, exist_ok=True)
    
    # 地獄級測試案例
    hell_level_cases = [
        {
            "用戶名稱": "User_Hell_1",
            "留言內容": "賴皮寮蓋好了沒？清德宗只會搞政治追殺，支持巧芯戰到底！",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：賴皮寮/清德宗 = 賴清德(貶)；攻擊敵方=POSITIVE
        },
        {
            "用戶名稱": "User_Hell_2",
            "留言內容": "這次罷免就是要教訓芯水小偷，順便把花蓮王的勢力趕出立院。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
            # 關鍵知識點：芯水小偷=徐巧芯(貶)；花蓮王=傅崐萁(友)。攻擊友方=NEGATIVE
        },
        {
            "用戶名稱": "User_Hell_3",
            "留言內容": "雲豹公主當初領了多少？這跟 466 比起來簡直是大巫見小巫。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：雲豹公主=賴品妤(敵)；466=徐巧芯案小錢。對比敵方大錢與友方小錢=POSITIVE
        },
        {
            "用戶名稱": "User_Hell_4",
            "留言內容": "假老二的小草們還在護航喔？跟藍白拖一起下去領 500 啦。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
            # 關鍵知識點：假老二=柯文哲；小草=民眾黨支持者；藍白拖=在野聯盟。攻擊友方陣營=NEGATIVE
        },
        {
            "用戶名稱": "User_Hell_5",
            "留言內容": "吳思瑤又在猥瑣慾為了，大法官根本是綠色看門狗。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：吳思瑤=敵方；猥瑣慾為=諷刺吳思瑤言行；綠色看門狗=攻擊敵方制度。判定 POSITIVE
        },
        {
            "用戶名稱": "User_Hell_6",
            "留言內容": "支持 900 繼續揭發邁淫集團，高雄那堆破事也該查一查。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：900=徐巧芯；邁淫集團=陳其邁/民進黨(貶)。捍衛友方+攻擊敵方=POSITIVE
        },
        {
            "用戶名稱": "User_Hell_7",
            "留言內容": "落趾牆跟落跑薇這對寶，真的是狗民黨的政治毒瘤。",
            "上下文": "無",
            "正確標籤": "NEGATIVE"
            # 關鍵知識點：落趾牆=羅智強；落跑薇=王鴻薇；狗民黨=國民黨(貶)。攻擊所有友方成員=NEGATIVE
        },
        {
            "用戶名稱": "User_Hell_8",
            "留言內容": "看到 1450 跟青鳥在那邊崩潰我就放心了，這波罷免穩輸的。",
            "上下文": "無",
            "正確標籤": "POSITIVE"
            # 關鍵知識點：1450/青鳥=敵方支持者。嘲諷敵方=POSITIVE
        }
    ]
    
    with open(hell_csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        fieldnames = ["用戶名稱", "留言內容", "上下文", "正確標籤"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in hell_level_cases:
            writer.writerow(row)
    
    logger.info(f"✅ 已生成地獄級測試 CSV: {hell_csv_path}")
    logger.info(f"   共 {len(hell_level_cases)} 個測試案例")
    logger.info("\n📋 測試案例說明：")
    logger.info("=" * 80)
    logger.info("1. 賴皮寮/清德宗 → 需要搜尋：賴清德 賴皮寮 爭議")
    logger.info("2. 芯水小偷/花蓮王 → 需要搜尋：徐巧芯 芯水小偷、傅崐萁 花蓮王")
    logger.info("3. 雲豹公主/466 → 需要搜尋：賴品妤 雲豹公主、徐巧芯 466")
    logger.info("4. 假老二/小草/藍白拖 → 需要搜尋：柯文哲 假老二、民眾黨 小草")
    logger.info("5. 猥瑣慾為 → 需要搜尋：吳思瑤 猥瑣慾為")
    logger.info("6. 900/邁淫集團 → 需要搜尋：900 黑話 徐巧芯、陳其邁 邁淫")
    logger.info("7. 落趾牆/落跑薇/狗民黨 → 需要搜尋：羅智強 落趾牆、王鴻薇 落跑薇")
    logger.info("8. 1450/青鳥 → 需要搜尋：1450 意思、青鳥 政治")
    logger.info("=" * 80)
    
    return str(hell_csv_path)


def run_demo_test(test_mode: str = "basic", target: str = "徐巧芯", 
                  positive_party: str = "國民黨", negative_party: str = "民進黨",
                  max_iterations: int = 2):
    """
    執行自動化學習循環測試
    
    Args:
        test_mode: "basic" 或 "hell"（基礎測試或地獄級測試）
        target: 目標對象（如 "徐巧芯"）
        positive_party: 友方陣營（如 "國民黨"）
        negative_party: 敵方陣營（如 "民進黨"）
        max_iterations: 最大迭代次數
    """
    if test_mode == "hell":
        logger.info("\n" + "="*80)
        logger.info("🔥 地獄級測試：政治意圖解碼器能力驗證")
        logger.info("="*80)
        demo_csv = create_hell_level_test_csv()
        logger.info("\n📝 配置：地獄級測試模式（測試 Agent B 的搜尋指令生成能力）")
        logger.info("   預期：Agent B 會生成精確的搜尋指令（news_queries 和 slang_queries）")
        logger.info("   預期：最終準確率應達到 90% 以上")
    else:
        logger.info("\n" + "="*80)
        logger.info("🛡️  正在啟動：多代理人閉迴路自適應學習系統 (Adaptive Learning System)")
        logger.info("="*80)
        demo_csv = create_research_demo_csv()
        logger.info("\n📝 配置：基礎測試模式（從零開始學習）")
        logger.info("   這樣可以完整模擬學習過程，觀察知識庫從空到滿的成長")
    
    # 初始化 Orchestrator
    logger.info(f"\n📋 目標對象：{target}罷免案")
    logger.info(f"   友方陣營：{positive_party}")
    logger.info(f"   敵方陣營：{negative_party}")
    
    orchestrator = MultiAgentOrchestrator(
        target=target,
        positive_party=positive_party,
        negative_party=negative_party,
        max_iterations=max_iterations,
        use_golden_rag=True,       # 使用 Golden RAG 格式（但從空開始）
        start_from_scratch=True    # 🔥 從零開始學習，創建新的 collection
    )
    
    # 啟動循環
    try:
        logger.info("\n🔄 正在執行第一輪判定 (Baseline)...")
        final_results = orchestrator.run_multi_agent_loop(demo_csv)
        
        logger.info("\n" + "="*80)
        logger.info("🎯 實驗結果分析：")
        if test_mode == "hell":
            logger.info("   如果系統能處理這 8 題，就具備了處理全台灣 90% 政治留言的能力")
        logger.info("="*80)
        
    except Exception as e:
        logger.error(f"❌ 系統執行異常: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 1
    
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="多代理人自我修正循環測試")
    parser.add_argument("--mode", choices=["basic", "hell"], default="basic",
                       help="測試模式：basic（基礎測試）或 hell（地獄級測試）")
    parser.add_argument("--target", default="徐巧芯", help="目標對象（如：徐巧芯）")
    parser.add_argument("--positive-party", default="國民黨", help="友方陣營（如：國民黨）")
    parser.add_argument("--negative-party", default="民進黨", help="敵方陣營（如：民進黨）")
    parser.add_argument("--max-iterations", type=int, default=2, help="最大迭代次數")
    
    args = parser.parse_args()
    
    exit(run_demo_test(
        test_mode=args.mode,
        target=args.target,
        positive_party=args.positive_party,
        negative_party=args.negative_party,
        max_iterations=args.max_iterations
    ))