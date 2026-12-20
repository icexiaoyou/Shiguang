# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
"""已确认成果的 A4 图册和 Excel 清单。文件只在本机生成。"""
import hashlib
import io
import re
import unicodedata
from datetime import datetime
from PIL import Image, ImageOps


def write_pdf(out, rows, media):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas
    pdf = Canvas(out, pagesize=A4, pageCompression=1)
    pdf.setTitle('师生成果证书')
    pdf.setAuthor('拾光')
    for index, (record, pages, _) in enumerate(rows, 1):
        for page_index, name in enumerate(pages):
            with (media / name).open('rb') as source:
                if hashlib.file_digest(source, 'sha256').hexdigest() != name.split('.')[0]:
                    raise ValueError('原图校验失败')
                source.seek(0)
                with Image.open(source) as original:
                    original.draft('RGB', (2480, 2480))
                    image = ImageOps.exif_transpose(original)
                    wide = image.width > image.height
                    w,h = landscape(A4) if wide else A4
                    image.thumbnail((round(w*300/72),round(h*300/72)),Image.Resampling.LANCZOS)
                    if 'A' in image.getbands() or 'transparency' in image.info:
                        rgba=image.convert('RGBA')
                        image=Image.new('RGB',rgba.size,'white')
                        image.paste(rgba,mask=rgba.getchannel('A'))
                    elif image.mode!='RGB':
                        image=image.convert('RGB')
                    factor=min((w-24)/image.width,(h-24)/image.height)
                    dw,dh=image.width*factor,image.height*factor
                    pdf.setPageSize((w,h))
                    if page_index==0:
                        bookmark='item%d'%index
                        pdf.bookmarkPage(bookmark)
                        pdf.addOutlineEntry(f"{index}. {record['title']}",bookmark)
                    # 不附加原图的 EXIF 或文件路径。
                    with io.BytesIO() as buf:
                        image.save(buf,'JPEG',quality=96,subsampling=0)
                        buf.seek(0)
                        pdf.drawImage(ImageReader(buf),(w-dw)/2,(h-dh)/2,width=dw,height=dh)
                    pdf.showPage()
    pdf.save()


def write_excel(out,rows,people):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment,Font,PatternFill,Border,Side
    from openpyxl.utils import get_column_letter
    wb=Workbook()
    wb.properties.creator='拾光'
    ws=wb.active
    ws.title='成果清单'
    columns=[('序号','index',9),('落款年月','ym',15),('证书名称','title',38),
             ('二级标题','project',26),('三级标题','subproject',26),('成果类型','kind',13),
             ('著作分类','work',13),('成果范围','tier',13),('成果等级','level',21),
             ('颁发单位','issuer',32),('单位名称','organization',30)]
    if people:columns.extend([('教师姓名','teachers',23),('学生姓名','students',26)])
    columns.append(('页数','pages',10))
    ws.freeze_panes='D2'
    ws.sheet_view.showGridLines=False
    ws.sheet_view.zoomScale=90
    ws.print_title_rows='1:1'
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.orientation='landscape'
    ws.page_setup.paperSize=ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth=1
    ws.page_setup.fitToHeight=0
    ws.row_dimensions[1].height=32
    for j,(label,_,width) in enumerate(columns,1):
        ws.column_dimensions[get_column_letter(j)].width=width
        cell=ws.cell(1,j,label)
        cell.font=Font(name='微软雅黑',color='FFFFFF',size=11,bold=True)
        cell.fill=PatternFill('solid',fgColor='087669' if j<=3 else '16364B')
        cell.alignment=Alignment(horizontal='center',vertical='center')
    for i,(a,pages,_) in enumerate(rows,2):
        values=dict(a,index=i-1,pages=len(pages),ym=datetime.strptime(a['ym'],'%Y-%m'))
        if a['kind']=='著作':values['level']=''
        height=32
        for j,(_,key,width) in enumerate(columns,1):
            cell=ws.cell(i,j)
            value=values.get(key,'')
            if isinstance(value,str):
                # 用户填写的公式样式内容和链接一律作为普通文字。
                cell.value=re.sub(r'[\x00-\x1f]',' ',value)
                cell.data_type='s'
                units=sum(2 if unicodedata.east_asian_width(c) in 'FW' else 1 for c in value)
                height=max(height,20*(1+units//(width-3))+8)
            else:
                cell.value=value
                if key=='ym':cell.number_format='yyyy-mm'
            cell.font=Font(name='微软雅黑',color='16364B',size=10,bold=key=='title')
            cell.alignment=Alignment(vertical='center',horizontal='left' if width>15 else 'center',wrap_text=True)
            cell.fill=PatternFill('solid',fgColor='F0F7F6' if i%2 else 'FFFFFF')
            cell.border=Border(bottom=Side(style='thin',color='DBE8EB'))
        ws.row_dimensions[i].height=min(400,height)
    ws.auto_filter.ref=ws.dimensions
    wb.save(out)
    wb.close()
