"""배포 EXE에 실행 중 생성된 개인 파일이 들어가면 릴리스를 중단한다."""
import sys
from pathlib import PurePosixPath

from PyInstaller.archive.readers import CArchiveReader


def private_file(name: str) -> bool:
    path = PurePosixPath(name.replace("\\", "/").lower())
    return (
        path.parts[0] in {"data", "logs", "ui-screens"}
        or path.name in {"api_key.txt", "api_usage.json", "jobplanet_index.json.gz", ".env"}
        or path.name.startswith((".env.", "jobs.db-"))
        or path.suffix in {".db", ".sqlite", ".sqlite3", ".xlsx", ".log"}
    )


if __name__ == "__main__":
    archive = CArchiveReader(sys.argv[1])
    if any(private_file(name) for name in archive.toc):
        sys.exit("Private data file detected in executable")
    print("Release file check passed")
