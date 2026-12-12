"""Bounded reads and single-node OOXML edits. Other package entries are copied unchanged."""
import base64,io,zipfile,re,os,stat,hashlib
from pathlib import Path
from lxml import etree as ET
from PIL import Image,ImageOps
import handoff as policy

OFFICE={'.docx','.xlsx','.pptx'}
IMAGES={'.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff'}
BINARY=OFFICE|IMAGES|{'.pdf'}
MAX=32*1024*1024
CHUNK=24000
def raw(path):
    info=policy.local(path).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>MAX:raise ValueError("not a regular file or exceeds 32 MiB")
    with path.open('rb') as f:
        if not os.path.samestat(info,os.fstat(f.fileno())):raise ValueError("file changed")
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
def office(z,ext):
    if ext=='.xlsx':
        shared=[content(s) for s in xml(z,'xl/sharedStrings.xml').iter('{*}si')] if 'xl/sharedStrings.xml' in z.namelist() else []
        book=xml(z,'xl/workbook.xml')
        sheets={r.get('Id'):r.get('Target','').split('/')[-1] for r in xml(z,'xl/_rels/workbook.xml.rels')}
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
                else:value=v
                if value:yield label+'!'+cell.get('r',''),value,part,tree,cell
    else:
        parts=['word/document.xml'] if ext=='.docx' else sorted((n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)),key=lambda x:int(re.search(r'\d+',x)[0]))
        for part in parts:
            tree=xml(z,part)
            for i,p in enumerate(tree.iter('{*}p'),1):
                value=content(p)
                if value:yield Path(part).stem+':p'+str(i),value,part,tree,p
def replace(data,ext,target,old,new):
    if not old or old==new or not policy.plain((old+new).encode()) or len(new)>32000:raise ValueError("invalid edit")
    with package(data) as z:
        for ident,value,part,tree,node in office(z,ext):
            if ident!=target:continue
            if value.count(old)!=1:raise ValueError("old must occur exactly once at target")
            if ext=='.xlsx':
                if node.find('{*}f') is not None or node.get('t') not in ('s','inlineStr','str') or node.find('.//{*}r') is not None:raise ValueError("only simple text cells are editable")
                if node.get('t')=='s':
                    ss=xml(z,'xl/sharedStrings.xml')
                    if ss[int(node.findtext('{*}v'))].find('{*}r') is not None:raise ValueError("rich text cell")
                for child in list(node):
                    if ET.QName(child).localname in ('v','is'):node.remove(child)
                node.set('t','inlineStr')
                ns='{'+ET.QName(node).namespace+'}'
                t=ET.SubElement(ET.SubElement(node,ns+'is'),ns+'t')
                t.text=value.replace(old,new,1)
            else:
                matches=[t for t in node.iter('{*}t') if old in (t.text or '')]
                if len(matches)!=1:raise ValueError("text spans formatting runs; select a shorter exact fragment")
                t=matches[0];t.text=t.text.replace(old,new,1)
            if t.text!=t.text.strip():t.set('{http://www.w3.org/XML/1998/namespace}space','preserve')
            out=io.BytesIO()
            with zipfile.ZipFile(out,'w') as w:
                for entry in z.infolist():
                    w.writestr(entry,ET.tostring(tree,encoding='UTF-8',xml_declaration=True) if entry.filename==part else z.read(entry))
            result=out.getvalue()
            if len(result)>MAX:raise ValueError("result too large")
            with package(result) as checked:
                if checked.testzip() is not None or not any(k==target and v==value.replace(old,new,1) for k,v,*_ in office(checked,ext)):raise ValueError("edit verification failed")
            return result
    raise ValueError("unknown target")
def excerpt(text,offset):
    piece=text[offset:offset+CHUNK]
    if not policy.plain(piece.encode()):raise ValueError("sensitive or binary content")
    return dict(text=piece,next_offset=offset+len(piece) if offset+len(piece)<len(text) else None)
def read(data,ext,offset=0,page=1):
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
        text=pdf.pages[page-1].extract_text() or ''
        return dict(**excerpt(text,offset),page=page,pages=len(pdf.pages),has_text=bool(text.strip()))
    if ext in OFFICE:
        buf=[];pos=0
        with package(data) as z:
            for key,val,*_ in office(z,ext):
                line='['+key+'] '+val+'\n'
                if pos+len(line)>offset:buf.append(line[max(0,offset-pos):])
                pos+=len(line)
                if pos>offset+CHUNK:break
        result=excerpt(''.join(buf),0)
        if result['next_offset'] is not None:result['next_offset']+=offset
        return result
    if not policy.plain(data):raise ValueError("unsupported encoding or sensitive text")
    return excerpt(data.decode('utf8'),offset)
