"""Whole files between Claude's machine and a project, for work that cannot be done as a text replacement.

Claude gets a copy, changes it with any program, and hands the new version in. The original is replaced only when it is
still the version that was handed out, and every replacement goes through the same record, undo and review as other changes.
A file that would load or run something from outside when it is opened is refused, because Office runs on the owner's Windows."""
import base64
import difflib
import io
import re
import time
from pathlib import Path

import files as f

fmt = f.fmt
PART = 2*1024*1024  # one message may be 4 MiB, and base64 adds a third
KEEP = 24*3600
SHOWN = 60
TICKET = re.compile(r"[a-f0-9]{32}")


def _place(ticket):
    if not isinstance(ticket, str) or not TICKET.fullmatch(ticket):
        raise ValueError("无效的传输编号。")
    folder = f.policy.local(f.BASE/"incoming")
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        try:
            if time.time()-old.stat().st_mtime > KEEP:
                old.unlink()
        except OSError:
            pass
    return f.policy.local(folder/(ticket+".part"))


# ---------- handing out ----------
def fetch(root, path, offset=0, expected=None):
    target = f.check(root, path)
    data = fmt.raw(target)
    sha = f.digest(data)
    if type(offset) is not int or not 0 <= offset <= len(data):
        raise ValueError("invalid offset")
    if offset and sha != expected:
        raise f.access.Refusal("changed", "内容冲突（conflict）：文件在传输过程中被改过。", "重新取一份副本。")
    if not offset:
        plain(data, target.suffix.lower(), target.name)
    end = min(len(data), offset+PART)
    return dict(sha256=sha, size=len(data), data=base64.b64encode(data[offset:end]).decode(), next_offset=end if end < len(data) else None)


# ---------- taking in ----------
def part(ticket, offset, data):
    piece = base64.b64decode(data, validate=True)
    if not piece or len(piece) > PART or type(offset) is not int:
        raise ValueError("invalid part")
    path = _place(ticket)
    with path.open("ab") as out:
        if out.tell() != offset or offset+len(piece) > fmt.MAX:
            raise ValueError("传输不连续或文件超过 32 MiB，请重新提交这个文件。")
        out.write(piece)
    return dict(received=offset+len(piece))


def body(ticket, sha):
    """The complete new version, exactly as it left the other machine."""
    path = _place(ticket)
    if not path.is_file():
        raise ValueError("没有收到这个文件，或已超过一天。请重新提交。")
    data = path.read_bytes()
    if f.digest(data) != sha:
        raise ValueError("传输不完整，请重新提交这个文件。")
    return data


def drop(ticket):
    try:
        _place(ticket).unlink(missing_ok=True)
    except OSError:
        pass


def save(root, path, expected, ticket, sha, stage=False):
    target = f.check(root, path)
    data = body(ticket, sha)
    old = None
    if expected != "new":
        old = fmt.raw(target)
        if f.digest(old) != expected:
            raise f.access.Refusal("changed", "内容冲突（conflict）：原件在取出副本之后被改过，这次没有保存，别处的改动都在。", "重新取一份副本，在新内容上修改。")
    elif target.exists():
        raise ValueError("这个位置已经有同名文件。请换一个名字，或先取出原文件再修改。")
    f.access.no_program(target.name)
    examine(data, target.suffix.lower(), old, target.name)
    if old == data:
        drop(ticket)
        return dict(sha256=expected, unchanged=True)
    if stage or _review_only(target):
        if old is None:
            raise ValueError("先审阅的项目不能直接新建文件。请机主在 Windows 先关闭「先审阅」。")
        return dict(staged=ticket, sha256=sha, hint="原件没有改动。请把同一批文件一起用 review_changes(action='preview') 提交，每项填 path、expected、copy 和 copy_sha256。")
    result = f.commit(root, path, data, expected, edited=True, whole=True)
    drop(ticket)
    if old is not None:
        seen = compare(old, data, target.suffix.lower())
        result.update({k: seen[k] for k in ("summary", "missing") if seen[k]})
        if seen["missing"]:
            result["hint"] = "新版本比原件少了这些内容。如果用户没有要求删除，请用 restore_file 还原，再在原件的副本上修改。"
    return result


def _review_only(target):
    import grants
    if not f.places.inside(target):
        return False
    name = f.rel(target).parts[0]
    root = f.places.root(name) or f.PROJECTS/name
    return name != "工作台源码" and grants.review_only(root)


# ---------- checks ----------
RISKY = re.compile(r"(?<![A-Z.])(WEBSERVICE|IMAGE|RTD|DDE|CALL|REGISTER\.ID|EXEC)\s*\(|\|\s*'?[^'|]*'?!", re.I)
FIELDS = re.compile(r"\b(DDE|DDEAUTO|INCLUDEPICTURE|INCLUDETEXT|IMPORT|LINK|DATABASE)\b", re.I)


def _parts(z):
    """Every piece of text, also in headers, footers, notes and comments."""
    for part in z.namelist():
        if part.endswith(".xml") and part.startswith(("word/", "xl/", "ppt/")):
            for node in fmt.xml(z, part).iter("{*}p", "{*}si", "{*}is", "{*}comment"):
                yield part, fmt.content(node)


def plain(data, ext, name=""):
    """Refuses a file with something in it that has to stay on Windows."""
    if ext in fmt.OFFICE:
        with fmt.package(data) as z:
            rows, seen = [(key, value) for key, value, *_ in fmt.office(z, ext)], list(_parts(z))
        if f.access.mask_rows(rows)[1] or any(f.access.mask(value, "x.md")[1] for _, value in seen):
            raise f.access.Refusal("hidden-part", "文件里有像密码或密钥的敏感文字，不能整份交接。", "用 read_file 查看（敏感处会遮住），用 edit_file 改其余部分，"+f.access.OWNER)
    elif ext == ".pdf":
        from pypdf import PdfReader
        try:
            pages = PdfReader(io.BytesIO(data), strict=False).pages
            text = "\n".join(page.extract_text() or "" for page in pages) if len(pages) <= 200 else None
        except Exception:
            raise ValueError("PDF 无法读取或已加密。") from None
        if text is None:
            raise ValueError("PDF 超过 200 页，请用 read_file 按页读取。")
        if f.access.scan(text, "x.md"):
            raise f.access.Refusal("hidden-part", "PDF 里有像密码或密钥的敏感文字，不能整份交接。", "用 read_file 按页查看，"+f.access.OWNER)
    elif ext not in fmt.IMAGES:
        f.access.whole_file(data, name)


def outside(z):
    """What Office would load, start or connect to by itself when it opens the file."""
    found = set()
    for name in z.namelist():
        low = name.lower()
        if low.endswith(".rels"):
            for link in fmt.xml(z, name):
                if link.get("TargetMode") == "External" and not link.get("Type", "").endswith("/hyperlink"):
                    found.add("外部链接 "+link.get("Target", "")[:80])
        elif re.search(r"activex|oleobject|externallinks/|querytables/|customui|xl/connections\.xml|attachedtoolbars", low) or (
                "/embeddings/" in low and not low.endswith((".xlsx", ".docx", ".pptx"))) or low.endswith((".exe", ".dll", ".vbs", ".js", ".hta", ".scr")):
            found.add("嵌入内容 "+name)
        elif low.startswith("word/") and low.endswith(".xml"):
            codes = "".join(t.text or "" for t in fmt.xml(z, name).iter("{*}instrText"))+" ".join(t.get(k) for t in fmt.xml(z, name).iter("{*}fldSimple") for k in t.keys() if k.endswith("instr"))
            found.update("自动更新字段 "+m[0].upper() for m in FIELDS.finditer(codes))
        elif low.startswith("xl/") and low.endswith(".xml") and ("worksheets/" in low or low == "xl/workbook.xml"):
            tree = fmt.xml(z, name)
            for node in (*tree.iter("{*}f"), *tree.iter("{*}definedName")):
                if RISKY.search(node.text or ""):
                    found.add("联网或调用程序的公式 "+(node.text or "")[:60])
    return found


def broken(z):
    """Links to parts that are not in the file. Office would call such a file damaged."""
    names = {n.lower().lstrip("/") for n in z.namelist()}
    found = set()
    for name in z.namelist():
        if not name.endswith(".rels"):
            continue
        folder = name.rsplit("_rels/", 1)[0]
        for link in fmt.xml(z, name):
            target = link.get("Target", "").split("#")[0]
            if link.get("TargetMode") == "External" or not target or link.get("Type", "").endswith("/hyperlink"):
                continue
            path = []
            for piece in (target[1:] if target.startswith("/") else folder+target).split("/"):
                if piece == "..":
                    path[-1:] = []
                elif piece not in ("", "."):
                    path.append(piece)
            if "/".join(path).lower() not in names:
                found.add("/".join(path))
    return found


def examine(data, ext, old=None, name=""):
    """Raises when the new version is damaged, of another kind, or would reach outside when it is opened."""
    if len(data) > fmt.MAX or not data:
        raise ValueError("文件是空的或超过 32 MiB。")
    if ext not in fmt.BINARY:
        text = f.access.readable(data)
        if text is not None:
            before = f.access.readable(old) if old is not None else None
            f.access.accept(text, name, before or "")
            if before is not None:
                f.access.kept(before, text, name)
        return
    if ext in fmt.OFFICE:
        main = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml", ".pptx": "ppt/presentation.xml"}[ext]
        try:
            with fmt.package(data) as z:
                if z.testzip() or main not in z.namelist() or "[Content_Types].xml" not in z.namelist():
                    raise ValueError("damaged")
                rows = [(key, value) for key, value, *_ in fmt.office(z, ext)]
                for _, value in (*rows, *_parts(z)):
                    f.access.accept(value, "x.md")
                if old is not None:
                    with fmt.package(old) as was:
                        f.access.kept_rows([(key, value) for key, value, *_ in fmt.office(was, ext)], rows)
                lost, risk = broken(z), outside(z)
        except f.access.Refusal:
            raise
        except ValueError as error:
            if re.search(r"[\u4e00-\u9fff]", str(error)):
                raise
            raise ValueError("新版本不是完整的普通 "+ext[1:].upper()+" 文件，或含有宏、签名、加密，没有保存。") from None
        except Exception:
            raise ValueError("新版本无法读取，没有保存。") from None
        if old is not None:
            try:
                with fmt.package(old) as z:
                    lost -= broken(z)
                    risk -= outside(z)
            except Exception:
                pass
        if lost:
            raise ValueError("新版本不完整，缺少 "+"、".join(sorted(lost)[:3])+"，没有保存。")
        if risk:
            raise ValueError("新版本多了打开时会自动联网或运行的内容，没有保存："+"、".join(sorted(risk)[:3]))
        return
    if ext in fmt.IMAGES:
        try:
            with fmt.Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP", "BMP", "TIFF"]) as im:
                kind = {"JPEG": {".jpg", ".jpeg"}, "TIFF": {".tif", ".tiff"}}.get(im.format, {"."+im.format.lower()})
                im.verify()
        except Exception:
            raise ValueError("图片无法读取，没有保存。") from None
        if ext not in kind:
            raise ValueError("图片格式和扩展名不一致，没有保存。")
        return
    if ext == ".pdf":
        return _pdf(data, old)


def _pdf(data, old):
    from pypdf import PdfReader

    def active(raw):
        reader = PdfReader(io.BytesIO(raw), strict=False)
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError
        found, seen, todo = set(), set(), [reader.trailer]
        while todo:
            item = todo.pop()
            if hasattr(item, "get_object"):
                mark = getattr(item, "idnum", None)
                if mark is not None:
                    if mark in seen:
                        continue
                    seen.add(mark)
                item = item.get_object()
            if len(seen) > 200000:
                raise ValueError
            if isinstance(item, dict):
                found.update(k for k in item if k in ("/JS", "/JavaScript", "/Launch", "/EmbeddedFiles", "/AA", "/XFA"))
                if item.get("/S") in ("/Launch", "/JavaScript"):
                    found.add(str(item.get("/S")))
                todo.extend(dict.values(item))
            elif isinstance(item, list):
                todo.extend(list.__iter__(item))
        return found
    try:
        more = active(data)
        if more and old is not None:
            more -= active(old)
    except Exception:
        raise ValueError("PDF 无法读取或已加密，没有保存。") from None
    if more:
        raise ValueError("PDF 里有会自动运行的内容，没有保存。")


# ---------- what is different ----------
def _facts(z, ext):
    names = z.namelist()
    def count(tags, parts):
        n = dict.fromkeys(tags, 0)
        for name in parts:
            for node in fmt.xml(z, name).iter():
                kind = fmt.local(node)
                if kind in n:
                    n[kind] += 1
        return n
    if ext == ".docx":
        n = count(("tbl", "footnoteReference", "commentReference", "hyperlink", "blip", "chart"), ["word/document.xml"])
        head = sum(1 for x in names if re.fullmatch(r"word/(header|footer)\d*\.xml", x))
        return {"表格": n["tbl"], "图片": n["blip"], "图表": n["chart"], "脚注": n["footnoteReference"], "批注": n["commentReference"], "链接": n["hyperlink"], "页眉页脚": head}
    if ext == ".xlsx":
        parts = [x for x in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", x)]
        n = count(("f", "mergeCell", "conditionalFormatting", "dataValidation"), parts)
        pictures = sum(1 for x in names if x.startswith("xl/media/"))
        return {"工作表": sum(1 for _ in fmt.xml(z, "xl/workbook.xml").iter("{*}sheet")), "公式": n["f"], "合并单元格": n["mergeCell"], "条件格式": n["conditionalFormatting"],
                "下拉和输入限制": n["dataValidation"], "图片": pictures, "图表": sum(1 for x in names if re.fullmatch(r"xl/charts/chart\d+\.xml", x)),
                "透视表": sum(1 for x in names if re.fullmatch(r"xl/pivotTables/pivotTable\d+\.xml", x)), "批注": sum(1 for x in names if re.fullmatch(r"xl/comments\d*\.xml|xl/comments/.*\.xml", x))}
    parts = [x for x in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", x)]
    n = count(("pic", "tbl", "timing", "transition"), parts)
    return {"幻灯片": len(parts), "图片": n["pic"], "表格": n["tbl"], "图表": sum(1 for x in names if re.fullmatch(r"ppt/charts/chart\d+\.xml", x)),
            "备注页": sum(1 for x in names if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", x)), "动画": n["timing"], "切换效果": n["transition"]}


def _text(data, ext):
    if ext in f.TEXT:
        return [(str(i), line) for i, line in enumerate(data.decode("utf-8-sig").splitlines(), 1)]
    with fmt.package(data) as z:
        return [(key, value) for key, value, *_ in fmt.office(z, ext)]


def _spots(old, new, ext):
    """(place, before, after) in reading order. None stands for nothing there."""
    if ext == ".xlsx":
        a, b = dict(old), dict(new)
        for key in dict.fromkeys([*a, *b]):
            if a.get(key) != b.get(key):
                yield key, a.get(key), b.get(key), key in b
        return
    head = 0
    while head < min(len(old), len(new)) and old[head][1] == new[head][1]:
        head += 1
    tail = 0
    while tail < min(len(old), len(new))-head and old[-tail-1][1] == new[-tail-1][1]:
        tail += 1
    a, b = old[head:len(old)-tail], new[head:len(new)-tail]
    if len(a)*len(b) > 4000000:
        steps = [("replace", 0, len(a), 0, len(b))]
    else:
        steps = difflib.SequenceMatcher(None, [v for _, v in a], [v for _, v in b], autojunk=False).get_opcodes()
    for tag, i, j, k, l in steps:
        if tag == "equal":
            continue
        for n in range(max(j-i, l-k)):
            x = a[i+n] if n < j-i else None
            y = b[k+n] if n < l-k else None
            yield (y or x)[0], x and x[1], y and y[1], y is not None


def compare(old, new, ext):
    """For the owner: every changed text up to a limit, and what the new version no longer has."""
    result = dict(changes=[], total=0, missing="", summary="")
    if ext not in f.TEXT|fmt.OFFICE:
        result["summary"] = "整份文件已更换"
        return result
    import review_batches
    for key, before, after, fresh in _spots(_text(old, ext), _text(new, ext), ext):
        result["total"] += 1
        if len(result["changes"]) < SHOWN:
            result["changes"].append(dict(position=review_batches._position(new if fresh else old, ext, key), count=1,
                                          before=_short(before), after=_short(after)))
    notes = []
    if ext in fmt.OFFICE:
        with fmt.package(old) as a, fmt.package(new) as b:
            was, now = _facts(a, ext), _facts(b, ext)
            result["missing"] = "、".join(f"{k} {was[k]-now[k]} 个" for k in was if now[k] < was[k])
            more = "、".join(f"{k} {now[k]-was[k]} 个" for k in was if now[k] > was[k])
            if more:
                notes.append("多了 "+more)
            media = [{n.filename.rsplit("/", 1)[-1]: n.CRC for n in z.infolist() if "/media/" in n.filename} for z in (a, b)]
            if not result["missing"] and not more and sorted(media[0].values()) != sorted(media[1].values()):
                notes.append("换了图片")
    result["summary"] = "，".join([f"{result['total']} 处文字不同" if result["total"] else "文字没有变化，改动在格式、图片或版式"]+notes)
    return result


def _short(text):
    return "" if text is None else text if len(text) <= 1200 else text[:1200]+"…"
