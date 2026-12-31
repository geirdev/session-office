#!/usr/bin/env python3
"""src/ 의 세 파일을 합쳐 index.html 을 만든다. 화면을 고칠 때는 src/ 를 고치고 이 파일을 실행한다."""
from pathlib import Path

here = Path(__file__).resolve().parent
read = lambda name: (here / "src" / name).read_text("utf-8")
page = read("page.html").replace("/*ART*/", read("art.js")).replace("/*WORLD*/", read("world.js"))
(here / "index.html").write_text(page, "utf-8")
print(f"index.html 을 만들었어요. ({len(page):,}자)")
