@echo off
echo Crawler 自動運行 - %date% %time%
cd /d d:\GitHub\social-media-analize\backend
python -m crawler.crawler_app

echo 完成! %date% %time%
