"""A private local journal. The guest API can only stage and inspect suggestions."""
import contextlib
import json
import msvcrt
import os
import re
import stat
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path
from lxml import etree as ET

import files as f
import grants

MIB = 1024 * 1024
LIMIT = 12
EDITS = 60 # in one batch, for all files together
WAIT = 12 # seconds another session waits for its turn before it is told to come back
_LOCK = threading.Lock()
CLOSED = {"cancelled", "restored", "applied", "skipped"}
ID = re.compile(r"^[a-f0-9]{32}$")


def _store():
    return f.policy.local(f.BASE/"review-store")


def _owner_first(store, stop):
    """The window holds owner.next while it waits for its turn. Without this, sessions that keep writing would never let it in."""
    with f.policy.local(store/"owner.next").open("a+b") as stream:
        while time.monotonic()<stop:
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                time.sleep(.01)
                continue
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            return


@contextlib.contextmanager
def exclusive():
    """The local window and the bridge run in different processes. No stale sentinel."""
    stop = time.monotonic()+WAIT
    if not _LOCK.acquire(timeout=WAIT):
        raise ValueError("项目正忙。请稍后查状态，不要重复写入。")
    try:
        store = _store()
        store.mkdir(parents=True, exist_ok=True)
        gate = f.policy.local(store/"owner.lock")
        _owner_first(store, stop)
        with gate.open("a+b") as stream:
            if os.fstat(stream.fileno()).st_nlink != 1:
                raise ValueError("审阅目录异常。")
            while True:
                stream.seek(0)
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic()>stop:
                        raise ValueError("项目与改动正忙。请稍后查状态，不要重复写入。") from None
                time.sleep(.03)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        _LOCK.release()


def _id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("无效审阅编号。")
    return value


def _folder(bid):
    return f.policy.local(_store()/_id(bid))


def _put(path, data):
    with f.policy.local(path).open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _save(doc):
    dest = _folder(doc["batch_id"])/"journal.json"
    tmp = dest.with_name(uuid.uuid4().hex+".tmp")
    doc["revision"] = doc.get("revision",0)+1
    encoded = json.dumps(doc, ensure_ascii=False, separators=(",",":")).encode("utf-8")
    if len(encoded)>2*MIB:
        raise ValueError("审阅记录过大。")
    _put(tmp, encoded)
    os.replace(tmp, f.policy.local(dest))


def _read(bid):
    path = f.policy.local(_folder(bid)/"journal.json")
    if path.stat().st_size>2*MIB or path.stat().st_nlink != 1:
        raise ValueError("审阅记录异常。")
    doc = json.loads(path.read_bytes())
    if doc.get("batch_id") != bid or doc.get("format") != 1:
        raise ValueError("审阅记录与目录不匹配。")
    return doc


def _history():
    for d in _store().iterdir():
        if ID.fullmatch(d.name):
            yield _read(d.name)


def _key(path):
    return os.path.normcase(str(path))


def _reserved():
    return {_key(f.PROJECTS/row["path"]) for doc in _history() if doc["state"] not in CLOSED
            for row in doc["files"] if row["state"] not in ("skipped", "excluded")}


@contextlib.contextmanager
def _command_gate(ref):
    """One byte per project, locked while a host command runs there. Windows frees it if the program ends."""
    gate = f.policy.local(_store()/(ref+".run"))
    with gate.open("a+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("这个项目正在运行本机命令。请等它结束后再继续。") from None
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def no_pending(root):
    """A host command may change any file of its project, so an open review there comes first."""
    own = _key(f.PROJECTS/f.name_of(root))+os.sep
    if any(key.startswith(own) for key in _reserved()):
        raise ValueError("这个项目有修改在等确认。请机主先在 Windows「项目与改动」中处理。")


@contextlib.contextmanager
def command(root):
    """Held while a host command runs. Reviews of this project wait, all other projects keep working."""
    with contextlib.ExitStack() as held:
        with exclusive():
            no_pending(root)
            held.enter_context(_command_gate(grants.record(root).stem))
        yield


@contextlib.contextmanager
def direct(path=None):
    with exclusive():
        if path is not None:
            known=f.rel(path)
            name=known.parts[0]
            root=f.places.root(name) or f.PROJECTS/name
            try:
                root.lstat()
            except FileNotFoundError:
                pass
            else:
                if name!="工作台源码" and grants.review_only(root):
                    raise ValueError("此项目要求先审阅。请用 review_changes(action='preview') 提交已有文件的修改，再由机主在 Windows 确认。禁止直接改写、建目录或还原。")
        reserved = _reserved()
        if (path is None and reserved) or (path is not None and _key(f.PROJECTS/known) in reserved):
            raise ValueError("文件正在审阅。请机主在 Windows「项目与改动」中处理当前批次。")
        yield


def _project(name):
    if not isinstance(name,str) or not name or "/" in name or "\\" in name:
        raise ValueError("请选择一个普通项目。")
    root = f.check(f.PROJECTS, name, True)
    return grants.record(root).stem


def _valid_path(name, rel):
    if not isinstance(rel,str) or not rel.startswith(name + "/"):
        raise ValueError("请用项目名开头的相对路径。")
    return f.check(f.PROJECTS, rel)


def _position(data, ext, target):
    if ext in f.TEXT:
        return f"文本 · 第 {target} 行"
    if ext == ".docx":
        return "Word · 第 "+target.split(":p")[1]+" 段"
    if ext == ".xlsx":
        return "Excel · "+target
    slide, para = target.split(":p")
    # slideN.xml can be moved in a deck. Use the presentation relationship order.
    with f.fmt.package(data) as z:
        rel = f.fmt.xml(z, "ppt/_rels/presentation.xml.rels")
        ids = {r.get("Id") for r in rel if r.get("Target","") in
               ("slides/"+slide+".xml","/ppt/slides/"+slide+".xml")}
        order = f.fmt.xml(z, "ppt/presentation.xml").iter("{*}sldId")
        rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        pages = [n for n,node in enumerate(order, 1) if node.get(rid) in ids]
    if len(pages)!=1:
        raise ValueError("无法核对幻灯片页码。")
    return f"PowerPoint · 第 {pages[0]} 页 · 第 {para} 段"


def _show(text):
    if len(text.encode())>12000:
        raise ValueError("片段过长，请分成几处修改。")
    return f.access.fragment(text)


def _say(error, other):
    """Reasons written for people are passed on. Everything else gets a general one."""
    return str(error) if type(error) in (ValueError,f.access.Refusal) and re.search(r"[\u4e00-\u9fff]",str(error)) else other


def _unique(text, part):
    first = text.find(part)
    return first >= 0 and first == text.rfind(part)


def _suggest(path, data, change, groups=None):
    old, new = change["old"], change["new"]
    if not old or old == new:
        raise ValueError("请提供有效且不同的原文和新文本。")
    f.access.accept(new,path.name,old)
    ext = path.suffix.lower()
    if change.get("target")=="*":
        if ext in f.fmt.BINARY-f.fmt.OFFICE:
            raise ValueError("此文件类型不能批量替换。")
        import multi_edit
        changed, changes = multi_edit.suggest(data,ext,old,new,groups)
        for item in changes:
            item["position"] = _position(data,ext,item.pop("key"))
        if len(json.dumps(changes,ensure_ascii=False).encode())>56*1024:
            raise ValueError("修改预览过长，请缩小查找范围。")
        n=sum(x["count"] for x in changes)
        return changed, dict(changes=changes,occurrences=n,match=old,replacement=new,position=f"共 {n} 处")
    if ext in f.fmt.OFFICE:
        key = change.get("target","")
        with f.fmt.package(data) as z:
            entries = ((value,node) for ident,value,_,_,node in f.fmt.office(z,ext) if ident==key)
            entry = next(entries,None)
            if not entry or next(entries,None):
                raise ValueError("目标不存在或不唯一。")
            current, node = entry
            if ext==".xlsx" and node.find("{*}f") is not None:
                raise ValueError("公式单元格只读。")
            if not _unique(current,old):
                raise ValueError("目标内没有唯一匹配的原文。")
        before = _show(current)
        after = _show(current.replace(old,new,1))
        position = _position(data,ext,key)
        try:
            changed = f.fmt.replace(data,ext,key,old,new)
        except ValueError as error:
            raise ValueError(_say(error,"文字跨样式、单元格类型不支持或回读校验失败。")) from None
    elif ext not in f.fmt.BINARY:
        if len(data)>f.LIMIT or f.access.readable(data) is None or not _unique(data,old.encode()):
            raise ValueError("文本超过 256 KB、不是 UTF-8，或原文匹配不唯一。")
        idx = data.index(old.encode())
        position = f"文本 · 第 {1+data[:idx].count(bytes([10]))} 行"
        before, after = _show(old), _show(new)
        changed = data.replace(old.encode(),new.encode(),1)
        if len(changed)>f.LIMIT:
            raise ValueError("修改后的文本超过 256 KB。")
        f.access.kept(data.decode("utf8"),changed.decode("utf8"),path.name)
    else:
        raise ValueError("仅支持 DOCX、XLSX、PPTX 和允许的 UTF-8 文本。")
    return changed, dict(before=before,after=after,position=position)


def _combine(path, data, edits, keys=None):
    """Several edits of one file. What touches the same paragraph or cell is shown, and chosen, as one place.

    keys limits the work to the places the owner ticked."""
    ext = path.suffix.lower()
    if len(edits)>EDITS or any(not e["old"] or e["old"]==e["new"] for e in edits):
        raise ValueError("请提供有效且不同的原文和新文本。")
    for e in edits:
        f.access.accept(e["new"],path.name,e["old"])
    places = {}
    if ext not in f.fmt.BINARY:
        if len(data)>f.LIMIT or f.access.readable(data) is None:
            raise ValueError("文本超过 256 KB，或不是 UTF-8 文字。")
        original = data.decode("utf8")
        spans = []
        for n,edit in enumerate(edits):
            old, at, found = edit["old"].encode(), 0, []
            while (at := data.find(old,at))>=0:
                found.append(at)
                at += len(old)
            if not found or (edit.get("target")!="*" and not _unique(data,old)):
                raise ValueError(f"第 {n+1} 条修改的原文没有找到或不唯一。")
            spans += [(at,at+len(old),n) for at in found]
            places[str(n)] = dict(position=f"文本 · 第 {1+data[:found[0]].count(b'\n')} 行",before=_show(edit["old"]),after=_show(edit["new"]),count=len(found),at=found[0])
        spans.sort()
        if any(a[1]>b[0] for a,b in zip(spans,spans[1:])):
            raise ValueError("有两条修改涉及同一段文字，请合并成一条。")
        out, last = [], 0
        for start,end,n in spans:
            if keys is None or str(n) in keys:
                out += [data[last:start],edits[n]["new"].encode()]
                last = end
        data = b"".join(out)+data[last:]
        if len(data)>f.LIMIT:
            raise ValueError("修改后的文本超过 256 KB。")
        f.access.kept(original,data.decode("utf8"),path.name)
        places = {k:v for k,v in sorted(places.items(),key=lambda item:item[1].pop("at")) if keys is None or k in keys}
    elif ext in f.fmt.OFFICE:
        with f.fmt.package(data) as z:
            order = {key:n for n,(key,*_) in enumerate(f.fmt.office(z,ext))}
        for n,edit in enumerate(edits):
            target = edit.get("target","")
            try:
                if target=="*":
                    import multi_edit
                    data, found = multi_edit.suggest(data,ext,edit["old"],edit["new"],keys=keys)
                elif keys is not None and target not in keys:
                    continue
                else:
                    data, view = _suggest(path,data,edit)
                    found = [dict(key=target,before=view["before"],after=view["after"],count=1)]
            except ValueError as error:
                if keys is not None and str(error)=="未找到完全一致的原文。":
                    continue # every place of this edit was left out
                raise ValueError(f"第 {n+1} 条修改："+_say(error,"没有办到，请检查位置和原文。")) from None
            for item in found:
                place = places.setdefault(item["key"],dict(before=item["before"],count=0))
                place.update(after=item["after"],count=place["count"]+item["count"])
        places = {k:dict(position=_position(data,ext,k),**places[k]) for k in sorted(places,key=order.__getitem__) if places[k]["before"]!=places[k]["after"]}
    else:
        raise ValueError("仅支持 DOCX、XLSX、PPTX 和允许的 UTF-8 文本。")
    if not places:
        raise ValueError("这些修改互相抵消，没有内容需要保存。")
    changes = list(places.values())
    if len(json.dumps(changes,ensure_ascii=False).encode())>56*1024:
        raise ValueError("修改预览过长，请分成两批。")
    n = sum(place["count"] for place in changes)
    return data, dict(changes=changes,keys=list(places),edits=[{k:e.get(k,"") for k in ("old","new","target")} for e in edits],
                      occurrences=n,position=f"共 {n} 处")


def _whole(path, data, change):
    """A complete new version that Claude made from a copy. It can only be saved as a whole."""
    import copies
    ext = path.suffix.lower()
    new = copies.body(change["copy"],change["copy_sha256"])
    copies.examine(new,ext,data,path.name)
    if new==data:
        raise ValueError("新版本和原件完全相同。")
    seen = copies.compare(data,new,ext)
    more = seen["total"]-len(seen["changes"])
    return new, dict(whole=True,changes=seen["changes"],occurrences=max(1,seen["total"]),position="整份新版本 · "+seen["summary"],
                     missing=seen["missing"],note=f"这里显示前 {len(seen['changes'])} 处，另有 {more} 处。可以打开新版本查看全部。" if more else "")


def _public(doc):
    view = {k:doc[k] for k in ("batch_id","project","state","created","revision","notice") if k in doc}
    view["files"] = [{k:r[k] for k in ("path","state","position","before","after","reason","selected","occurrences","changes","match","replacement","whole","missing","note")
                      if k in r} for r in doc["files"]]
    return view


def _preview(project, ref, edits):
    if not isinstance(edits,list) or not 1<=len(edits)<=EDITS:
        raise ValueError(f"每批提交 1 至 {EDITS} 条修改。")
    pending = [d for d in _history() if d["state"] not in CLOSED]
    if len(pending)>=8:
        raise ValueError("请先在本机处理已有审阅批次。")
    reserved = _reserved()
    bid = uuid.uuid4().hex
    doc = dict(format=1,batch_id=bid,project=project,ref=ref,created=time.strftime("%Y-%m-%d %H:%M:%S"),
               state="ready",files=[],notice="原件尚未改动。请在 Windows 的「项目与改动」中勾选并确认。")
    groups, blobs, total = {}, [], 0
    for change in edits:
        need = ("path","expected","copy","copy_sha256") if isinstance(change,dict) and "copy" in change else ("path","expected","old","new")
        if (not isinstance(change,dict) or set(change)-{*need,"target"} or not all(isinstance(change.get(k),str) for k in need)
                or not isinstance(change.get("target",""),str) or len(change["path"])>1024):
            raise ValueError("建议需要相对路径、原文件摘要、原文和修改文本，整份新版本则需要 copy 和 copy_sha256。")
        rel = change["path"].replace("\\","/")
        if not rel.startswith(project+"/"):
            raise ValueError("每批仅可审阅一个项目。")
        place = _key(f.PROJECTS/rel)
        if place in reserved:
            raise ValueError("「"+Path(rel).name+"」已有待处理的审阅。请机主先处理那一批。")
        groups.setdefault(place,(rel,[]))[1].append(change)
    if len(groups)>LIMIT:
        raise ValueError("每批选择 1 至 12 份文件。")
    for index, (rel, changes) in enumerate(groups.values()):
        row = dict(path=rel,state="skipped")
        doc["files"].append(row)
        try:
            if Path(rel).suffix.lower() in {".docm",".xlsm",".pptm"}:
                raise ValueError("宏文档不支持修改。")
            path = _valid_path(project,rel)
            if path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                raise ValueError("文件为只读。")
            data = f.fmt.raw(path)
            if any(change["expected"]!=f.digest(data) for change in changes):
                raise ValueError("版本已变化。请重新读取文件。")
            if any("copy" in change for change in changes):
                if len(changes)>1:
                    raise ValueError("同一份文件不能既交整份新版本又逐处修改。")
                updated, fields = _whole(path, data, changes[0])
            else:
                updated, fields = _suggest(path, data, changes[0]) if len(changes)==1 else _combine(path, data, changes)
            if path.suffix.lower()==".xlsx" and not fields.get("note") and not fields.get("whole") and _recalculated(updated):
                fields["note"] = "合计等公式的结果会在 Excel 或 WPS 打开时重新计算。"
        except (ValueError, OSError, LookupError, zipfile.BadZipFile, ET.XMLSyntaxError, TypeError) as e:
            row["reason"] = _say(e,"不支持该文件或路径，请检查格式、签名、访问权限和大小。")
            continue
        total += len(data) + len(updated)
        if total>64*MIB:
            raise ValueError("本批原件及副本合计超过 64 MiB，请分批。")
        row.update(fields, state="ready", original=f.digest(data), proposed=f.digest(updated))
        blobs.append((index,data,updated))
    if not blobs:
        doc.update(state="skipped", notice="没有可写回的建议。请核对各文件原因。")
    if _project(project)!=ref:
        raise ValueError("项目已更换。")
    # Publish the complete journal at once. Orphan staging folders never claim files.
    stage = f.policy.local(_store()/("stage-"+bid))
    stage.mkdir()
    for i,old,new in blobs:
        _put(stage/f"{i}.original",old)
        _put(stage/f"{i}.proposed",new)
    doc["revision"] = 1
    _put(stage/"journal.json",json.dumps(doc,ensure_ascii=False).encode("utf-8"))
    stage.rename(_folder(bid))
    for change in edits:
        if "copy" in change:
            import copies
            copies.drop(change["copy"])
    return _public(doc)


def _recalculated(data):
    with f.fmt.package(data) as z:
        return b"fullCalcOnLoad" in z.read("xl/workbook.xml")


def guest(action, project, edits=None, batch_id=None):
    if action not in ("preview","recent","status"):
        raise ValueError("仅支持预览和查询。写回与撤销只能在 Windows 窗口确认。")
    with exclusive():
        ref = _project(project)
        if action=="preview":
            return _preview(project,ref,edits)
        if action=="recent":
            rows = [{k:d[k] for k in ("batch_id","created","state")} for d in _history() if d["ref"]==ref]
            return {"batches":sorted(rows,key=lambda x:x["created"],reverse=True)[:12]}
        doc = _read(batch_id)
        if doc["ref"]!=ref:
            raise ValueError("项目或审阅编号不匹配。")
        result = _public(doc)
        # Never return historic text after a folder or document has been replaced.
        for row in result["files"]:
            row.pop("before",None)
            row.pop("after",None)
            row.pop("changes",None)
            row.pop("match",None)
            row.pop("replacement",None)
        return result


def _blob(doc,index,label):
    name=f"{index}.{label}"
    row=doc["files"][index]
    if label=="proposed" and row.get("partial"):
        if not re.fullmatch(r"[0-9a-f]{64}",row["proposed"]):
            raise ValueError("建议摘要异常。")
        name+="-"+row["proposed"]
    data = f.fmt.raw(_folder(doc["batch_id"])/name)
    if f.digest(data)!=doc["files"][index][label]:
        raise ValueError("备份或建议校验失败。")
    return data


def _check_writable(path):
    """Test Windows sharing and ACLs without opening the target for truncation."""
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32",use_last_error=True)
    op = kernel.CreateFileW
    op.argtypes = (wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                   wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE)
    op.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    handle = op(str(path),0xC0010000,7,None,3,0x80,None)
    if handle == wintypes.HANDLE(-1).value:
        raise PermissionError("文件被占用、只读或缺少替换权限。")
    close(handle)


def _path(doc,i):
    if _project(doc["project"])!=doc["ref"]:
        raise ValueError("项目目录已更换。")
    return _valid_path(doc["project"],doc["files"][i]["path"])


def _preflight(doc, indices, current):
    ok = True
    held = _reserved() if current=="proposed" or doc["state"]=="restored" else set()
    for index in indices:
        row = doc["files"][index]
        row.pop("reason",None)
        try:
            path = _path(doc,index)
            if _key(f.PROJECTS/row["path"]) in held:
                raise ValueError("文件正在另一批次中审阅，请先处理该批次。")
            if f.digest(f.fmt.raw(path))!=row[current]:
                raise ValueError("文件版本已变化。请重新预览或取消勾选。")
            _check_writable(path)
            _blob(doc,index,"original")
            _blob(doc,index,"proposed")
        except (ValueError, OSError) as err:
            row["reason"] = str(err) if type(err) is ValueError else "文件被占用、缺失、只读或不可替换。"
            ok = False
    if not ok:
        doc["notice"] = "全部暂停，未写入。请检查标记的文件。"
        _save(doc)
    return ok


def _write(doc, index, current, wanted):
    row = doc["files"][index]
    path = _path(doc,index)
    old, new = _blob(doc,index,current), _blob(doc,index,wanted)
    if f.fmt.raw(path)!=old:
        raise ValueError("版本冲突。")
    # Request a copy of the exact displaced file in case another writer wins the final race.
    key = uuid.uuid4().hex
    dest = f.policy.local(_folder(doc["batch_id"])/(key+".displaced"))
    row.update(displaced=key, source=current, state="pending_write" if wanted=="proposed" else "pending_restore")
    _save(doc)
    sys.audit("claudevm.review.before_replace",index,wanted)
    f._replace(f.PROJECTS,row["path"],new,old,str(dest))
    sys.audit("claudevm.review.after_replace",index,wanted)
    if f.fmt.raw(dest)!=old or f.fmt.raw(_path(doc,index))!=new:
        raise ValueError("保存后的版本不匹配。")
    row["state"] = "written" if wanted=="proposed" else "restored"
    row["confirmed"] = wanted
    _save(doc)
    # The verified original and proposed copies remain in the private journal.
    dest.unlink(missing_ok=True)


def _rollback(doc):
    """Return only unfinished writes to their pre-operation side. Never blindly replay."""
    undo = doc["direction"]=="undo"
    initial, other = ("proposed","original") if undo else ("original","proposed")
    doc["state"]="recovering"
    _save(doc)
    failed = False
    for i in reversed(doc["order"]):
        row=doc["files"][i]
        if row["state"] in ("ready","queued","queued_undo"):
            continue
        try:
            owned = row.get("confirmed")==other
            key = row.get("displaced")
            if key:
                copy = f.policy.local(_folder(doc["batch_id"])/(_id(key)+".displaced"))
                if copy.exists():
                    if f.digest(f.fmt.raw(copy))!=row[row["source"]]:
                        raise ValueError("替换瞬间存在并发修改，已保留额外副本。")
                    owned |= row["source"]==initial
            path = _path(doc,i)
            digest = f.digest(f.fmt.raw(path))
            if digest==row[other]:
                # Matching proposed bytes alone are not proof this process wrote them.
                if not owned:
                    raise ValueError("没有本批替换凭据，已保留当前版本。")
                _write(doc,i,other,initial)
            elif digest!=row[initial]:
                raise ValueError("发现其他版本，已跳过。")
            row["state"] = "written" if undo else "ready"
            row.pop("reason",None)
            _save(doc)
        except (OSError,ValueError):
            failed=True
            row.update(state="manual",reason="请关闭占用程序或核对新版本，原件备份已保留。")
            _save(doc)
    if failed:
        doc.update(state="manual",notice="部分文件未能恢复。请核对原件和备份，解除占用后再恢复。")
    else:
        for i in doc["order"]:
            row=doc["files"][i]
            row["state"]="written" if undo else "ready"
        if not undo:
            for row in doc["files"]:
                if row["state"]=="excluded":
                    row["state"]="ready"
        doc.update(state="applied" if undo else "ready",
                   notice="上次操作未完成，已回到操作前。请核对文件后再试。")
    _save(doc)


def selections(parts, order):
    if parts is None:
        return {}
    if not isinstance(parts,dict) or any(k not in {str(i) for i in order} for k in parts):
        raise ValueError("部分选择与当前文件不一致，请重新预览。")
    return {int(k):v for k,v in parts.items()}


def select_groups(path, original, row, chosen):
    prior=row.get("changes",[])
    if (type(chosen) is not list or not chosen or
            any(type(x) is not int or not 0<=x<len(prior) for x in chosen) or
            len(set(chosen))!=len(chosen)):
        raise ValueError("选择的位置无效，请重新预览。")
    if row.get("whole"):
        raise ValueError("整份新版本只能整体保存。")
    if "edits" in row:
        data,view=_combine(path,original,row["edits"],{row["keys"][x] for x in chosen})
    else:
        change={"old":row["match"],"new":row["replacement"],"target":"*"}
        data,view=_suggest(path,original,change,groups=set(chosen))
    if view["changes"]!=[prior[i] for i in sorted(chosen)]:
        raise ValueError("位置或内容与预览不一致。已停止，请重新预览。")
    return data,view


def _stage_parts(doc, subset):
    for index,chosen in subset.items():
        row=doc["files"][index]
        data,view=select_groups(Path(row["path"]),_blob(doc,index,"original"),row,chosen)
        digest=f.digest(data)
        # Keep the previous proposal intact until the new journal is committed.
        path=f.policy.local(_folder(doc["batch_id"])/f"{index}.proposed-{digest}")
        if path.exists():
            if f.fmt.raw(path)!=data:
                raise ValueError("所选建议与缓存不一致。")
        else:
            _put(path,data)
        row.update(view,proposed=digest,partial=True)


def local(batch_id, revision, action, selected=None, parts=None):
    """Called from the local owner window only. Not dispatched by the guest bridge."""
    with exclusive():
        doc = _read(batch_id)
        if revision!=doc["revision"]:
            raise ValueError("记录已更新，请刷新后再确认。")
        if action in ("apply","undo","redo","recover"):
            with _command_gate(doc["ref"]):
                pass
        if action=="cancel" and doc["state"]=="ready":
            doc.update(state="cancelled",notice="已放弃。原件未改动。")
            _save(doc)
            return _public(doc)
        if action=="recover" and doc["state"] in ("applying","undoing","recovering","manual"):
            _rollback(doc)
            return _public(doc)
        rows=doc["files"]
        if action=="apply" and doc["state"]=="ready":
            if (not isinstance(selected,list) or not selected or
                    any(type(i)!=int or not 0<=i<len(rows) or rows[i]["state"]!="ready" for i in selected)
                    or len(set(selected))!=len(selected)):
                raise ValueError("请勾选可写回的文件。")
            order=sorted(selected)
            current,wanted="original","proposed"
        elif action=="undo" and doc["state"]=="applied":
            order=[i for i in reversed(doc["order"]) if rows[i]["state"]=="written"]
            if not order or len(order)!=len(doc["order"]):
                raise ValueError("缺少成功记录。")
            current,wanted="proposed","original"
        elif action=="redo" and doc["state"]=="restored":
            order=[i for i in reversed(doc["order"]) if rows[i]["state"]=="restored"]
            if not order or len(order)!=len(doc["order"]):
                raise ValueError("缺少撤销记录。")
            current,wanted="original","proposed"
        else:
            raise ValueError("当前状态不允许此操作。")
        forward=action!="undo"
        subset=selections(parts,order) if action=="apply" else {}
        if not _preflight(doc,order,current):
            return _public(doc)
        _stage_parts(doc,subset)
        for i,row in enumerate(rows):
            if i in order:
                row.update(state="queued" if forward else "queued_undo",selected=True)
                row.pop("displaced",None)
                row.pop("confirmed",None)
            elif row["state"]=="ready":
                row.update(state="excluded",selected=False)
        doc.update(order=order,direction="apply" if forward else "undo",state="applying" if forward else "undoing",
                   notice="上次操作被中断，请先核对并恢复。")
        _save(doc)
        try:
            for index in order:
                _write(doc,index,current,wanted)
            for index in order:
                if f.digest(f.fmt.raw(_path(doc,index)))!=rows[index][wanted]:
                    raise ValueError("最终复查时文件发生变化。")
        except (OSError,ValueError):
            doc["failed_index"]=index
            rows[index].update(state="failed",reason="写入或回读失败。")
            _save(doc)
            _rollback(doc)
            if doc["state"] in ("ready","applied"):
                rows[index]["reason"]="上次写入失败，请检查是否被占用或发生变化。"
                _save(doc)
            return _public(doc)
        doc.update(state="applied" if forward else "restored",
                   notice=(f"已保存并核对 {len(order)} 份文件。可撤销本次修改。" if forward
                           else f"已还原 {len(order)} 份文件，并逐字节核对。改变主意时可以重新保存这一批。"))
        _save(doc)
        return _public(doc)
