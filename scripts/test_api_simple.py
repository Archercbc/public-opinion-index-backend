#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
簡化版 API keys 測試
"""

import json
import google.generativeai as genai
import time

def test_api_keys():
    """測試 API keys"""
    print("=== API Keys 測試 ===")
    
    # 讀取 API keys
    try:
        with open('../api.json', 'r', encoding='utf-8') as f:
            api_data = json.load(f)
        api_keys = api_data.get('api_keys', [])
        print(f"載入了 {len(api_keys)} 個 API keys")
    except Exception as e:
        print(f"讀取 API keys 失敗: {e}")
        return
    
    # 測試每個 API key
    working_keys = []
    failed_keys = []
    
    for i, api_key in enumerate(api_keys, 1):
        print(f"\n測試 API key {i}/{len(api_keys)}: {api_key[:10]}...")
        
        try:
            # 配置 API key
            genai.configure(api_key=api_key)
            
            # 創建模型
            model = genai.GenerativeModel('gemini-2.0-flash-lite')
            
            # 發送測試請求
            start_time = time.time()
            response = model.generate_content("Hello, this is a test.")
            end_time = time.time()
            
            if response and response.text:
                print(f"  ✅ 成功 - 響應時間: {end_time - start_time:.2f}秒")
                print(f"     響應: {response.text[:50]}...")
                working_keys.append(api_key)
            else:
                print(f"  ❌ 失敗 - 無響應")
                failed_keys.append(api_key)
                
        except Exception as e:
            print(f"  ❌ 錯誤: {str(e)[:100]}...")
            failed_keys.append(api_key)
        
        # 避免請求過於頻繁
        time.sleep(1)
    
    # 總結
    print(f"\n=== 測試結果 ===")
    print(f"可用 API keys: {len(working_keys)}")
    print(f"不可用 API keys: {len(failed_keys)}")
    
    if working_keys:
        print(f"\n可用的 API keys:")
        for i, key in enumerate(working_keys, 1):
            print(f"  {i}. {key[:20]}...")
    
    if failed_keys:
        print(f"\n不可用的 API keys:")
        for i, key in enumerate(failed_keys, 1):
            print(f"  {i}. {key[:20]}...")

if __name__ == "__main__":
    test_api_keys()
