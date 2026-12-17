"""
pytest 共用設定：在任何測試 import app 之前執行。

把 pymongo.MongoClient 換成 mongomock（記憶體版 MongoDB），
確保測試在 CI 與本機都不會連到真實資料庫（含本機 .env 裡的 Atlas URI）。
"""
import mongomock
import pymongo

# src/ 內使用 `from pymongo import MongoClient`，必須在 import app 前替換
pymongo.MongoClient = mongomock.MongoClient
