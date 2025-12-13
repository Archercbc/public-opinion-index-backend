#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
將 MongoDB 的網路資料匯出到 Neo4j

Neo4j 優勢：
1. 可以設定邊的粗細（thickness）根據權重
2. 可以設定節點大小、顏色根據屬性
3. 支援互動式 Cypher 查詢
4. 可以動態過濾和展開節點
5. 有更好的性能處理大型圖
6. 支援社群檢測等圖算法

使用方式：
  python backend/analytics/scripts/export_to_neo4j.py
  python backend/analytics/scripts/export_to_neo4j.py --max-nodes 1000
  python backend/analytics/scripts/export_to_neo4j.py --targets 葉元之 江啟臣
"""

import argparse
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional
from collections import defaultdict

try:
    from neo4j import GraphDatabase
    NEO4J_AVAILABLE = True
except ImportError as e:
    NEO4J_AVAILABLE = False
    logging.warning(f"neo4j 未安裝，無法匯出到 Neo4j。請執行：pip install neo4j")
    logging.debug(f"導入錯誤詳情: {e}")

try:
    from pymongo import MongoClient
    MONGO_AVAILABLE = True
except ImportError:
    MONGO_AVAILABLE = False
    logging.warning("pymongo 未安裝，無法從 MongoDB 載入資料")

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 專案根目錄
_project_root = Path(__file__).parent.parent.parent.parent


class Neo4jExporter:
    """
    Neo4j 匯出器
    
    功能：
    - 從 MongoDB 載入網路資料
    - 建立用戶節點（User）
    - 建立共現關係（COCOMMENT）邊
    - 設定節點和邊的屬性
    """
    
    def __init__(
        self,
        neo4j_uri: str = "bolt://localhost:7687",
        neo4j_user: str = "neo4j",
        neo4j_password: str = "123456789",
        mongo_uri: str = "mongodb://localhost:27017/",
        db_name: str = "legislator_recall",
        backup_dir: Optional[str] = None
    ) -> None:
        """
        初始化匯出器
        
        參數：
        - neo4j_uri: Neo4j 連線 URI
        - neo4j_user: Neo4j 使用者名稱
        - neo4j_password: Neo4j 密碼
        - mongo_uri: MongoDB 連線字串
        - db_name: MongoDB 資料庫名稱
        - backup_dir: YouTube JSON 資料目錄路徑
        """
        self.neo4j_uri = neo4j_uri
        self.neo4j_user = neo4j_user
        self.neo4j_password = neo4j_password
        self.driver = None
        
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.mongo_client = None
        self.db = None
        
        # 處理備份目錄路徑
        if backup_dir is None:
            backup_dir = _project_root / "backend" / "backups" / "data" / "youtube"
        else:
            if not Path(backup_dir).is_absolute():
                backup_dir = _project_root / backup_dir
            else:
                backup_dir = Path(backup_dir)
        self.backup_dir = Path(backup_dir)
    
    def connect_neo4j(self) -> bool:
        """連線到 Neo4j"""
        if not NEO4J_AVAILABLE:
            logger.error("neo4j 套件未安裝")
            logger.error("   請確認：")
            logger.error("   1. 已啟動虛擬環境（venv\\Scripts\\activate）")
            logger.error("   2. 已安裝 neo4j 套件（pip install neo4j）")
            logger.error("   3. 在正確的 Python 環境中執行")
            return False
        
        try:
            self.driver = GraphDatabase.driver(
                self.neo4j_uri,
                auth=(self.neo4j_user, self.neo4j_password)
            )
            # 測試連線
            with self.driver.session() as session:
                session.run("RETURN 1")
            logger.info(f"✅ Neo4j 連線成功: {self.neo4j_uri}")
            return True
        except Exception as e:
            logger.error(f"❌ Neo4j 連線失敗: {e}")
            logger.error(f"   使用的連線資訊：")
            logger.error(f"   - URI: {self.neo4j_uri}")
            logger.error(f"   - 用戶名: {self.neo4j_user}")
            logger.error(f"   - 密碼: {'*' * len(self.neo4j_password) if self.neo4j_password else '(未設定)'}")
            logger.error("   請確認：")
            logger.error("   1. Neo4j 已啟動（狀態為 Active）")
            logger.error("   2. URI 正確（應為 bolt://localhost:7687 或 bolt://127.0.0.1:7687）")
            logger.error("   3. 用戶名正確（通常為 neo4j）")
            logger.error("   4. 密碼正確（建立 Database 時設定的密碼）")
            logger.error("   提示：使用 --neo4j-password 參數指定正確的密碼")
            return False
    
    def connect_mongodb(self) -> bool:
        """連線到 MongoDB"""
        if not MONGO_AVAILABLE:
            logger.error("pymongo 套件未安裝")
            return False
        
        try:
            self.mongo_client = MongoClient(self.mongo_uri)
            self.db = self.mongo_client[self.db_name]
            logger.info(f"✅ MongoDB 連線成功: {self.db_name}")
            return True
        except Exception as e:
            logger.error(f"❌ MongoDB 連線失敗: {e}")
            return False
    
    def load_network_data(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
        max_nodes: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        從 MongoDB 載入網路資料
        
        參數：
        - targets: 目標立委名稱列表
        - target_type: 目標類型
        - max_nodes: 最大節點數
        
        返回：
        - 包含網路圖和用戶屬性的字典
        """
        try:
            # 嘗試相對導入
            from .yt_eigenvector import YouTubeEigenvectorAnalyzer
        except ImportError:
            # 嘗試絕對導入
            import sys
            from pathlib import Path
            scripts_dir = Path(__file__).parent
            if str(scripts_dir) not in sys.path:
                sys.path.insert(0, str(scripts_dir))
            from yt_eigenvector import YouTubeEigenvectorAnalyzer
        
        analyzer = YouTubeEigenvectorAnalyzer(
            str(self.backup_dir),
            self.mongo_uri,
            self.db_name
        )
        
        try:
            # 分析全網路
            result = analyzer.analyze_all_network(targets, target_type, include_events=None)
            
            if result:
                eigenvector_scores = result.get('eigenvector_cocomment', {})
                logger.info(f"✅ 已載入 {len(eigenvector_scores):,} 個用戶的 Eigenvector 分數")
                result['eigenvector_scores'] = eigenvector_scores
            
            return result
        finally:
            analyzer.close()
    
    def clear_database(self) -> None:
        """清空 Neo4j 資料庫（可選）"""
        if not self.driver:
            return
        
        with self.driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")
        logger.info("✅ 已清空 Neo4j 資料庫")
    
    def export_to_neo4j(
        self,
        graph,
        node_sentiments: Dict[str, str],
        user_attributes: Optional[Dict[str, Any]] = None,
        eigenvector_scores: Optional[Dict[str, float]] = None,
        max_nodes: Optional[int] = None
    ) -> None:
        """
        匯出網路圖到 Neo4j
        
        參數：
        - graph: NetworkX 圖
        - node_sentiments: 節點情感標籤映射
        - user_attributes: 用戶屬性
        - eigenvector_scores: Eigenvector 分數
        - max_nodes: 最大節點數
        """
        if not self.driver:
            logger.error("Neo4j 未連線")
            return
        
        import networkx as nx
        
        # 如果節點太多，只保留核心節點
        if max_nodes and graph.number_of_nodes() > max_nodes:
            logger.info(f"節點數 {graph.number_of_nodes():,} 超過限制 {max_nodes:,}，只保留核心節點...")
            degrees = dict(graph.degree())
            top_nodes = sorted(degrees.items(), key=lambda x: x[1], reverse=True)[:max_nodes]
            top_node_set = set(node for node, _ in top_nodes)
            graph = graph.subgraph(top_node_set).copy()
            logger.info(f"✅ 已過濾到 {graph.number_of_nodes():,} 個節點")
        
        # 建立節點
        logger.info(f"建立 {graph.number_of_nodes():,} 個節點...")
        with self.driver.session() as session:
            # 批次建立節點
            batch_size = 1000
            nodes = list(graph.nodes())
            
            for i in range(0, len(nodes), batch_size):
                batch = nodes[i:i+batch_size]
                query = """
                UNWIND $nodes AS node_data
                MERGE (u:User {name: node_data.name})
                SET u.sentiment = node_data.sentiment,
                    u.degree = node_data.degree,
                    u.eigenvector = node_data.eigenvector
                """
                
                node_data = []
                for node in batch:
                    sentiment = node_sentiments.get(node, "UNKNOWN")
                    degree = graph.degree(node)
                    eigenvector = eigenvector_scores.get(node, 0.0) if eigenvector_scores else 0.0
                    
                    node_data.append({
                        'name': node,
                        'sentiment': sentiment,
                        'degree': degree,
                        'eigenvector': eigenvector
                    })
                
                session.run(query, nodes=node_data)
                
                if (i + batch_size) % 5000 == 0:
                    logger.info(f"  已建立 {i + batch_size:,} 個節點...")
            
            logger.info(f"✅ 已建立 {len(nodes):,} 個節點")
        
        # 建立邊
        logger.info(f"建立 {graph.number_of_edges():,} 條邊...")
        with self.driver.session() as session:
            # 批次建立邊
            batch_size = 500
            edges = list(graph.edges(data=True))
            
            for i in range(0, len(edges), batch_size):
                batch = edges[i:i+batch_size]
                query = """
                UNWIND $edges AS edge_data
                MATCH (u1:User {name: edge_data.from})
                MATCH (u2:User {name: edge_data.to})
                MERGE (u1)-[r:COCOMMENT]->(u2)
                SET r.weight = edge_data.weight,
                    r.thickness = edge_data.thickness
                """
                
                edge_data = []
                for u, v, data in batch:
                    weight = data.get('weight', 1)
                    # 計算邊的粗細（根據權重，範圍 1-10）
                    thickness = max(1, min(10, weight * 0.5))
                    
                    edge_data.append({
                        'from': u,
                        'to': v,
                        'weight': weight,
                        'thickness': thickness
                    })
                
                session.run(query, edges=edge_data)
                
                if (i + batch_size) % 5000 == 0:
                    logger.info(f"  已建立 {i + batch_size:,} 條邊...")
            
            logger.info(f"✅ 已建立 {len(edges):,} 條邊")
        
        # 建立索引
        logger.info("建立索引...")
        with self.driver.session() as session:
            session.run("CREATE INDEX user_name IF NOT EXISTS FOR (u:User) ON (u.name)")
            session.run("CREATE INDEX user_sentiment IF NOT EXISTS FOR (u:User) ON (u.sentiment)")
            logger.info("✅ 索引建立完成")
    
    def close(self) -> None:
        """關閉連線"""
        if self.driver:
            self.driver.close()
        if self.mongo_client:
            self.mongo_client.close()


def parse_args():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description="匯出網路資料到 Neo4j")
    parser.add_argument("--targets", nargs="+", default=None, help="目標名單（例如立委名）")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--max-nodes", type=int, default=None, help="最大節點數")
    parser.add_argument("--neo4j-uri", default="bolt://localhost:7687", help="Neo4j URI")
    parser.add_argument("--neo4j-user", default="neo4j", help="Neo4j 使用者名稱")
    parser.add_argument("--neo4j-password", default="123456789", help="Neo4j 密碼")
    parser.add_argument("--clear", action="store_true", help="清空 Neo4j 資料庫（慎用）")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄")
    
    return parser.parse_args()


def main() -> None:
    """主函數"""
    args = parse_args()
    
    exporter = Neo4jExporter(
        args.neo4j_uri,
        args.neo4j_user,
        args.neo4j_password,
        args.mongo_uri,
        args.db_name,
        args.backup_dir
    )
    
    try:
        # 連線到 Neo4j
        if not exporter.connect_neo4j():
            logger.error("無法連線到 Neo4j，請確認 Neo4j 已啟動")
            return
        
        # 連線到 MongoDB
        if not exporter.connect_mongodb():
            logger.error("無法連線到 MongoDB")
            return
        
        # 清空資料庫（可選）
        if args.clear:
            response = input("⚠️  確定要清空 Neo4j 資料庫嗎？(yes/no): ")
            if response.lower() == 'yes':
                exporter.clear_database()
            else:
                logger.info("已取消清空操作")
        
        # 載入網路資料
        print("\n" + "="*60)
        print("步驟 1/2：載入網路資料...")
        print("="*60)
        network_data = exporter.load_network_data(args.targets, args.target_type, args.max_nodes)
        
        if not network_data:
            logger.error("無法載入網路資料")
            return
        
        graph = network_data.get("cocomment_graph")
        node_sentiments = network_data.get("node_sentiments", {})
        user_attributes = network_data.get("user_attributes", {})
        eigenvector_scores = network_data.get("eigenvector_scores", {})
        
        if not graph:
            logger.error("網路資料中沒有共現圖")
            return
        
        # 匯出到 Neo4j
        print("\n" + "="*60)
        print("步驟 2/2：匯出到 Neo4j...")
        print("="*60)
        exporter.export_to_neo4j(
            graph,
            node_sentiments,
            user_attributes,
            eigenvector_scores,
            args.max_nodes
        )
        
        print("\n=== 匯出摘要 ===")
        print(f"節點數: {graph.number_of_nodes():,}")
        print(f"邊數: {graph.number_of_edges():,}")
        print(f"\n✅ 完成！請在 Neo4j Browser 中查看視覺化")
        print(f"\n💡 Neo4j Browser 使用提示：")
        print(f"   1. 開啟 Neo4j Browser: http://localhost:7474")
        print(f"   2. 執行查詢: MATCH (n:User) RETURN n LIMIT 25")
        print(f"   3. 設定樣式：")
        print(f"      - 節點顏色：根據 sentiment 屬性")
        print(f"      - 節點大小：根據 degree 或 eigenvector 屬性")
        print(f"      - 邊粗細：根據 thickness 屬性")
        print(f"   4. 過濾查詢範例：")
        print(f"      - 只顯示支持者: MATCH (n:User {{sentiment: 'POSITIVE'}}) RETURN n")
        print(f"      - 顯示高權重邊: MATCH (a:User)-[r:COCOMMENT]->(b:User) WHERE r.weight > 5 RETURN a, r, b")
        
    finally:
        exporter.close()


if __name__ == "__main__":
    main()

