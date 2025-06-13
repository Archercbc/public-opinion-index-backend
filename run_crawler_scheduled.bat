@echo off
echo 開始執行社群媒體爬蟲 - %date% %time%
cd /d d:\GitHub\social-media-analize\backend
python -m crawler.crawler_app
echo 爬蟲執行完成 - %date% %time%
