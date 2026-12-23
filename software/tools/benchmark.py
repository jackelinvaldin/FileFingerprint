"""Reproducible benchmark; keep raw JSON and explicitly record cache conditions."""
import argparse
import json
import random
import statistics
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.engine import Engine

def run(base,count,repeats,duplicate_ratio):
    base=Path(base)
    if base.exists():raise FileExistsError('实验目录已存在，请使用新目录')
    root=base/'files';root.mkdir(parents=True)
    unique=max(1,round(count*(1-duplicate_ratio)))
    for i in range(count):
        index=i%unique
        data=random.Random(index).randbytes(1024+index*3)
        (root/f'file-{i:05d}.bin').write_bytes(data)
    e=Engine(base/'records');runs=[]
    for rep in range(repeats):
        order=['full','prefilter'] if rep%2==0 else ['prefilter','full']
        for strategy in order:
            tid=e.start_scan(dict(roots=[str(root.resolve())],excludes=[],images=False,strategy=strategy),False)
            t=e.task(tid);runs.append(dict(repeat=rep+1,strategy=strategy,status=t['status'],stats=t['stats']))
    result=dict(file_count=count,repeats=repeats,duplicate_ratio=duplicate_ratio,
                cache_condition='未清空操作系统缓存，交替运行顺序；结果仅表示此条件',runs=runs,
                median_seconds={s:statistics.median(r['stats']['elapsed'] for r in runs if r['strategy']==s) for s in ('full','prefilter')})
    (base/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result['median_seconds'],ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory');p.add_argument('--count',type=int,choices=[1000,5000,10000],default=1000);p.add_argument('--repeats',type=int,default=3);p.add_argument('--duplicate-ratio',type=float,default=.3);a=p.parse_args()
    if a.repeats<3 or not 0<=a.duplicate_ratio<1:p.error('至少重复3次，重复比例须在[0,1)内')
    run(a.directory,a.count,a.repeats,a.duplicate_ratio)
