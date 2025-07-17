#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Atlas连接验证脚本
验证前后端是否能正常连接Atlas并获取数据
"""

import os
import sys
import requests
import json
import logging
from datetime import datetime
from pymongo import MongoClient

# 添加项目路径
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(os.path.dirname(current_dir))
sys.path.append(os.path.join(project_root, 'backend'))

# 设置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

class AtlasConnectionVerifier:
    """Atlas连接验证器"""
    
    def __init__(self):
        self.atlas_uri = os.getenv('MONGODB_ATLAS_URI')
        self.atlas_db_name = os.getenv('MONGODB_ATLAS_DBNAME', 'legislator_recall')
        self.backend_url = "http://localhost:5001"  # 后端URL
        self.client = None
        
    def test_direct_atlas_connection(self):
        """测试直接连接Atlas"""
        try:
            if not self.atlas_uri:
                logger.error("❌ MONGODB_ATLAS_URI 环境变量未设置")
                return False
            
            logger.info("🔍 测试直接Atlas连接...")
            self.client = MongoClient(self.atlas_uri)
            db = self.client[self.atlas_db_name]
            
            # 测试连接
            self.client.admin.command('ping')
            logger.info("✅ Atlas连接成功")
            
            # 检查legislators collection
            legislators_col = db['legislators']
            count = legislators_col.count_documents({})
            logger.info(f"📊 legislators collection: {count} 条记录")
            
            if count > 0:
                # 获取示例数据
                sample = legislators_col.find_one()
                logger.info(f"📝 示例立委: {sample.get('name', 'N/A')}")
                
                # 检查关键字段
                required_fields = ['name', '情感分析', 'word_cloud', '用戶數', '留言數']
                missing_fields = []
                for field in required_fields:
                    if field not in sample:
                        missing_fields.append(field)
                
                if missing_fields:
                    logger.warning(f"⚠️ 缺少字段: {missing_fields}")
                else:
                    logger.info("✅ 所有必要字段都存在")
                
                return True
            else:
                logger.warning("⚠️ legislators collection 为空")
                return False
                
        except Exception as e:
            logger.error(f"❌ Atlas连接失败: {e}")
            return False
    
    def test_backend_api(self):
        """测试后端API连接"""
        try:
            logger.info("🔍 测试后端API连接...")
            
            # 测试健康检查
            response = requests.get(f"{self.backend_url}/health", timeout=10)
            if response.status_code == 200:
                logger.info("✅ 后端健康检查通过")
            else:
                logger.error(f"❌ 后端健康检查失败: {response.status_code}")
                return False
            
            # 测试立委列表API
            response = requests.get(f"{self.backend_url}/api/legislators", timeout=15)
            if response.status_code == 200:
                legislators = response.json()
                logger.info(f"✅ 立委列表API正常: {len(legislators)} 位立委")
                
                if legislators:
                    first_legislator = legislators[0]
                    logger.info(f"📝 第一位立委: {first_legislator.get('name', 'N/A')}")
                    return True
                else:
                    logger.warning("⚠️ 立委列表为空")
                    return False
            else:
                logger.error(f"❌ 立委列表API失败: {response.status_code}")
                return False
                
        except requests.exceptions.RequestException as e:
            logger.error(f"❌ 后端API连接失败: {e}")
            logger.info("💡 请确保后端服务正在运行: python app.py")
            return False
    
    def test_legislator_detail_api(self):
        """测试立委详情API"""
        try:
            logger.info("🔍 测试立委详情API...")
            
            # 先获取立委列表
            response = requests.get(f"{self.backend_url}/api/legislators", timeout=10)
            if response.status_code != 200:
                logger.error("❌ 无法获取立委列表")
                return False
            
            legislators = response.json()
            if not legislators:
                logger.error("❌ 立委列表为空")
                return False
            
            # 测试第一个立委的详情
            test_legislator = legislators[0]['name']
            logger.info(f"🧪 测试立委: {test_legislator}")
            
            # 测试基本详情
            response = requests.get(f"{self.backend_url}/api/legislators/{test_legislator}", timeout=15)
            if response.status_code == 200:
                detail = response.json()
                logger.info(f"✅ 立委详情API正常")
                
                # 检查关键数据
                checks = [
                    ('情感分析', '情感分析' in detail),
                    ('文字云', 'word_cloud' in detail),
                    ('用户数', '用戶數' in detail),
                    ('留言数', '留言數' in detail)
                ]
                
                for check_name, check_result in checks:
                    status = "✅" if check_result else "❌"
                    logger.info(f"  {status} {check_name}: {'存在' if check_result else '缺失'}")
                
                return all(check[1] for check in checks)
            else:
                logger.error(f"❌ 立委详情API失败: {response.status_code}")
                return False
                
        except Exception as e:
            logger.error(f"❌ 立委详情API测试失败: {e}")
            return False
    
    def test_time_series_api(self):
        """测试时间序列API"""
        try:
            logger.info("🔍 测试时间序列API...")
            
            # 获取立委列表
            response = requests.get(f"{self.backend_url}/api/legislators", timeout=10)
            if response.status_code != 200:
                return False
            
            legislators = response.json()
            if not legislators:
                return False
            
            test_legislator = legislators[0]['name']
            
            # 测试时间序列API
            response = requests.get(f"{self.backend_url}/api/legislators/{test_legislator}/time-series", timeout=20)
            if response.status_code == 200:
                data = response.json()
                logger.info("✅ 时间序列API正常")
                
                # 检查返回数据结构
                required_keys = ['word_cloud', 'time_series', 'sentiment_analysis', 'total_records']
                missing_keys = [key for key in required_keys if key not in data]
                
                if missing_keys:
                    logger.warning(f"⚠️ 缺少字段: {missing_keys}")
                else:
                    logger.info("✅ 时间序列数据结构完整")
                    logger.info(f"📊 数据统计: {data.get('total_records', 0)} 条记录")
                
                return len(missing_keys) == 0
            else:
                logger.error(f"❌ 时间序列API失败: {response.status_code}")
                return False
                
        except Exception as e:
            logger.error(f"❌ 时间序列API测试失败: {e}")
            return False
    
    def test_date_range_api(self):
        """测试日期范围API"""
        try:
            logger.info("🔍 测试日期范围API...")
            
            # 获取立委列表
            response = requests.get(f"{self.backend_url}/api/legislators", timeout=10)
            if response.status_code != 200:
                return False
            
            legislators = response.json()
            if not legislators:
                return False
            
            test_legislator = legislators[0]['name']
            
            # 测试时间范围查询
            params = {
                'start_date': '2024-01-01',
                'end_date': '2024-12-31'
            }
            response = requests.get(
                f"{self.backend_url}/api/legislators/{test_legislator}/time-range", 
                params=params, 
                timeout=30
            )
            
            if response.status_code == 200:
                data = response.json()
                logger.info("✅ 日期范围API正常")
                logger.info(f"📊 查询结果: {data.get('total_records', 0)} 条记录")
                return True
            else:
                logger.error(f"❌ 日期范围API失败: {response.status_code}")
                return False
                
        except Exception as e:
            logger.error(f"❌ 日期范围API测试失败: {e}")
            return False
    
    def run_all_tests(self):
        """运行所有测试"""
        print("🚀 Atlas连接验证测试")
        print("=" * 50)
        
        tests = [
            ("Atlas直接连接", self.test_direct_atlas_connection),
            ("后端API连接", self.test_backend_api),
            ("立委详情API", self.test_legislator_detail_api),
            ("时间序列API", self.test_time_series_api),
            ("日期范围API", self.test_date_range_api)
        ]
        
        results = {}
        
        for test_name, test_func in tests:
            print(f"\n🧪 {test_name}...")
            try:
                result = test_func()
                results[test_name] = result
                status = "✅ 通过" if result else "❌ 失败"
                print(f"   {status}")
            except Exception as e:
                results[test_name] = False
                print(f"   ❌ 异常: {e}")
        
        # 总结报告
        print("\n" + "=" * 50)
        print("📊 测试总结:")
        passed = sum(results.values())
        total = len(results)
        
        for test_name, result in results.items():
            status = "✅" if result else "❌"
            print(f"  {status} {test_name}")
        
        print(f"\n🎯 总体结果: {passed}/{total} 通过")
        
        if passed == total:
            print("🎉 所有测试通过！Atlas迁移成功，系统可以正常使用")
            return True
        else:
            print("⚠️ 部分测试失败，请检查相关配置")
            return False
    
    def close(self):
        """关闭连接"""
        if self.client:
            self.client.close()

def main():
    """主函数"""
    verifier = AtlasConnectionVerifier()
    try:
        success = verifier.run_all_tests()
        return 0 if success else 1
    finally:
        verifier.close()

if __name__ == "__main__":
    import sys
    sys.exit(main()) 