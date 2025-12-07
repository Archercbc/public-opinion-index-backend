# -*- coding: utf-8 -*-
"""
立委事件標記點配置

此文件定義共同事件和立委專屬事件，用於分析事件前後的支持度變化。
"""

# 共同事件（所有立委都會看到）
COMMON_EVENTS = [
    # 普發一萬元現金事件（維持不變）
    {
        "date": "2025-07-11",
        "title": "立法院三讀通過普發一萬",
        "description": "立法院於 7 月 11 日三讀通過全民普發一萬元現金。",
        "type": "legislation_passed",
    },
    {
        "date": "2025-08-01",
        "title": "總統公告普發現金",
        "description": "總統賴清德於 8 月 1 日正式公告確認普發一萬元現金。",
        "type": "policy_announcement",
    },
    {
        "date": "2025-08-29",
        "title": "普發將於公布後 1 個月內啟動",
        "description": "立法院三讀通過修正案，確定普發將於公布後 1 個月內啟動，7 個月內發放完畢，民眾最快 10 月可領取。",
        "type": "budget_approval",
    },
    {
        "date": "2025-09-06",
        "title": "普發現金外籍永居人士也可領取",
        "description": "行政院長卓榮泰表示普發現金一萬元將比照過去發放模式，外籍永居人士也可領取，預算增加約 10 億元。",
        "type": "policy_detail",
    },
    {
        "date": "2025-10-01",
        "title": "普發一萬元啟動",
        "description": "普發現金正式發放，民眾可領取一萬元現金。",
        "type": "implementation",
    },
    # 罷免與遊行事件（原有與新增）
    {
        "date": "2025-07-05",
        "title": "雙北機車大掃街",
        "description": "首波雙北機車大掃街登場，民眾以機車隊方式展開街頭活動。",
        "type": "protest",
    },
    {
        "date": "2025-07-25",
        "title": "凱道路權反罷免",
        "description": "國民黨成功搶下 7 月 25 日凱道的路權，舉行大型集會反罷免。",
        "type": "protest",
    },
    {
        "date": "2025-07-26",
        "title": "第一波罷免案投票日（24案）",
        "description": "第一波 24 案立委罷免案進行投開票，全數不通過。",
        "type": "recall_voting",
    },
    {
        "date": "2025-08-23",
        "title": "第二波罷免案投票日（7案）",
        "description": "第二波 7 案立委罷免案進行投開票，全數不通過。",
        "type": "recall_voting",
    }
]

# 立委專屬事件
LEGISLATOR_EVENTS = {
    # ----------------------------------------------------
    # 第一波罷免案（7月26日投票）：共 24 案
    # ----------------------------------------------------
    
    # 臺北市 (5人)
    "王鴻薇": [
        {"date": "2025-06-20", "title": "王鴻薇罷免案成案", "description": "中選會審定通過王鴻薇罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "王鴻薇罷免案投票日", "description": "王鴻薇立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "李彥秀": [
        {"date": "2025-06-20", "title": "李彥秀罷免案成案", "description": "中選會審定通過李彥秀罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "李彥秀罷免案投票日", "description": "李彥秀立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "羅智強": [
        {"date": "2025-06-20", "title": "羅智強罷免案成案", "description": "中選會審定通過羅智強罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "羅智強罷免案投票日", "description": "羅智強立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "徐巧芯": [
        {"date": "2025-06-20", "title": "徐巧芯罷免案成案", "description": "中選會審定通過徐巧芯罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "徐巧芯罷免案投票日", "description": "徐巧芯立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "賴士葆": [
        {"date": "2025-06-20", "title": "賴士葆罷免案成案", "description": "中選會審定通過賴士葆罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "賴士葆罷免案投票日", "description": "賴士葆立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # 新北市 (5人)
    "洪孟楷": [
        {"date": "2025-06-20", "title": "洪孟楷罷免案成案", "description": "中選會審定通過洪孟楷罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "洪孟楷罷免案投票日", "description": "洪孟楷立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "葉元之": [
        {"date": "2025-06-20", "title": "葉元之罷免案成案", "description": "中選會審定通過葉元之罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "葉元之罷免案投票日", "description": "葉元之立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "張智倫": [
        {"date": "2025-06-20", "title": "張智倫罷免案成案", "description": "中選會審定通過張智倫罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "張智倫罷免案投票日", "description": "張智倫立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "林德福": [
        {"date": "2025-06-20", "title": "林德福罷免案成案", "description": "中選會審定通過林德福罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "林德福罷免案投票日", "description": "林德福立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "廖先翔": [
        {"date": "2025-06-20", "title": "廖先翔罷免案成案", "description": "中選會審定通過廖先翔罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "廖先翔罷免案投票日", "description": "廖先翔立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # 桃園市 (6人)
    "牛煦庭": [
        {"date": "2025-06-20", "title": "牛煦庭罷免案成案", "description": "中選會審定通過牛煦庭罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "牛煦庭罷免案投票日", "description": "牛煦庭立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "涂權吉": [
        {"date": "2025-06-20", "title": "涂權吉罷免案成案", "description": "中選會審定通過涂權吉罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "涂權吉罷免案投票日", "description": "涂權吉立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "魯明哲": [
        {"date": "2025-06-20", "title": "魯明哲罷免案成案", "description": "中選會審定通過魯明哲罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "魯明哲罷免案投票日", "description": "魯明哲立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "萬美玲": [
        {"date": "2025-06-20", "title": "萬美玲罷免案成案", "description": "中選會審定通過萬美玲罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "萬美玲罷免案投票日", "description": "萬美玲立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "呂玉玲": [
        {"date": "2025-06-20", "title": "呂玉玲罷免案成案", "description": "中選會審定通過呂玉玲罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "呂玉玲罷免案投票日", "description": "呂玉玲立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "邱若華": [
        {"date": "2025-06-20", "title": "邱若華罷免案成案", "description": "中選會審定通過邱若華罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "邱若華罷免案投票日", "description": "邱若華立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # 臺中市 (3人)
    "廖偉翔": [
        {"date": "2025-06-20", "title": "廖偉翔罷免案成案", "description": "中選會審定通過廖偉翔罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "廖偉翔罷免案投票日", "description": "廖偉翔立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "黃健豪": [
        {"date": "2025-06-20", "title": "黃健豪罷免案成案", "description": "中選會審定通過黃健豪罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "黃健豪罷免案投票日", "description": "黃健豪立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "羅廷瑋": [
        {"date": "2025-06-20", "title": "羅廷瑋罷免案成案", "description": "中選會審定通過羅廷瑋罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "羅廷瑋罷免案投票日", "description": "羅廷瑋立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # 其他縣市 (5人)
    "林沛祥": [
        {"date": "2025-06-20", "title": "林沛祥罷免案成案", "description": "中選會審定通過林沛祥罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "林沛祥罷免案投票日", "description": "林沛祥立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "鄭正鈐": [
        {"date": "2025-06-20", "title": "鄭正鈐罷免案成案", "description": "中選會審定通過鄭正鈐罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "鄭正鈐罷免案投票日", "description": "鄭正鈐立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "丁學忠": [
        {"date": "2025-06-20", "title": "丁學忠罷免案成案", "description": "中選會審定通過丁學忠罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "丁學忠罷免案投票日", "description": "丁學忠立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "傅崐萁": [
        {"date": "2025-06-20", "title": "傅崐萁罷免案成案", "description": "中選會審定通過傅崐萁罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "傅崐萁罷免案投票日", "description": "傅崐萁立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "黃建賓": [
        {"date": "2025-06-20", "title": "黃建賓罷免案成案", "description": "中選會審定通過黃建賓罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-07-26", "title": "黃建賓罷免案投票日", "description": "黃建賓立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # ----------------------------------------------------
    # 第二波罷免案（8月23日投票）：共 7 案
    # ----------------------------------------------------
    
    # 新北市 (1人)
    "羅明才": [
        {"date": "2025-07-18", "title": "羅明才罷免案成案", "description": "中選會審定通過羅明才罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-08-23", "title": "羅明才罷免案投票日", "description": "羅明才立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # 新竹縣 (1人)
    "林思銘": [
        {"date": "2025-07-18", "title": "林思銘罷免案成案", "description": "中選會審定通過林思銘罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-08-23", "title": "林思銘罷免案投票日", "description": "林思銘立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # 臺中市 (3人)
    "顏寬恒": [
        {"date": "2025-07-18", "title": "顏寬恒罷免案成案", "description": "中選會審定通過顏寬恒罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-08-23", "title": "顏寬恒罷免案投票日", "description": "顏寬恒立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "楊瓊瓔": [
        {"date": "2025-07-18", "title": "楊瓊瓔罷免案成案", "description": "中選會審定通過楊瓊瓔罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-08-23", "title": "楊瓊瓔罷免案投票日", "description": "楊瓊瓔立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "江啟臣": [
        {"date": "2025-07-18", "title": "江啟臣罷免案成案", "description": "中選會審定通過江啟臣罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-08-23", "title": "江啟臣罷免案投票日", "description": "江啟臣立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # 南投縣 (2人)
    "馬文君": [
        {"date": "2025-07-02", "title": "馬文君罷免案成案", "description": "中選會審定通過馬文君罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-08-23", "title": "馬文君罷免案投票日", "description": "馬文君立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    "游顥": [
        {"date": "2025-07-02", "title": "游顥罷免案成案", "description": "中選會審定通過游顥罷免案成案。", "type": "recall_case_established"},
        {"date": "2025-08-23", "title": "游顥罷免案投票日", "description": "游顥立委罷免案進行投開票，最終不通過。", "type": "recall_voting_personal"},
    ],
    
    # ----------------------------------------------------
    # 其他未進入投票但曾被提及的立委 (可自行添加事件)
    # ----------------------------------------------------
    # 註：其他未列在上述31人名單中的立委（如謝衣鳯、徐欣瑩、邱鎮軍、陳超明）雖有連署，但未進入三階段投票。
}


def get_legislator_events(legislator_name: str) -> list:
    """
    獲取立委的所有事件（共同事件 + 立委專屬事件）
    
    參數：
    - legislator_name: 立委名稱
    
    返回值：
    - 事件列表，按日期排序
    """
    events = []
    
    # 添加共同事件
    events.extend(COMMON_EVENTS)
    
    # 添加立委專屬事件
    if legislator_name in LEGISLATOR_EVENTS:
        events.extend(LEGISLATOR_EVENTS[legislator_name])
    
    # 按日期排序
    events.sort(key=lambda x: x["date"])
    
    return events