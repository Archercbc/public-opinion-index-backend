"""
CI 守門：機密、超過 5MB 的檔案、AI 署名。

掃的是這次 push / PR 的檔案與 commit，不連外部服務。
規則對應 .github/workflows/ci.yml 的 guard job。
"""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 5 * 1024 * 1024

# 只寫特徵，不寫真實金鑰。README 的 username:password 範例另外排除。
SECRET_PATTERNS = [
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
    ("OpenAI key", re.compile(r"sk-[A-Za-z0-9]{20,}")),
    ("GitHub token", re.compile(r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}")),
    ("AWS access key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----")),
    ("MongoDB URI", re.compile(
        r"mongodb(?:\+srv)?:\/\/(?!username:)(?!user:)[^:\s/'\"]+:[^@\s/'\"]+@"
    )),
    ("gmail 帳號", re.compile(r"[A-Za-z0-9._%+\-]+@gmail\.com")),
    ("寫死的密碼", re.compile(r"(?i)(?:password|passwd|pwd)\s*=\s*[\"'][^\"']{8,}[\"']")),
]

AI_SIGNATURE = re.compile(
    r"(?i)co-authored-by:.*(cursor|cursor\.com|grok build|anysphere)"
    r"|cursoragent@cursor\.com"
    r"|signed-off-by:.*cursor"
)

SKIP_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".bin",
    ".sqlite", ".sqlite3", ".woff", ".woff2", ".zip", ".pkl", ".pickle",
}


def git(*args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, text=True, errors="replace"
    )


def commit_range() -> str:
    """這次要檢查的 commit。本機直接跑時只看最新一筆。"""
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    before = os.environ.get("GITHUB_EVENT_BEFORE", "")
    sha = os.environ.get("GITHUB_SHA", "HEAD")
    base = os.environ.get("GITHUB_BASE_REF", "")
    if event == "pull_request" and base:
        return f"origin/{base}..HEAD"
    if before and set(before) != {"0"}:
        return f"{before}..{sha}"
    return "-1"


def main() -> int:
    failures: list[str] = []

    for rel in git("ls-files", "-z").split("\0"):
        if not rel:
            continue
        path = ROOT / rel
        if not path.is_file():
            continue
        size = path.stat().st_size
        if size > MAX_BYTES:
            failures.append(f"大檔案 {rel}（{size / 1024 / 1024:.1f} MB，上限 5 MB）")
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                failures.append(f"疑似機密（{name}）：{rel}")
                break

    log = git("log", commit_range(), "--format=%H%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%B%x1e")
    for block in log.split("\x1e"):
        if not block.strip():
            continue
        parts = block.split("\x1f", 5)
        if len(parts) < 6:
            continue
        commit, _author, author_email, _committer, committer_email, body = parts
        blob = "\n".join([author_email, committer_email, body])
        cursor_mail = author_email.endswith("@cursor.com") or committer_email.endswith("@cursor.com")
        if cursor_mail or AI_SIGNATURE.search(blob):
            failures.append(
                f"AI 署名：{commit[:8]} author={author_email} committer={committer_email}"
            )

    if failures:
        print("guard 未通過：")
        print("\n".join(f"- {item}" for item in failures))
        return 1

    print("guard：沒有機密、沒有超過 5MB 的檔案、沒有 AI 署名")
    return 0


if __name__ == "__main__":
    sys.exit(main())
