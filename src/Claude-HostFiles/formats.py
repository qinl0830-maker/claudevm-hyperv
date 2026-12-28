"""Bounded reads and OOXML edits in place. Other package entries are copied unchanged."""
import base64,copy,datetime,io,time,zipfile,re,os,stat,hashlib
from pathlib import Path
from lxml import etree as ET
from PIL import Image,ImageOps
import access

OFFICE={'.docx','.xlsx','.pptx'}
IMAGES={'.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff'}
BINARY=OFFICE|IMAGES|{'.pdf'}
MAX=32*1024*1024
CHUNK=24000
def raw(path):
    # Another session or program can be in the middle of saving. That takes a moment only.
    for pause in (.03,.06,.12,.25):
        try:return _raw(path)
        except (PermissionError,Replaced):time.sleep(pause)
    return _raw(path)
class Replaced(ValueError):pass
def _raw(path):
    info=access.ordinary(path).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>MAX:raise ValueError("not a regular file or exceeds 32 MiB")
    with path.open('rb') as f:
        if not os.path.samestat(info,os.fstat(f.fileno())):raise Replaced("file changed")
        b=f.read(MAX+1)
    if len(b)>MAX:raise ValueError("file too large")
    return b
def xml(z,name):
    b=z.read(name)
    if b'<!DOCTYPE' in b or b'<!ENTITY' in b:raise ValueError("unsupported document")
    root=ET.fromstring(b,parser=ET.XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
    if root.getroottree().docinfo.doctype:raise ValueError("unsupported document")
    return root
def package(data):
    z=zipfile.ZipFile(io.BytesIO(data))
    names=z.namelist()
    if len(names)>4000 or len(set(names))!=len(names) or sum(i.file_size for i in z.infolist())>64*1024*1024 or any(i.flag_bits&1 or i.file_size>24*1024*1024 or 'vbaproject' in i.filename.lower() or '_xmlsignatures' in i.filename.lower() for i in z.infolist()):
        raise ValueError("encrypted, signed, macro-enabled or excessive document")
    return z
def content(node):return ''.join(t.text or '' for t in node.iter('{*}t'))
def local(node):return ET.QName(node).localname if isinstance(node.tag,str) else ''

# ---------- dates in workbooks ----------
# Excel keeps a day as a number and only the cell style tells them apart.
MOMENTS=('%Y-%m-%d','%Y-%m-%d %H:%M','%Y-%m-%d %H:%M:%S','%H:%M','%H:%M:%S')
def date_styles(z):
    if 'xl/styles.xml' not in z.namelist():return set()
    styles=xml(z,'xl/styles.xml');own=set()
    for f in styles.iter('{*}numFmt'):
        code=re.sub(r'"[^"]*"|\\.','',f.get('formatCode',''))
        if not re.search(r'\[[hms]+\]',code,re.I) and re.search('[ymdhs]',re.sub(r'\[[^\]]*\]','',code),re.I):own.add(int(f.get('numFmtId','0')))
    rows=[xf for group in styles.iter('{*}cellXfs') for xf in group.iterchildren('{*}xf')]
    known={*range(14,23),*range(27,37),45,47,*range(50,59)}|own
    return {str(i) for i,xf in enumerate(rows) if int(xf.get('numFmtId') or 0) in known}
def day_one(book):
    old=any(w.get('date1904') in ('1','true') for w in book.iter('{*}workbookPr'))
    return datetime.datetime(1904,1,1) if old else datetime.datetime(1899,12,30)
def moment(raw,first):
    """The number of a date cell the way people write it, or None."""
    try:value=float(raw)
    except ValueError:return None
    if not 0<=value<2958465 or 1<=value<61:return None
    at=first+datetime.timedelta(seconds=round(value*86400))
    if value<1:return at.strftime('%H:%M:%S' if at.second else '%H:%M')
    return at.strftime('%Y-%m-%d'+(' %H:%M:%S' if at.second else ' %H:%M' if at.hour or at.minute else ''))
def serial(text,first):
    for pattern in MOMENTS:
        try:at=datetime.datetime.strptime(text,pattern)
        except ValueError:continue
        if at.strftime(pattern)!=text:continue
        if pattern.startswith('%H'):at=first.replace(hour=at.hour,minute=at.minute,second=at.second)
        gone=at-first
        if gone.days<0:return None
        return format(gone.days+gone.seconds/86400,'.15g')
    return None
def office(z,ext):
    if ext=='.xlsx':
        shared=[content(s) for s in xml(z,'xl/sharedStrings.xml').iter('{*}si')] if 'xl/sharedStrings.xml' in z.namelist() else []
        book=xml(z,'xl/workbook.xml')
        sheets={r.get('Id'):r.get('Target','').split('/')[-1] for r in xml(z,'xl/_rels/workbook.xml.rels')}
        dates=date_styles(z);first=day_one(book)
        labels={sheets.get(s.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')):s.get('name') for s in book.iter('{*}sheet') if s.get('state','visible')=='visible'}
        for name,label in labels.items():
            if not name or not re.fullmatch(r'sheet\d+\.xml',name):continue
            part='xl/worksheets/'+name
            tree=xml(z,part)
            for cell in tree.iter('{*}c'):
                if cell.getparent().get('hidden') in ('1','true'):continue
                typ=cell.get('t','n');v=cell.findtext('{*}v') or ''
                if cell.find('{*}f') is not None:value='='+str(cell.findtext('{*}f') or '')
                elif typ=='s':value=shared[int(v)]
                elif typ=='inlineStr':value=content(cell)
                else:value=(moment(v,first) if typ=='n' and cell.get('s') in dates else None) or v
                if value:yield label+'!'+cell.get('r',''),value,part,tree,cell
    else:
        parts=['word/document.xml'] if ext=='.docx' else sorted((n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)),key=lambda x:int(re.search(r'\d+',x)[0]))
        for part in parts:
            tree=xml(z,part)
            for i,p in enumerate(tree.iter('{*}p'),1):
                value=content(p)
                if value:yield Path(part).stem+':p'+str(i),value,part,tree,p
# ---------- changing text ----------
QUIET={'lang','noProof','rPrChange'} # marks of the editor that nobody sees on the page
SEAMS={'r','t','proofErr','bookmarkStart','bookmarkEnd','lastRenderedPageBreak','commentRangeStart','commentRangeEnd'}
def _look(node):
    """Formatting without the random marks Word, WPS and PowerPoint add while somebody types. None when nothing is left."""
    values=tuple(sorted((k,v) for k,v in node.attrib.items() if ET.QName(k).localname not in ('hint','lang','altLang','dirty','err','smtClean','smtId') and 'rsid' not in k))
    inner=tuple(sorted((x for c in node if local(c) and local(c) not in QUIET and (x:=_look(c))),key=repr))
    return None if not values and not inner and local(node) in ('rPr','rFonts') else (local(node),values,inner)
def _style(t):
    own=next((c for c in t.getparent() if local(c)=='rPr'),None)
    return None if own is None else _look(own)
def fill(t,text):
    t.text=text
    # PowerPoint's schema does not know xml:space. Its text keeps blanks anyway.
    if text!=text.strip() and 'drawingml' not in ET.QName(t).namespace:t.set('{http://www.w3.org/XML/1998/namespace}space','preserve')
def swap(node,old,new):
    """Replace every occurrence inside one paragraph or cell. Only the characters that differ are touched, so what is
    bold, coloured or linked stays exactly as it was. A change that would cross two different styles is refused."""
    parts=list(node.iter('{*}t'));text=''.join(t.text or '' for t in parts)
    head=len(os.path.commonprefix([old,new]));tail=len(os.path.commonprefix([old[head:][::-1],new[head:][::-1]]))
    size=len(old)-head-tail;put=new[head:len(new)-tail];spans=[];at=0
    for t in parts:spans.append((at,at+len(t.text or '')));at=spans[-1][1]
    places=[];at=text.find(old)
    while at>=0:places.append(at+head);at=text.find(old,at+len(old))
    nodes=list(node.iter()) # one list, so every node keeps its identity
    for lo in reversed(places):
        hi=lo+size
        if size:hit=[i for i,(s,e) in enumerate(spans) if s<hi and lo<e and s<e]
        else:hit=[next(i for i,(s,e) in enumerate(spans) if s<=(lo-1 if head else lo)<e)]
        for i in hit:
            for up in parts[i].iterancestors():
                if up is node:break
                if local(up) in ('fldSimple','fld','del','moveFrom'):raise ValueError("这段文字由字段或修订生成，请在 Office 里处理。")
        depth=0
        for n in nodes:
            if local(n)=='fldChar':depth+={'begin':1,'end':-1}.get(next((v for k,v in n.attrib.items() if k.endswith('fldCharType')),''),0)
            if depth>0 and any(n is parts[i] for i in hit):raise ValueError("这段文字由字段或修订生成，请在 Office 里处理。")
        one=parts[hit[0]];end=parts[hit[-1]]
        if len(hit)>1:
            if any(_style(parts[i])!=_style(one) or parts[i].getparent().getparent() is not one.getparent().getparent() for i in hit[1:]):
                raise ValueError("要改的文字跨越了两种样式。请分成几处，每处只改同一种样式里的文字。")
            for n in nodes[nodes.index(one):nodes.index(end)]:
                if local(n) and local(n) not in SEAMS and not any(local(u)=='rPr' for u in (n,*n.iterancestors())):
                    raise ValueError("要改的文字中间有换行、图片或批注标记，请分成几处。")
        rest=(end.text or '')[hi-spans[hit[-1]][0]:]
        before=(one.text or '')[:lo-spans[hit[0]][0]]
        if one is end:fill(one,before+put+rest)
        else:
            fill(one,before+put)
            for i in hit[1:-1]:fill(parts[i],'')
            fill(end,rest)
    if content(node)!=text.replace(old,new):raise ValueError("无法核对替换后的文字，没有改动。")
def write_cell(z,node,value,old,new):
    """New content of the same kind for one cell. Its look, all formulas and all other cells stay."""
    kind=node.get('t','n');ns='{'+ET.QName(node).namespace+'}'
    if node.find('{*}f') is not None:raise ValueError("公式单元格只读。")
    if kind=='n':
        if old!=value:raise ValueError("数字和日期单元格需要填写完整的原值。")
        raw=node.findtext('{*}v') or ''
        if raw==value:
            if not re.fullmatch(r'-?[0-9]{1,15}(\.[0-9]{1,15})?',new):raise ValueError("这个单元格是数字，请填写不带单位和逗号的数字。")
            result=new
        else:
            book=day_one(xml(z,'xl/workbook.xml'));result=serial(new,book)
            if result is None or moment(result,book)!=new or ('-' in new)!=('-' in value):raise ValueError("这个单元格是日期或时间，请按 2026-12-01、2026-12-01 09:30 或 09:30 的写法填写。")
        node.find('{*}v').text=result
        return new
    if kind not in ('s','inlineStr','str'):raise ValueError("这类单元格不支持直接修改。")
    if kind=='s':
        if not hasattr(z,'strings'):z.strings=list(xml(z,'xl/sharedStrings.xml').iter('{*}si'))
        source=z.strings[int(node.findtext('{*}v'))]
    elif kind=='inlineStr':source=node.find('{*}is')
    else:
        source=ET.Element(ns+'is');ET.SubElement(source,ns+'t').text=value
    inline=ET.Element(ns+'is')
    for child in source:
        if local(child) in ('r','t'):inline.append(copy.deepcopy(child))
    swap(inline,old,new)
    for child in list(node):
        if local(child) in ('v','is'):node.remove(child)
    node.insert(0,inline);node.set('t','inlineStr')
    return value.replace(old,new)
def recalculate(z,trees):
    """A workbook stores the last results of its formulas. Have Excel and WPS work them out again when it is opened."""
    if not any(re.search(rb'<(?:\w+:)?f[\s>/]',z.read(n)) for n in z.namelist() if n.startswith('xl/worksheets/') and n.endswith('.xml')):return
    book=xml(z,'xl/workbook.xml');calc=book.find('{*}calcPr')
    if calc is None:
        calc=ET.Element('{'+ET.QName(book).namespace+'}calcPr')
        ahead={'fileVersion','fileSharing','workbookPr','workbookProtection','bookViews','sheets','functionGroups','externalReferences','definedNames','AlternateContent','revisionPtr'}
        book.insert(1+max(i for i,c in enumerate(book) if local(c) in ahead),calc)
    calc.set('fullCalcOnLoad','1');trees['xl/workbook.xml']=book
def save(z,trees):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w') as w:
        for entry in z.infolist():
            tree=trees.get(entry.filename)
            if tree is None:body=z.read(entry)
            else:
                alone=tree.getroottree().docinfo.standalone
                body=ET.tostring(tree,encoding='UTF-8',xml_declaration=True,**({} if alone is None else dict(standalone=alone)))
            w.writestr(entry,body)
    result=out.getvalue()
    if len(result)>MAX:raise ValueError("修改后的文件超过 32 MiB。")
    return result
def replace(data,ext,target,old,new):
    if not old or old==new or len(new)>32000:raise access.Refusal("not-unique","新旧内容相同、原文为空，或新内容过长。")
    access.accept(new,"x.md",old)
    with package(data) as z:
        for ident,value,part,tree,node in office(z,ext):
            if ident!=target:continue
            if value.count(old)!=1:raise ValueError("old must occur exactly once at target")
            trees={part:tree}
            if ext=='.xlsx':
                after=write_cell(z,node,value,old,new);recalculate(z,trees)
            else:
                swap(node,old,new);after=value.replace(old,new,1)
            result=save(z,trees)
            with package(result) as checked:
                rows=[(k,v) for k,v,*_ in office(checked,ext)]
                if checked.testzip() is not None or after!=dict(rows).get(target,''):raise ValueError("edit verification failed")
            with package(data) as first:access.kept_rows([(k,v) for k,v,*_ in office(first,ext)],rows) # z was used up by save
            return result
    raise ValueError("unknown target")
def excerpt(text,offset):
    piece=text[offset:offset+CHUNK]
    return dict(text=piece,next_offset=offset+len(piece) if offset+len(piece)<len(text) else None)
def read(data,ext,offset=0,page=1,name=""):
    if type(offset)!=int or offset<0 or type(page)!=int or page<1:raise ValueError("invalid offset/page")
    if ext in IMAGES:
        with Image.open(io.BytesIO(data),formats=['PNG','JPEG','WEBP','BMP','TIFF']) as im:
            if im.width*im.height>24000000:raise ValueError("image too large")
            size=im.size
            im.thumbnail((1440,1440))
            preview=ImageOps.exif_transpose(im).convert('RGB')
            preview.info.clear()
            buf=io.BytesIO();preview.save(buf,format='JPEG',quality=82)
            return dict(width=size[0],height=size[1],image=base64.b64encode(buf.getvalue()).decode())
    if ext=='.pdf':
        from pypdf import PdfReader
        pdf=PdfReader(io.BytesIO(data),strict=False)
        if pdf.is_encrypted or page>len(pdf.pages):raise ValueError("encrypted PDF or invalid page")
        text,notes=access.mask(re.sub('[\x00-\x08\x0b\x0e-\x1f]','',pdf.pages[page-1].extract_text() or ''),'x.md')
        return dict(**excerpt(text,offset),page=page,pages=len(pdf.pages),has_text=bool(text.strip()),**access.covered(notes))
    if ext in OFFICE:
        with package(data) as z:rows,notes=access.mask_rows((key,val) for key,val,*_ in office(z,ext))
        return dict(excerpt(''.join('['+key+'] '+val+'\n' for key,val in rows),offset),**access.covered(notes))
    access.text_of(data,name or '这个文件')
    text,notes=access.mask(data.decode('utf8'),name)
    return dict(excerpt(text,offset),**access.covered(notes))
