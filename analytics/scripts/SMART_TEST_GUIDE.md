# 智能多代理人測試腳本使用指南

## 概述

`smart_multi_agent_test.py` 是一個智能測試腳本，支援：
- **不同規模測試**：小規模（10題）、中規模（30題）、大規模（50題）、全部
- **Token 追蹤**：詳細追蹤 Agent A/B/C 的 Token 使用量
- **失敗案例標記**：自動標記「錯兩次無改善」的案例，後續測試會跳過
- **詳細報告**：生成包含準確率變化、Token 使用、改善情況的完整報告

## 快速開始

### 1. 基本測試（中規模，30題）

```bash
cd backend/analytics/scripts
python smart_multi_agent_test.py --test-size medium
```

### 2. 小規模快速測試（10題，低 Token 成本）

```bash
python smart_multi_agent_test.py --test-size small
```

### 3. 大規模完整測試（50題）

```bash
python smart_multi_agent_test.py --test-size large
```

### 4. 測試全部案例

```bash
python smart_multi_agent_test.py --test-size all
```

## 參數說明

### 測試規模選項

- `--test-size small`: 測試前 10 題（快速驗證，低 Token 成本）
- `--test-size medium`: 測試前 30 題（平衡測試覆蓋率和成本，**預設**）
- `--test-size large`: 測試前 50 題（完整測試）
- `--test-size all`: 測試全部案例

### 其他參數

- `--test-csv <路徑>`: 指定測試 CSV 文件（預設：`research_demo_loop.csv`）
- `--target <名稱>`: 目標對象（預設：`徐巧芯`）
- `--max-iterations <次數>`: 最大迭代次數（預設：`2`）
- `--start-from-scratch`: 從零開始學習（創建新的 RAG collection）
- `--agent-c-gemini`: Agent C 使用 Gemini API（預設：使用本地 Qwen2.5 14B）
- `--ollama-url <URL>`: Ollama 服務 URL（預設：`http://localhost:11434`）
- `--qwen-model <模型名>`: Qwen 模型名稱（預設：`qwen2.5:14b`）
- `--skip-marked`: 跳過已標記的案例（預設：`True`）

## 功能說明

### 1. Token 追蹤

腳本會自動追蹤：
- **Agent A**：每次分類的 prompt 和 response tokens
- **Agent B**：知識斷點診斷的 prompt 和 response tokens
- **Agent C**：研究與合成的 prompt、research content 和 response tokens
- **搜尋查詢**：估算的搜尋查詢 tokens

Token 估算方式：
- 中文字元：約 1.5 字元 = 1 token
- 英文字元：約 4 字元 = 1 token

### 2. 失敗案例標記

系統會自動追蹤每個案例的判斷歷史：
- **第一次錯誤**：記錄錯誤，繼續學習
- **第二次錯誤且無改善**：標記為「不再判斷」，後續測試會跳過

標記邏輯：
- 如果案例在兩次迭代中都錯誤
- 且第二次沒有改善（預測標籤仍錯誤）
- 則標記該案例，後續測試會自動跳過

### 3. 詳細報告

測試完成後會生成 JSON 報告，包含：
- **Token 使用情況**：各 Agent 的詳細 Token 使用量
- **準確率變化**：每次迭代的準確率變化
- **失敗案例追蹤**：已標記案例、改善案例、仍失敗案例
- **迭代結果**：每次迭代的詳細統計

報告位置：`backend/analytics/outputs/smart_test_reports/smart_test_report_{size}_{timestamp}.json`

## 使用範例

### 範例 1：快速驗證功能（小規模）

```bash
python smart_multi_agent_test.py \
    --test-size small \
    --max-iterations 2 \
    --start-from-scratch
```

**預期輸出**：
- 測試 10 個案例
- 總 Token 使用量約 5,000-10,000 tokens
- 執行時間約 5-10 分鐘

### 範例 2：完整測試（中規模，使用本地模型）

```bash
python smart_multi_agent_test.py \
    --test-size medium \
    --target 徐巧芯 \
    --max-iterations 2 \
    --start-from-scratch
```

**預期輸出**：
- 測試 30 個案例
- 總 Token 使用量約 15,000-30,000 tokens（Agent C 使用本地模型，無 API 成本）
- 執行時間約 15-30 分鐘

### 範例 3：大規模測試（使用 Gemini API）

```bash
python smart_multi_agent_test.py \
    --test-size large \
    --agent-c-gemini \
    --max-iterations 2
```

**預期輸出**：
- 測試 50 個案例
- 總 Token 使用量約 50,000-100,000 tokens（包含 Gemini API 成本）
- 執行時間約 30-60 分鐘

### 範例 4：測試特定 CSV 文件

```bash
python smart_multi_agent_test.py \
    --test-csv ../outputs/test_data/my_test.csv \
    --test-size medium
```

## 報告解讀

### Token 使用報告

```json
{
  "token_usage": {
    "total_tokens": 25000,
    "agent_a": {
      "input": 8000,
      "output": 2000,
      "total": 10000,
      "count": 30
    },
    "agent_b": {
      "input": 5000,
      "output": 1000,
      "total": 6000,
      "count": 2
    },
    "agent_c": {
      "input": 7000,
      "output": 2000,
      "total": 9000,
      "count": 8
    }
  }
}
```

**解讀**：
- Agent A 調用 30 次（每次迭代 30 個案例）
- Agent B 調用 2 次（每次迭代 1 次）
- Agent C 調用 8 次（生成了 8 個 RAG 條目）

### 失敗案例追蹤報告

```json
{
  "failure_tracking": {
    "total_tracked_cases": 30,
    "marked_cases": 2,
    "improved_cases": 5,
    "still_failing_cases": 3,
    "marked_case_messages": [
      "案例 1 的留言內容...",
      "案例 2 的留言內容..."
    ]
  }
}
```

**解讀**：
- 總共追蹤 30 個案例
- 2 個案例被標記為「不再判斷」（錯兩次無改善）
- 5 個案例有改善（從錯誤變正確）
- 3 個案例仍失敗（但可能只錯一次，或正在改善中）

### 準確率變化報告

```json
{
  "summary": {
    "initial_accuracy": 60.0,
    "final_accuracy": 80.0,
    "accuracy_improvement": 20.0
  }
}
```

**解讀**：
- 初始準確率：60%
- 最終準確率：80%
- 改善幅度：+20%

## 最佳實踐

### 1. 測試流程建議

1. **小規模快速驗證**：先用 `--test-size small` 驗證功能正常
2. **中規模完整測試**：確認無問題後，使用 `--test-size medium` 進行完整測試
3. **大規模壓力測試**：最後使用 `--test-size large` 進行壓力測試

### 2. Token 成本優化

- **使用本地模型**：Agent C 預設使用本地 Qwen2.5 14B，無 API 成本
- **小規模測試**：開發階段使用 `--test-size small` 降低 Token 成本
- **跳過已標記案例**：使用 `--skip-marked`（預設開啟）跳過無法改善的案例

### 3. 迭代次數建議

- **快速驗證**：`--max-iterations 1`（只測試一次）
- **標準測試**：`--max-iterations 2`（預設，平衡學習效果和時間）
- **深度學習**：`--max-iterations 3`（更深入的學習，但時間和成本更高）

## 常見問題

### Q1: 如何查看詳細的 Token 使用情況？

A: 查看生成的 JSON 報告文件，路徑在 `backend/analytics/outputs/smart_test_reports/`。

### Q2: 已標記的案例會永久跳過嗎？

A: 是的，一旦案例被標記為「錯兩次無改善」，後續測試會自動跳過。如果需要重新測試，可以：
1. 刪除報告文件中的標記記錄
2. 或使用 `--skip-marked` 關閉跳過功能（但這會導致重複測試無效案例）

### Q3: Token 估算準確嗎？

A: Token 估算是粗略的，實際 Token 使用量可能因模型和編碼方式而異。建議：
- 將估算值視為「參考值」
- 實際 API 成本請參考 API 提供商的計費

### Q4: 如何比較不同配置的測試結果？

A: 可以：
1. 運行多次測試，每次使用不同配置
2. 比較生成的 JSON 報告
3. 重點關注：準確率變化、Token 使用量、改善案例數量

## 技術細節

### Token 追蹤實現

Token 追蹤通過 `TokenTracker` 類實現：
- 在 `MultiAgentOrchestrator` 中注入 `token_tracker`
- 在每次 Agent 調用時記錄 prompt 和 response
- 使用 `estimate_tokens()` 方法估算 Token 數量

### 失敗案例標記實現

失敗案例標記通過 `FailureTracker` 類實現：
- 記錄每個案例的判斷歷史
- 檢查連續兩次錯誤且無改善的情況
- 自動標記並在後續測試中跳過

### 報告生成

報告生成在 `_generate_report()` 方法中：
- 整合 Token 報告和失敗追蹤報告
- 分析每次迭代的結果
- 生成 JSON 格式的完整報告
