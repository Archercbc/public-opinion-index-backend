import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from wordcloud import WordCloud
import jieba
import os
import json
from datetime import datetime
import matplotlib.dates as mdates
import matplotlib.ticker as ticker

# Configuration
# 設定中文字型
plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'SimHei', 'Arial']
plt.rcParams['axes.unicode_minus'] = False
# Apply seaborn theme
sns.set_theme(style="whitegrid", font='Microsoft JhengHei')

def load_data(target_name):
    """
    載入分析後的資料，並將其攤平為「每則留言一筆」的格式，方便繪圖。
    """
    processed_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "processed", "final_data", f"{target_name}_使用者分析.json")
    
    flattened_data = []
    
    if os.path.exists(processed_file):
        print(f"📊 Reading analyzed data from {processed_file}")
        with open(processed_file, 'r', encoding='utf-8') as f:
            analyzed_users = json.load(f)
            
        for user_record in analyzed_users:
            user_id = user_record.get("使用者") or user_record.get("user")
            label = user_record.get("情感標籤") or user_record.get("label") or "UNKNOWN"
            emotion = user_record.get("情緒") or user_record.get("emotion") or "neutral"
            
            raw_data = user_record.get("原始資料") or user_record.get("original_data") or {}
            comments = raw_data.get("comments", [])
            
            if not comments: continue

            for c in comments:
                date_str = c.get("date", "")
                time_str = c.get("time", "")
                full_dt = None
                
                # 處理日期格式 (包含年份修正)
                if date_str and time_str:
                    try:
                        # 格式1: YYYY/MM/DD
                        if len(date_str.split('/')) == 3:
                             dt_str = f"{date_str} {time_str}"
                             full_dt = datetime.strptime(dt_str, "%Y/%m/%d %H:%M")
                        # 格式2: MM/DD
                        else:
                             # 暫時不推薦 fallback 到今年，除非真的沒有年份
                             current_year = datetime.now().year
                             dt_str = f"{current_year}/{date_str} {time_str}"
                             full_dt = datetime.strptime(dt_str, "%Y/%m/%d %H:%M")
                    except: pass
                
                flattened_data.append({
                    "user": user_id,
                    "label": label,
                    "emotion": emotion,
                    "content": c.get("留言內容", ""),
                    "datetime": full_dt,
                    "date_str": date_str
                })
    else:
        print("ℹ️ Analyzed JSON file not found.")

    print(f"📊 Loaded {len(flattened_data)} comments for visualization.")
    return flattened_data

def generate_wordcloud(data, output_dir):
    print("☁️ Generating Word Cloud...")
    text = " ".join([d['content'] for d in data if d['content']])
    if not text: return

    stop_words = set(['的', '了', '是', '在', '也', '都', '就', '這', '那', '有', '我', '你', '他', '她', '它', '我們', '去', '人', '好', '到', '不', '要', '會', '嗎', '跟', '與', '和', '或是', '然後', '就是', '這個', '那個', '有些', '沒有', '表示', '但是', '因為', '所以', '雖然', '如果', '可能', '真的', '什麼', '怎麼', '可以', '一個', '一些', '一下', '什麼', '這樣', '怎樣', '出來', '...'])
    
    try:
        words = jieba.cut(text)
        filtered_words = [w for w in words if w not in stop_words and len(w) > 1 and not w.isnumeric()]
        text_space_split = " ".join(filtered_words)
    except: text_space_split = text

    if not text_space_split: return

    font_path = "C:\\Windows\\Fonts\\msjh.ttc"
    if not os.path.exists(font_path): font_path = "simhei.ttf"

    wc = WordCloud(
        font_path=font_path,
        width=1200, height=600, # Higher resolution
        background_color='white',
        max_words=300,
        colormap='viridis', # Better colormap
        contour_width=0,
        contour_color='steelblue'
    ).generate(text_space_split)

    wc.to_file(os.path.join(output_dir, "wordcloud.png"))
    print("✅ Word Cloud saved.")

def generate_sentiment_pie(data, output_dir):
    print("🥧 Generating Sentiment Pie Chart...")
    df = pd.DataFrame(data)
    if df.empty: return

    sentiment_counts = df['label'].value_counts()
    
    plt.figure(figsize=(10, 8))
    # Pastel colors
    colors = {'POSITIVE': '#77DD77', 'NEGATIVE': '#FF6961', 'NEUTRAL': '#FDFD96', 'Failed': '#CFCFC4', 'UNKNOWN': '#CFCFC4'}
    pie_colors = [colors.get(l, '#CFCFC4') for l in sentiment_counts.index]
    
    explode = [0.05] * len(sentiment_counts) # Slight explode for clarity
    
    wedges, texts, autotexts = plt.pie(sentiment_counts, labels=sentiment_counts.index, autopct='%1.1f%%', 
                                       colors=pie_colors, startangle=140, explode=explode, textprops=dict(color="black"))
    
    plt.setp(texts, size=12, weight="bold")
    plt.setp(autotexts, size=10, weight="bold")
    
    plt.title('情感分佈 (Sentiment Distribution)', fontsize=16, pad=20)
    plt.savefig(os.path.join(output_dir, "sentiment_pie.png"), dpi=300)
    plt.close()
    print("✅ Pie Chart saved.")

def generate_heatmap(data, output_dir):
    print("🔥 Generating Activity Heatmap...")
    df = pd.DataFrame([d for d in data if d['datetime']])
    if df.empty:
        print("⚠️ No valid dates for heatmap.")
        return

    df['hour'] = df['datetime'].dt.hour
    df['date'] = df['datetime'].dt.date
    
    # Check distinct weeks to avoid overcrowding if spanning years
    unique_dates = df['date'].unique()
    
    pivot = df.pivot_table(index='hour', columns='date', values='content', aggfunc='count', fill_value=0)
    
    plt.figure(figsize=(16, 8))
    ax = sns.heatmap(pivot, cmap='YlOrRd', linewidths=.0, cbar_kws={'label': '留言數'})
    
    plt.title('討論熱度 (Activity Heatmap)', fontsize=16, pad=20)
    plt.ylabel('Hour of Day', fontsize=12)
    plt.xlabel('Date', fontsize=12)
    
    # Improve X-axis ticks (Show every Nth date)
    n = max(1, len(pivot.columns) // 20)
    ax.set_xticks(range(0, len(pivot.columns), n))
    ax.set_xticklabels([d.strftime('%Y-%m-%d') for d in pivot.columns[::n]], rotation=45, ha='right')
    
    plt.tight_layout()
    plt.savefig(os.path.join(output_dir, "activity_heatmap.png"), dpi=300)
    plt.close()
    print("✅ Valid dates found. Heatmap saved.")

def generate_trend_charts(data, output_dir):
    print("📈 Generating Trend Charts...")
    df = pd.DataFrame([d for d in data if d['datetime']])
    if df.empty: return

    # 1. 討論聲量趨勢 (Volume Trend)
    # Resample by day for better view over long periods
    df = df.set_index('datetime')
    volume = df.resample('D').size()
    
    plt.figure(figsize=(16, 8))
    plt.plot(volume.index, volume.values, marker='o', linestyle='-', color='#6A5ACD', linewidth=1.5, markersize=3, alpha=0.8)
    # Fill area
    plt.fill_between(volume.index, volume.values, color='#6A5ACD', alpha=0.2)
    
    plt.title('每日討論聲量 (Daily Discussion Volume)', fontsize=16, pad=20)
    plt.xlabel('日期', fontsize=12)
    plt.ylabel('留言數', fontsize=12)
    
    # Format Date Axis
    ax = plt.gca()
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m-%d'))
    ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    plt.grid(True, linestyle='--', alpha=0.5)
    plt.xticks(rotation=45)
    
    plt.tight_layout()
    plt.savefig(os.path.join(output_dir, "volume_trend.png"), dpi=300)
    plt.close()

    # 2. 情感趨勢 (Sentiment Trend)
    # Resample by Day and Count by Label
    sentiment_trend = df.groupby([pd.Grouper(freq='D'), 'label']).size().unstack(fill_value=0)
    
    # Ensure columns exist and order them
    cols = ['NEGATIVE', 'NEUTRAL', 'POSITIVE']
    existing_cols = [c for c in cols if c in sentiment_trend.columns]
    sentiment_trend = sentiment_trend[existing_cols] # Filter and order
    
    colors = {'POSITIVE': '#77DD77', 'NEGATIVE': '#FF6961', 'NEUTRAL': '#FDFD96'}
    stack_colors = [colors.get(c, '#999999') for c in existing_cols]

    plt.figure(figsize=(16, 8))
    sentiment_trend.plot(kind='bar', stacked=True, color=stack_colors, alpha=0.85, width=1.0, ax=plt.gca())
    
    plt.title('每日情感趨勢 (Daily Sentiment Trend)', fontsize=16, pad=20)
    plt.xlabel('日期', fontsize=12)
    plt.ylabel('留言數', fontsize=12)
    
    # Fix X-axis for Bar Chart (which uses categorical index usually)
    # But updated to simple plot or handling ticks manually
    ax = plt.gca()
    # If bar chart, logic for x-axis is index integer.
    # Reduce ticks
    n = max(1, len(sentiment_trend) // 20)
    ticks = ax.get_xticks()
    ax.set_xticks(ticks[::n])
    # Format index datetime
    labels = [d.strftime('%Y-%m-%d') for d in sentiment_trend.index]
    ax.set_xticklabels(labels[::n], rotation=45, ha='right')
    
    plt.legend(title='情感', fontsize=10)
    plt.grid(axis='y', linestyle='--', alpha=0.3)
    plt.tight_layout()
    plt.savefig(os.path.join(output_dir, "sentiment_trend.png"), dpi=300)
    plt.close()
    print("✅ Trend Charts saved.")

def visualize(target_name):
    flattened_data = load_data(target_name)
    if not flattened_data:
        print("❌ No data to visualize.")
        return

    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "processed", "stats")
    os.makedirs(output_dir, exist_ok=True)

    generate_wordcloud(flattened_data, output_dir)
    generate_sentiment_pie(flattened_data, output_dir)
    generate_heatmap(flattened_data, output_dir)
    generate_trend_charts(flattened_data, output_dir)
    
    print(f"\n✅ Visualizations regenerated in High Quality! check: {output_dir}")

if __name__ == "__main__":
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else "黃國昌"
    visualize(target)
