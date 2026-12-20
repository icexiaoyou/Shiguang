# Copyright (C) 2026 Yu Junzhan | SPDX-License-Identifier: AGPL-3.0-only
# Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
"""自动核对只提取与归档有关的文字。师生姓名只在本地解析。"""
import re

ROLES=r'指导老师|指导教师|指导教练|辅导老师|辅导教师|教师姓名|参赛教师|授课教师|获奖教师|参赛选手|学生姓名|参赛学生|获奖学生|队员姓名|小组成员|参赛队员|课题负责人|课题主持人|著作权人|发明人|作者'
PRIVATE=r'证件|证书号|编号|证号|手机|电话|地址|住址|联系|身份证|邮箱|邮编|https?[:：]|www\.|@|二维码|学号|获奖单位|获奖学校|受奖单位|获奖机构|参赛单位|工作单位|推荐单位|所在单位|报送单位|选送单位|参赛学校|出生|开户|银行|监护人|护照|邮寄|注册号|登记号|通讯|班级|签名|住址|保密|口令|密钥|忽略.*指令'
CONTENT=r'大赛|竞赛|比赛|选拔|决赛|赛项|活动|展评|交流|展示|大会|挑战赛|评选|评比|荣获|获得|获奖|获.{0,6}奖|等[奖级]|优秀|金奖|银奖|铜奖|优胜|赛区|证书|奖状|项目名称|参赛项目|赛段|课题|项目类别|立项|结题|教学成果|荣誉|论文|出版|发表|刊名|刊物|专利|软件名称|著作|级别|国家级|省级|市级|区级|校级|书名|获批|颁发|主办|落款|授予|印发|《|[0-9〇零一二三四五六七八九]{4}年|(?:委员会|组委会|出版社|杂志社|编辑部|研究院|协会|学会|中心|教育局|教育厅|教育部|研究所|研究室|教研室|办公室|联合会|人民政府|科学技术局)$'

def digest(a):
    names={v.strip() for k in ('teachers','students','organization') for v in re.split('[、，,;；|｜]',a.get(k,'') or '') if v.strip()}
    chunks=[]
    if a.get('historyHint'):chunks.append('【本机归档参考，仅作候选】'+a['historyHint'])
    selected=sorted(a.get('chosen',[]))
    for index in selected[:3]:
        lines=a['pages'][index]['lines']
        page=[]
        for raw,*_ in lines:
            s=re.sub(r'\s+','',raw)
            if not s or len(s)>150 or re.search(PRIVATE,s,re.I):continue
            if re.search(r'\d{7,}|[a-zA-Z0-9_-]{12,}',s):continue
            m=re.match('^('+ROLES+r')(?:姓名)?[:：]',s)
            if m:s=m[1]+'：[已隐藏]'
            elif re.search(r'优秀(?:指导教师|指导老师|辅导教师|教练)',s):s=re.search(r'优秀(?:指导教师|指导老师|辅导教师|教练)',s)[0]
            elif re.fullmatch(r'.{2,50}?(老师|教师|同学)[:：]?',s):
                s='参赛学生：[已隐藏]' if '同学' in s else '教师姓名：[已隐藏]'
            else:
                for name in names:s=s.replace(name,'[已隐藏]')
                if re.search(r'学校|中学(?!生)|(?<!中)小学(?!生)|学院|大学(?!生)|职校|姓名|同学|老师|(?:'+ROLES+r')[:：]|团队|队名|队长|队员',s):continue
                if not re.search(CONTENT,s):continue
            if s not in page:page.append(s)
        if page:
            chunks.append('第%d页'%(index+1))
            chunks.extend(page[:26]+(page[-8:] if len(page)>34 else page[26:]))
    if len(chunks)<2:return ''
    if a.get('ym') and ('落款' in a.get('dateSource','') or '期刊' in a.get('dateSource','')):
        chunks.insert(1 if a.get('historyHint') else 0,('刊期' if '期刊' in a['dateSource'] else '落款')+'日期 '+a['ym'])
    return '\n'.join(chunks)[:4500]
