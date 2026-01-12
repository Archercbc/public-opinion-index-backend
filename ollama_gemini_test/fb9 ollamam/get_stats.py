import pandas as pd

try:
    df = pd.read_csv('fb9_analysis_report.csv')
    total = len(df)
    df['is_correct'] = df['is_correct'].astype(bool)
    total = len(df)
    correct = df['is_correct'].sum()
    accuracy = correct / total
    
    print(f"Total: {total}")
    print(f"Correct: {correct}")
    print(f"Accuracy: {accuracy:.2%}")
    print("\n--- Error Sample (First 5) ---")
    print(df[~df['is_correct']][['text', 'expected', 'prediction']].head(5).to_string())
    
    # Analyze Error Types
    errors = df[~df['is_correct']]
    fp = errors[(errors['prediction'] == 'POSITIVE') & (errors['expected'] == 'NEGATIVE')]
    fn = errors[(errors['prediction'] == 'NEGATIVE') & (errors['expected'] == 'POSITIVE')]
    
    print(f"\nFalse Positives (Pred POS, Act NEG): {len(fp)}")
    print(f"False Negatives (Pred NEG, Act POS): {len(fn)}")

except Exception as e:
    print(f"Error: {e}")
