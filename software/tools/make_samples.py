"""Generate reproducible, disposable fixtures. Never overwrite an existing dataset."""
import argparse
import hashlib
import json
import random
import shutil
from pathlib import Path
from PIL import Image,ImageDraw

def create(base):
    base=Path(base)
    if base.exists():raise FileExistsError('素材目录已经存在，不覆盖：'+str(base))
    root=base/'待检测文件';root.mkdir(parents=True)
    def write(rel,data):
        p=root/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data);return p
    for i in range(10):
        content=(f'课程资料 {i:02d} | 刘世杰毕设测试 | '.encode('utf-8')+bytes([i])*61)*(i+1)*17
        write(f'课程资料/第{i+1:02d}份原件.txt',content)
        write(f'下载副本/改名后的资料_{i+1:02d}.txt',content)
        if i%3==0:write(f'历史备份/再次备份_{i+1:02d}.txt',content)
    write('特殊情况/空文件A.txt',b'');write('特殊情况/空文件B.txt',b'')
    write('特殊情况/同名A/说明.txt','这份文件的内容是甲。'.encode('utf-8'))
    write('特殊情况/同名B/说明.txt','这份文件的内容是乙。'.encode('utf-8'))
    write('特殊情况/同大小不同内容A.bin',b'A'*4096)
    write('特殊情况/同大小不同内容B.bin',b'B'*4096)
    big=random.Random(20261103).randbytes(4*1024*1024)
    write('大文件/原件.bin',big);write('大文件/副本.bin',big)
    for i in range(12):write(f'不重复文件/独立文件{i+1:02d}.dat',random.Random(91+i).randbytes(103+i*71))
    for i in range(3):
        im=Image.new('RGB',(640,420),('#dbeafe','#e2f5e6','#f8e5db')[i]);d=ImageDraw.Draw(im)
        for j in range(10):
            x=25+j*61;y=80+(j*37+i*61)%180
            d.rectangle((x,y,x+42,350),fill=('#1e4574','#285e44','#983f35')[i])
        d.ellipse((460-i*100,25,535-i*100,100),fill='#f0ba43')
        d.line((10,365,625,365),fill='#273442',width=5)
        p=root/f'图片/场景{i+1}_原图.png';p.parent.mkdir(exist_ok=True);im.save(p)
        im.resize((320,210)).save(root/f'图片/场景{i+1}_缩放压缩.jpg',quality=68)
        if i==0:shutil.copy2(p,root/'图片/场景1_完全副本.png')
    by_hash={};files=[]
    for p in sorted(root.rglob('*')):
        if p.is_file():
            h=hashlib.sha256(p.read_bytes()).hexdigest();rel=str(p.relative_to(root));by_hash.setdefault(h,[]).append(rel)
            files.append(dict(path=rel,size=p.stat().st_size,sha256=h))
    groups=[dict(sha256=h,files=ps) for h,ps in by_hash.items() if len(ps)>1]
    redundant=sum(len(g['files'])-1 for g in groups)
    logical=sum((len(ps)-1)*next(f['size'] for f in files if f['path']==ps[0]) for ps in by_hash.values() if len(ps)>1)
    manifest=dict(file_count=len(files),exact_groups=len(groups),redundant_copies=redundant,logical_removable_bytes=logical,groups=groups,files=files)
    (base/'预期结果.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    text=f'''文件指纹测试素材

请在软件中选择“待检测文件”这个文件夹，最小大小设为0，文件类型留空。
预期文件数：{len(files)}；精确重复组：{len(groups)}；多余副本：{redundant}；逻辑可清理字节：{logical}。
详细路径和SHA-256见“预期结果.json”。清理之前可先复制整份素材。

目录说明：
课程资料、下载副本、历史备份：同内容不同名称的精确副本。
特殊情况：两个空文件属于精确重复；同名不同内容、同大小不同内容均不应判重。
大文件：4MB二进制原件与副本，用于检查分块读取。
不重复文件：12个独立内容。
图片：原图和缩放JPEG是视觉相似候选，场景1还有一份字节完全相同的PNG。

建议操作：检测 → 选择保留副本 → 勾选隔离副本 → 预览 → 隔离 → 恢复。
验证同名冲突：隔离后在原位置新建同名文件，再恢复；系统应拒绝覆盖，允许指定新名称。
最终清除只对这份可重建素材操作。相似图片不会自动清理，距离不是相似百分比。
本项目采用规则与文件指纹，无需模型训练；此目录是演示和验证素材。
'''
    (base/'素材说明.txt').write_text(text,encoding='utf-8-sig')
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory');args=p.parse_args()
    result=create(args.directory)
    print(json.dumps({k:v for k,v in result.items() if k not in ('files','groups')},ensure_ascii=False))
