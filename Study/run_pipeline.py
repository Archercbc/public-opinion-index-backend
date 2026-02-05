import os
import sys
import argparse
import time

# Ensure we can import from local modules
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# Import the new separated crawlers
import ptt_crawler_href
import ptt_crawler_post

# Import other pipeline steps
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
        return collection.count_documents({})
    except:
        return 0

def main():
    parser = argparse.ArgumentParser(description="Legislative Recall Analysis Pipeline")
    parser.add_argument("--target", default="0050", help="Target name")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode")
    parser.add_argument("--step", choices=["crawl", "import", "analyze", "visualize", "all"], default="all", help="Force specific step")
    parser.add_argument("--test", action="store_true", help="Test mode")
    
    args = parser.parse_args()
    target_name = args.target
    headless = args.headless
    
    # Paths
    href_file = os.path.join(current_dir, "href", "ptt", f"{target_name}.json")
    data_file = os.path.join(current_dir, "data", "ptt", "legislator", f"{target_name}.json")
    
    # Logic for Crawler Splitting
    should_run_href = False
    should_run_post = False
    
    if args.step in ["crawl", "all"]:
        if args.step == "crawl":
            # Force both if just asking to crawl, unless optimization logic used
            should_run_href = True
            should_run_post = True
        else:
            # Smart Logic
            if not check_file_exists(href_file):
                should_run_href = True
            
            # If href exists but data missing, or href just created, run post
            # We assume if href runs, post should always run to stay fresh
            should_run_post = True
            
    # --- Step 1a: Crawl Hrefs ---
    if should_run_href:
        print("\n[Step 1a] Fetching PTT Links...")
        try:
            # Initialize Driver for Href
            driver = ptt_crawler_href.setup_driver(headless=headless)
            max_pages = 1 if args.test else 5
            try:
                ptt_crawler_href.fetch_ptt_links(
                    driver=driver, 
                    search_term=target_name, 
                    max_pages=max_pages, 
                    board_name="Lifeismoney"
                )
            finally:
                driver.quit()
        except Exception as e:
            print(f"❌ Error in Href Crawling: {e}")
            return

    # --- Step 1b: Crawl Posts ---
    if should_run_post:
        print("\n[Step 1b] Scraping PTT Content (Multi-threaded)...")
        try:
            # Use threads=1 for test mode to be safe/visible, else 3
            threads = 1 if args.test else 3
            limit = 2 if args.test else None
            
            ptt_crawler_post.crawl_posts(
                target_name=target_name,
                max_links=limit,
                threads=threads
            )
        except Exception as e:
            print(f"❌ Error in Content Scraping: {e}")
            return

    # --- Step 2: Import ---
    if args.step in ["import", "all"]:
        if check_file_exists(data_file):
            print("\n[Step 2] Importing to MongoDB...")
            try:
                import_to_mongo.import_data()
            except Exception as e:
                print(f"❌ Error in importing: {e}")
        else:
            print("⚠️ No data file found. Skipping import.")

    # --- Step 2.5: Format Conversion ---
    if args.step in ["analyze", "all"]:
        gemini_file = os.path.join(current_dir, "processed", "user_data", f"{target_name}_gemini_format.json")
        if check_file_exists(data_file):
            print("\n[Step 2.5] Converting to Gemini Format...")
            try:
                convert_to_gemini.convert_ptt_to_gemini(data_file, gemini_file)
            except Exception as e:
                print(f"❌ Error in conversion: {e}")

    # --- Step 3: Analyze ---
    if args.step in ["analyze", "all"]:
        mongo_count = get_mongo_count(target_name)
        if mongo_count > 0:
            print(f"\n[Step 3] Analyzing with Ollama (Docs: {mongo_count})...")
            try:
                analyze_with_ollama.PERSON_NAME = target_name
                analyze_with_ollama.main()
                
                print("\n[Step 3.5] Syncing Analysis results...")
                import_analysis_to_mongo.sync_results_to_mongo(target_name)
            except Exception as e:
                print(f"❌ Error in analysis: {e}")
        else:
            print("⚠️ MongoDB empty or not ready. Skipping analysis.")

    # --- Step 4: Visualize ---
    if args.step in ["visualize", "all"]:
        print("\n[Step 4] Visualizing...")
        try:
            visualize_stats.visualize(target_name=target_name)
        except Exception as e:
            print(f"❌ Error in visualization: {e}")

    print("\n✅ Pipeline Finished!")

if __name__ == "__main__":
    main()
