"""Последовательный просмотр всех .md в папке (или одного файла) локальной моделью Ollama.

Каждый документ режется на окна, модель смотрит каждое окно отдельно и выписывает
найденное; затем из всех находок собирается итоговый ответ со ссылками [файл, стр.].

Запуск:
  python scan_all.py D:\\docs_md "Какие параметры задаются для режима X?"
  python scan_all.py D:\\docs_md\\file.md "..." --model qwen3.5:9b --first
Результат дополнительно сохраняется в scan_result.md.
"""
import argparse
import bisect
import json
import re
import sys
import urllib.request
from pathlib import Path

URL = "http://127.0.0.1:11434/api/chat"
PAGE_RE = re.compile(r"\[Стр\. (\d+)\]")

ap = argparse.ArgumentParser()
ap.add_argument("target", help="папка с .md или один файл")
ap.add_argument("question")
ap.add_argument("--model", default="qwen3:8b")
ap.add_argument("--ctx", type=int, default=8192, help="num_ctx")
ap.add_argument("--window", type=int, default=10000, help="размер окна, символов")
ap.add_argument("--overlap", type=int, default=1500, help="перекрытие окон, символов")
ap.add_argument("--glob", default="*.md", help="маска файлов в папке")
ap.add_argument("--first", action="store_true", help="в каждом файле остановиться на первой находке")
a = ap.parse_args()


def ask(system, prompt):
    body = {
        "model": a.model, "stream": False, "think": False,
        "options": {"num_ctx": a.ctx, "temperature": 0.1},
        "messages": [{"role": "system", "content": system + " /no_think"},
                     {"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(URL, json.dumps(body).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1800) as r:
        return json.load(r)["message"]["content"].strip()


def windows(text):
    i, n = 0, len(text)
    while i < n:
        j = min(i + a.window, n)
        if j < n:
            k = text.rfind("\n", i, j)
            j = k if k > i + a.window // 2 else j
        yield i, j
        if j >= n:
            break
        i = max(j - a.overlap, i + 1)


def make_pager(text):
    marks = [(m.start(), int(m.group(1))) for m in PAGE_RE.finditer(text)]
    pos = [p for p, _ in marks]

    def pages(s, e):
        if not marks:
            return ""
        i = bisect.bisect_right(pos, s)
        j = bisect.bisect_left(pos, e)
        lo = marks[i - 1][1] if i else marks[0][1]
        hi = max(marks[j - 1][1], lo) if j else lo
        return f"стр. {lo}" if lo == hi else f"стр. {lo}-{hi}"
    return pages


SYS_MAP = ("Ты ищешь информацию в части документа. Отвечай только по приведённому тексту. "
           "Если относящейся к вопросу информации нет, ответь ровно одним словом: НЕТ.")

target = Path(a.target)
files = sorted(target.rglob(a.glob)) if target.is_dir() else [target]
print(f"файлов: {len(files)}", file=sys.stderr)

found = []
for fi, f in enumerate(files, 1):
    text = f.read_text(encoding="utf-8")
    pager = make_pager(text)
    wins = list(windows(text))
    for n, (s, e) in enumerate(wins, 1):
        print(f"[{fi}/{len(files)}] {f.name}: окно {n}/{len(wins)}", file=sys.stderr, flush=True)
        out = ask(SYS_MAP,
                  f"Вопрос: {a.question}\n\nФрагмент документа {f.stem} (часть {n} из {len(wins)}):\n"
                  f"{text[s:e]}\n\nВыпиши всё, что относится к вопросу: значения, условия, шаги, "
                  "ключевые фразы дословно в кавычках. Если ничего нет, ответь: НЕТ.")
        if not out.upper().startswith("НЕТ"):
            where = pager(s, e)
            found.append(f"[{f.stem}{', ' + where if where else ''}] {out}")
            print(f"  найдено: {f.name} {where}", file=sys.stderr, flush=True)
            if a.first:
                break

if not found:
    print("Нигде не найдено.")
    sys.exit()

joined = "\n\n".join(found)
if len(joined) > 20000:
    print("внимание: находок много, итог строится по первым 20000 символам "
          "(полный список в scan_result.md)", file=sys.stderr)
final = ask("Ты составляешь ответ только по найденным выдержкам. Ничего не добавляй от себя.",
            f"Вопрос: {a.question}\n\nНайденные выдержки:\n{joined[:20000]}\n\n"
            "Составь полный ответ, сохрани числа и цитаты, после утверждений указывай "
            "источник в виде [файл, стр.].")
Path("scan_result.md").write_text(f"# {a.question}\n\n{final}\n\n---\n\n{joined}\n", encoding="utf-8")
print(final)
