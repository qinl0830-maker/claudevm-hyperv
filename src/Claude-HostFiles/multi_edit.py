"""Literal replacements. No shell, macros, networking or access to file names."""
import re
from lxml import etree as ET
import formats as fmt

MAX_HITS = 80

def _replace_runs(node, old, new, wanted):
    unsafe={"fld","fldChar","instrText","fldSimple","del","ins","moveFrom","moveTo","vanish","webHidden","hyperlink","sdt","sdtContent"}
    if any(isinstance(n.tag,str) and ET.QName(n).localname in unsafe for n in node.iter()) or any(
            ET.QName(parent).localname in unsafe for parent in node.iterancestors()):
        raise ValueError("段落含修订、隐藏文本、链接或字段，请单独处理。")
    fmt.swap(node,old,new)
    if fmt.content(node)!=wanted:
        raise ValueError("无法核对替换后的文字，没有改动。")

def _text_cell(tree,node,cache):
    if node.find("{*}f") is not None or node.get("t") not in ("s","inlineStr"):
        return False
    ref=re.fullmatch(r"([A-Z]{1,3})[1-9][0-9]{0,6}",node.get("r",""))
    if not ref:
        raise ValueError("无效单元格位置。")
    column=0
    for c in ref[1]:
        column=column*26+ord(c)-64
    if tree not in cache:
        cache[tree]=[(int(col.get("min")),int(col.get("max"))) for col in tree.iter("{*}col")
                     if col.get("hidden","").lower() in ("1","true")]
    return not any(lo<=column<=hi for lo,hi in cache[tree])

def suggest(data, ext, old, new, groups=None, keys=None):
    if not old.strip() or not new.strip() or old==new or max(len(old),len(new))>512 or any(c in old+new for c in "\n\r\t"):
        raise ValueError("请填写两段不同的单行文字，分别不超过 512 个字符。")
    fmt.access.accept(new,"x.md",old)
    changes=[]
    total=0
    ordinal=0
    def include(key):
        nonlocal ordinal
        ordinal+=1
        return (groups is None or ordinal-1 in groups) and (keys is None or key in keys)
    def record(key, text):
        nonlocal total
        count=text.count(old)
        total+=count
        if total>MAX_HITS:
            raise ValueError("单份文件超过 80 处，请缩小查找范围。")
        after=text.replace(old,new)
        if max(len(text),len(after))>1800:
            raise ValueError("命中片段过长。")
        fmt.access.fragment(text)
        changes.append(dict(key=key,before=text,after=after,count=count))
        return after
    if ext not in fmt.OFFICE:
        if len(data)>256*1024 or fmt.access.readable(data) is None or "\ufeff" in old+new or any(c in old+new for c in "\x85\u2028\u2029"):
            raise ValueError("文本超过 256 KB，或不是 UTF-8 文字。")
        # Keep the original BOM and mixed line endings byte for byte.
        lines=data.decode("utf-8-sig").splitlines(keepends=True)
        for n,raw in enumerate(lines,1):
            line=raw.rstrip("\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029")
            if old in line and include(n):
                lines[n-1]=record(n,line)+raw[len(line):]
        if not changes:
            raise ValueError("未找到完全一致的原文。")
        result=(b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b"")+"".join(lines).encode()
        fmt.access.kept(data.decode("utf-8-sig"),result.decode("utf-8-sig"))
        if (len(result)>256*1024 or
                (groups is None and data.count(old.encode())!=total)):
            raise ValueError("文本替换结果不符合预期。")
        return result,changes
    with fmt.package(data) as z:
        if ext==".docx" and "word/settings.xml" in z.namelist() and fmt.xml(z,"word/settings.xml").find(".//{*}trackRevisions") is not None:
            raise ValueError("文档启用了修订，请在 Word 中核对。")
        trees={}
        cache={}
        expected={}
        for key,value,part,tree,node in fmt.office(z,ext):
            if old not in value:
                continue
            if ext==".pptx" and tree.get("show","").lower() in ("0","false"):
                continue
            if ext==".xlsx" and not _text_cell(tree,node,cache):
                continue
            if not include(key):
                continue
            if key in expected:
                raise ValueError("文档位置重复，无法核对。")
            wanted=record(key,value)
            if ext==".xlsx":
                fmt.write_cell(z,node,value,old,new)
            else:
                _replace_runs(node,old,new,wanted)
            trees[part]=tree
            expected[key]=wanted
        if not changes:
            raise ValueError("未找到完全一致的原文。")
        if ext==".xlsx":
            fmt.recalculate(z,trees)
        result=fmt.save(z,trees)
    with fmt.package(result) as check:
        rows=[(k,v) for k,v,*_ in fmt.office(check,ext)]
        seen=[row for row in rows if row[0] in expected]
        if check.testzip() or len(seen)!=len(expected) or dict(seen)!=expected:
            raise ValueError("无法核对修改后的所有位置。")
    with fmt.package(data) as first:
        fmt.access.kept_rows([(k,v) for k,v,*_ in fmt.office(first,ext)],rows)
    return result,changes
