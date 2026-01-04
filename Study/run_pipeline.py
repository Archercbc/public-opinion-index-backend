import os
import sys
import time
import argparse
import json
from pymongo import MongoClient

# Ensure we can import from local modules
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

from ptt_crawler import crawl_ptt
import import_to_mongo
import analyze_with_ollama
import visualize_stats
import convert_to_gemini
import import_analysis_to_mongo

def check_file_exists(filepath):
    return os.path.exists(filepath) and os.path.getsize(filepath) > 0

def get_mongo_count(target_name):
    try:
        collection = import_to_mongo.connect_db()
        # Count documents related to this target?
        # Current importer imports everything, so we just count total for now 
        # or we could filter by post_title/content containing target_name if needed.
        # For simple pipeline check, total count > 0 is a good indicator.
        return collection.count_documents({})
    except:
        return 0

def main():
    parser = argparse.ArgumentParser(description="Legislative Recall Analysis Pipeline")
    parser.add_argument("--target", default="黃國昌", help="Target legislator name")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode")
    parser.add_argument("--step", choices=["crawl", "import", "analyze", "visualize", "all"], default="all", help="Force specific step")
    parser.add_argument("--test", action="store_true", help="Test mode: only crawl 1 page of results")
    
    args = parser.parse_args()
    target_name = args.target
    headless = args.headless 
    # Default to False if not specified in code, but argparser defaults to False for store_true.
    # User requested visible, so we keep headless False by default in this script logic if we want, 
    # but standard is headless=False means visible.
    
    # Paths
    href_file = os.path.join(current_dir, "href", "ptt", f"{target_name}.json")
    data_file = os.path.join(current_dir, "data", "ptt", "legislator", f"{target_name}.json")
    
    print(f"🚀 Pipeline for {target_name}")
    print(f"   Href File: {href_file}")
    print(f"   Data File: {data_file}")
    
    should_crawl = False
    skip_url_search = False
    should_import = False
    
    # Smart Logic Determination
    if args.step == "all":
        if check_file_exists(data_file) and check_file_exists(href_file):
             print("ℹ️  Data and Href found. Resuming Crawl (filling gaps)...")
             should_crawl = True
             skip_url_search = True
             should_import = True
        elif check_file_exists(href_file):
            print("ℹ️  Href file found but Data file missing/empty. Resuming Crawl (Content only).")
            should_crawl = True
            skip_url_search = True
            should_import = True
        else:
            print("ℹ️  No data found. Starting fresh Crawl (Search + Content).")
            should_crawl = True
            skip_url_search = False
            should_import = True
    else:
        # User forced a step
        if args.step == "crawl":
            should_crawl = True
            # If href exists, ask or default? Let's default to full crawl if forced, 
            # unless we add another flag. For now, let's look at href.
            if check_file_exists(href_file):
                print("ℹ️  Href file found. Will skip URL search phase.")
                skip_url_search = True
            else:
                skip_url_search = False
        elif args.step == "import":
            should_import = True
    
    # --- Step 1: Crawl ---
    if should_crawl or args.step == "crawl":
        print("\n[Step 1] Crawling PTT...")
        try:
            crawl_ptt(
                name=target_name,
                num_threads=2,
                headless=headless,
                target_type="legislator",
                skip_url_collection=skip_url_search,
                max_pages=1 if args.test else 50,
                max_links=2 if args.test else None
            )
            print("✅ [Step 1] Crawling complete.")
        except Exception as e:
            print(f"❌ Error in crawling: {e}")
            if args.step != "all": return

    # --- Step 2: Import ---
    # Always check if we have data to import if we are in 'all' mode or 'import' mode
    if should_import or args.step == "import":
        # Check if data file exists now (it might have just been created)
        if check_file_exists(data_file) or args.step == "import": 
            print("\n[Step 2] Importing to MongoDB...")
            try:
                import_to_mongo.import_data()
            except Exception as e:
                print(f"❌ Error in importing: {e}")
        else:
            print("⚠️  No data file to import.")

    # --- Step 2.5: Format Conversion (For new Ollama Analysis) ---
    if args.step in ["all", "analyze"] or should_import:
        gemini_file = os.path.join(current_dir, "processed", "user_data", f"{target_name}_gemini_format.json")
        if check_file_exists(data_file):
            print("\n[Step 2.5] Converting to Gemini Format...")
            convert_to_gemini.convert_ptt_to_gemini(data_file, gemini_file)
        else:
            print("⚠️ Skipping conversion - data file not found.")

    # --- Step 3: Analyze ---
    if args.step in ["all", "analyze"]:
        mongo_count = get_mongo_count(target_name)
        if mongo_count > 0:
            print(f"\n[Step 3] Analyzing with Ollama (Docs: {mongo_count})... This may take a few minutes if using GPU, longer if CPU.")
            try:
                analyze_with_ollama.PERSON_NAME = target_name
                analyze_with_ollama.main()
            except Exception as e:
                print(f"❌ Error in analysis: {e}")
        else:
            print("⚠️  MongoDB is empty. Skipping Analysis.")

        # [Step 3.5] Sync Results to MongoDB
        print("\n" + "="*50)
        print("🔄 [Step 3.5] Syncing Analysis results to MongoDB...")
        try:
            import_analysis_to_mongo.sync_results_to_mongo(target_name)
        except Exception as e:
            print(f"⚠️ Sync failed: {e}")

    # --- Step 4: Visualize ---
    if args.step in ["all", "visualize"]:
        print("\n[Step 4] Visualizing...")
        try:
            visualize_stats.visualize(target_name=target_name)
        except Exception as e:
            print(f"❌ Error in visualization: {e}")
            
    print("\n✅ Pipeline Finished!")

if __name__ == "__main__":
    main()
