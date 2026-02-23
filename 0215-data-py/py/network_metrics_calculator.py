#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
網路指標計算器

從邊列表 CSV 計算網路指標（in/out degree, centrality 等）
支援 YouTube 和 Threads 兩種平台

計算的指標：
- in_degree: 未加權入度
- out_degree: 未加權出度
- in_degree_weighted: 加權入度
- out_degree_weighted: 加權出度
- eigenvector_in: 入向特徵向量中心性
- eigenvector_out: 出向特徵向量中心性
- pagerank: PageRank 分數
- betweenness: 中介中心性

使用方式：
  python backend/analytics/scripts/network_metrics_calculator.py --platform youtube
  python backend/analytics/scripts/network_metrics_calculator.py --platform threads

輸出：
  - outputs/network_metrics/{platform}_network_metrics_output.xlsx（Excel，多工作表）
"""

import csv
import logging
import sys
import io
from pathlib import Path
from typing import Dict, List, Any, Optional
from collections import defaultdict

import networkx as nx
import pandas as pd

# 修復 Windows 編碼問題
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

logger = logging.getLogger(__name__)


class NetworkMetricsCalculator:
    """網路指標計算器"""
    
    def __init__(self, platform: str = "youtube"):
        """
        初始化計算器
        
        參數：
        - platform: 平台名稱（"youtube" 或 "threads"）
        """
        self.platform = platform.lower()
        if self.platform not in ["youtube", "threads", "facebook"]:
            raise ValueError(f"不支援的平台: {platform}，請使用 'youtube' 或 'threads'")
    
    def load_edge_list_from_csv(self, csv_path: str) -> pd.DataFrame:
        """
        從 CSV 載入邊列表
        
        參數：
        - csv_path: CSV 檔案路徑
        
        返回值：
        - DataFrame: 邊列表數據
        """
        csv_file = Path(csv_path)
        if not csv_file.exists():
            logger.error(f"CSV 檔案不存在: {csv_file}")
            return pd.DataFrame()
        
        try:
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
            logger.info(f"✅ 從 CSV 載入 {len(df)} 條邊")
            return df
        except Exception as e:
            logger.error(f"讀取 CSV 失敗: {e}")
            return pd.DataFrame()
    
    def build_digraph(self, df: pd.DataFrame) -> nx.DiGraph:
        """
        從邊列表建立有向圖（DiGraph）
        
        參數：
        - df: 邊列表 DataFrame
        
        返回值：
        - DiGraph: 有向圖
        """
        G = nx.DiGraph()
        
        # 累積權重（如果同一對節點有多條邊）
        edge_weights = defaultdict(float)
        
        for _, row in df.iterrows():
            source = str(row['source_user']).strip()
            target = str(row['target_user']).strip()
            weight = float(row.get('weight', 1.0))
            
            if source and target:
                # 累積權重
                edge_weights[(source, target)] += weight
        
        # 添加邊到圖中
        for (source, target), weight in edge_weights.items():
            G.add_edge(source, target, weight=weight)
        
        logger.info(f"✅ 建立有向圖：{G.number_of_nodes()} 個節點，{G.number_of_edges()} 條邊")
        return G
    
    def calculate_metrics(self, G: nx.DiGraph, df: pd.DataFrame) -> pd.DataFrame:
        """
        計算網路指標
        
        參數：
        - G: 有向圖
        - df: 邊列表 DataFrame（用於獲取情感標籤）
        
        返回值：
        - DataFrame: 包含所有節點指標的數據
        """
        metrics = []
        
        # 建立用戶情感標籤映射（取第一個出現的情感標籤）
        user_sentiments = {}
        for _, row in df.iterrows():
            user = str(row['source_user']).strip()
            sentiment = str(row.get('sentiment', 'unknown')).strip()
            if user and user not in user_sentiments:
                user_sentiments[user] = sentiment
        
        # 也從 target_user 獲取情感標籤
        for _, row in df.iterrows():
            user = str(row['target_user']).strip()
            sentiment = str(row.get('sentiment', 'unknown')).strip()
            if user and user not in user_sentiments:
                user_sentiments[user] = sentiment
        
        # 計算各項指標
        for node in G.nodes():
            # 1. 未加權入度/出度
            in_degree = G.in_degree(node)
            out_degree = G.out_degree(node)
            
            # 2. 加權入度/出度
            in_degree_weighted = sum(data.get('weight', 1.0) for _, _, data in G.in_edges(node, data=True))
            out_degree_weighted = sum(data.get('weight', 1.0) for _, _, data in G.out_edges(node, data=True))
            
            # 3. 情感標籤
            sentiment = user_sentiments.get(node, 'unknown')
            
            metrics.append({
                'node': node,
                'in_degree': in_degree,
                'out_degree': out_degree,
                'in_degree_weighted': in_degree_weighted,
                'out_degree_weighted': out_degree_weighted,
                'sentiment': sentiment,
            })
        
        metrics_df = pd.DataFrame(metrics)
        
        # 4. 計算中心性指標（需要整個圖）
        try:
            # Eigenvector Centrality (入向)
            try:
                eigenvector_in = nx.eigenvector_centrality(G.reverse(), max_iter=1000, weight='weight')
                metrics_df['eigenvector_in'] = metrics_df['node'].map(eigenvector_in).fillna(0.0)
            except:
                logger.warning("無法計算 eigenvector_in，設為 0")
                metrics_df['eigenvector_in'] = 0.0
            
            # Eigenvector Centrality (出向)
            try:
                eigenvector_out = nx.eigenvector_centrality(G, max_iter=1000, weight='weight')
                metrics_df['eigenvector_out'] = metrics_df['node'].map(eigenvector_out).fillna(0.0)
            except:
                logger.warning("無法計算 eigenvector_out，設為 0")
                metrics_df['eigenvector_out'] = 0.0
            
            # PageRank
            try:
                pagerank = nx.pagerank(G, weight='weight')
                metrics_df['pagerank'] = metrics_df['node'].map(pagerank).fillna(0.0)
            except:
                logger.warning("無法計算 pagerank，設為 0")
                metrics_df['pagerank'] = 0.0
            
            # Betweenness Centrality
            try:
                betweenness = nx.betweenness_centrality(G, weight='weight')
                metrics_df['betweenness'] = metrics_df['node'].map(betweenness).fillna(0.0)
            except:
                logger.warning("無法計算 betweenness，設為 0")
                metrics_df['betweenness'] = 0.0
                
        except Exception as e:
            logger.error(f"計算中心性指標時出錯: {e}")
            metrics_df['eigenvector_in'] = 0.0
            metrics_df['eigenvector_out'] = 0.0
            metrics_df['pagerank'] = 0.0
            metrics_df['betweenness'] = 0.0
        
        return metrics_df
    
    def calculate_by_legislator(self, df: pd.DataFrame, excel_output_path: str) -> None:
        """
        按立委分組計算網路指標，只輸出 Excel
        
        參數：
        - df: 邊列表 DataFrame
        - excel_output_path: Excel 輸出文件路徑
        """
        excel_file = Path(excel_output_path)
        excel_file.parent.mkdir(parents=True, exist_ok=True)
        
        # 按立委分組
        legislators = df['legislator'].unique()
        
        all_metrics = []
        legislator_summaries = []
        
        for legislator in legislators:
            logger.info(f"\n處理 {legislator}...")
            
            # 篩選該立委的邊
            legislator_df = df[df['legislator'] == legislator].copy()
            
            if legislator_df.empty:
                logger.warning(f"{legislator}: 沒有數據")
                continue
            
            # 建立圖
            G = self.build_digraph(legislator_df)
            
            if G.number_of_nodes() == 0:
                logger.warning(f"{legislator}: 圖為空")
                continue
            
            # 計算指標
            metrics_df = self.calculate_metrics(G, legislator_df)
            
            # 添加立委欄位
            metrics_df['legislator'] = legislator
            
            # 收集到總列表
            all_metrics.append(metrics_df)
            
            # 統計摘要
            legislator_summaries.append({
                '立委': legislator,
                '節點數': G.number_of_nodes(),
                '邊數': G.number_of_edges(),
                '總權重': sum(data.get('weight', 1.0) for _, _, data in G.edges(data=True)),
            })
        
        # 保存 Excel（多工作表）
        if all_metrics:
            all_metrics_df = pd.concat(all_metrics, ignore_index=True)
            
            with pd.ExcelWriter(str(excel_file), engine='openpyxl') as writer:
                # 總覽工作表
                summary_df = pd.DataFrame(legislator_summaries)
                summary_df.to_excel(writer, sheet_name='總覽', index=False)
                
                # 各立委工作表
                for legislator in legislators:
                    legislator_metrics = all_metrics_df[all_metrics_df['legislator'] == legislator]
                    if not legislator_metrics.empty:
                        # 限制分頁名稱長度（Excel 限制 31 字元）
                        sheet_name = legislator[:31] if len(legislator) <= 31 else legislator[:28] + "..."
                        legislator_metrics.to_excel(writer, sheet_name=sheet_name, index=False)
            
            logger.info(f"✅ 已保存 Excel: {excel_file}")
            logger.info(f"   總覽 + {len(legislators)} 個立委工作表")
    
def main():
    """主函數：只需要選擇平台，其他參數固定"""
    import argparse
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    parser = argparse.ArgumentParser(description="計算網路指標（in/out degree, centrality 等）")
    parser.add_argument("--platform", default="youtube", choices=["youtube", "threads", "facebook"], help="平台名稱（youtube、threads 或 facebook）")
    
    args = parser.parse_args()
    
    # 固定參數設定
    _current_file = Path(__file__).resolve()
    _analytics_dir = _current_file.parent.parent
    
    # 固定路徑
    edge_list_path = _analytics_dir / "outputs" / "edge_lists" / f"{args.platform}_edge_list.csv"
    excel_output_path = _analytics_dir / "outputs" / "network_metrics" / f"{args.platform}_network_metrics_output.xlsx"
    
    # 建立計算器
    calculator = NetworkMetricsCalculator(args.platform)
    
    # 載入邊列表
    logger.info(f"載入邊列表: {edge_list_path}")
    df = calculator.load_edge_list_from_csv(str(edge_list_path))
    
    if df.empty:
        logger.error("邊列表為空，無法計算")
        return
    
    # 計算指標（固定使用 by_legislator 模式，只輸出 Excel）
    calculator.calculate_by_legislator(df, str(excel_output_path))
    
    logger.info("\n" + "="*60)
    logger.info("✅ 計算完成！")
    logger.info(f"📊 Excel 文件：{excel_output_path}")
    logger.info("="*60)


if __name__ == "__main__":
    main()

