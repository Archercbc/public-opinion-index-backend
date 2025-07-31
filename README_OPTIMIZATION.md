# 優化處理器使用說明

## 🚀 概述

優化處理器解決了以下問題：
1. **處理速度慢** → 使用現有停用詞文件優化處理
2. **停用詞和詞性分開判斷** → 結合停用詞和詞性一起判斷
3. **立委留言內容被切開** → 保持留言內容完整性

## 📁 文件結構

```
backend/
├── local_mongo_updater.py          # 優化後的MongoDB更新器
├── data/
│   ├── stopwords.txt              # 停用詞文件 (657個停用詞)
│   └── user_dict.txt              # 人名詞典文件 (258個人名)
└── README_OPTIMIZATION.md         # 本說明文件
```

## ✨ 主要優化點

### 1. 使用現有停用詞文件
```python
# 自動載入現有文件
stopwords_file = os.path.join(current_dir, "data", "stopwords.txt")
user_dict_file = os.path.join(current_dir, "data", "user_dict.txt")
```

### 2. 結合停用詞和詞性判斷
```python
def _should_keep_word(self, word: str, flag: str) -> bool:
    # 停用詞檢查
    if word in self.stopwords:
        return False
    
    # 詞性檢查 - 只保留有意義的詞性
    meaningful_flags = {'n', 'nr', 'ns', 'nt', 'nz', 'v', 'vd', 'vn', 'a', 'ad', 'an', 'i', 'l'}
    if flag not in meaningful_flags:
        return False
```

### 3. 保持留言內容完整性
```python
# 保持留言內容的完整性，不切開
if isinstance(comments, str):
    comments = [comments]

for comment in comments:
    document = {
        '留言內容': comment,  # 保持完整
        'platform': 'fb',    # 統一為fb
        # ... 其他字段
    }
```

### 4. 優化文字雲生成
```python
def _generate_wordcloud_optimized(self, comments: List[str]) -> List[Dict[str, Any]]:
    # 使用jieba進行詞性標註
    words = pseg.cut(all_text)
    
    # 統計詞頻，結合停用詞和詞性判斷
    for word, flag in words:
        if self._should_keep_word(word, flag):
            word_freq[word] += 1
```

## 🚀 使用方法

### 直接使用優化MongoDB更新
```bash
# 使用優化處理器更新MongoDB
python main.py --update-mongo-only
```

### 測試優化功能
```bash
# 測試單個立委的優化處理
python backend/local_mongo_updater.py
```

## 📊 性能提升

### 優化前
- 使用硬編碼的停用詞
- 分開處理停用詞和詞性
- 可能切開留言內容

### 優化後
- ✅ 自動載入657個停用詞
- ✅ 自動載入258個人名
- ✅ 結合停用詞和詞性判斷
- ✅ 保持留言內容完整性
- ✅ 並行處理4個立委數據

## 🔍 文件載入

### 停用詞文件 (stopwords.txt)
- 自動載入657個停用詞
- 包含基本停用詞、網路用語、政治術語

### 人名詞典文件 (user_dict.txt)
- 自動載入258個人名
- 包含政治人物、政黨組織、地名等

## 📈 測試結果

```
✅ 從文件載入 657 個停用詞
✅ 從文件載入 258 個人名
✅ 優化功能初始化完成
🔄 正在更新 葉元之 的數據...
📊 處理 10269 筆原始數據
☁️ 開始生成優化文字雲...
```

## ⚠️ 注意事項

1. **文件路徑**：確保 `data/stopwords.txt` 和 `data/user_dict.txt` 存在
2. **並行處理**：建議使用4個並行處理器
3. **記憶體使用**：處理大量數據時注意記憶體使用

## 🐛 故障排除

### 文件載入失敗
```bash
# 檢查文件路徑
ls backend/data/stopwords.txt
ls backend/data/user_dict.txt
```

### 停用詞數量不對
```python
# 檢查停用詞載入
print(f"載入停用詞數量: {len(self.stopwords)}")
```

### 人名詞典載入失敗
```python
# 檢查人名詞典載入
print(f"載入人名數量: {len(self.person_names)}")
``` 