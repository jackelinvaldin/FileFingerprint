r"""Rebuild disposable test files, check the production engine, and save portable evidence.

Usage (working directory: software):
    .venv\Scripts\python.exe tools/check_samples.py NEW_OUTPUT_DIRECTORY

The supplied directory must not exist. All file mutations use newly made test data.
"""
import argparse
import csv
import json
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.engine import Engine
from tools.make_samples import create

RADIUS = 6


def check(condition, explanation):
    if not condition:
        raise RuntimeError(explanation)


def scan(engine, root, strategy="prefilter"):
    cfg = dict(roots=[str(root)], excludes=[], images=True, strategy=strategy,
               min_size=0, extensions="", distance=RADIUS)
    tid = engine.start_scan(cfg, background=False)
    task = engine.task(tid)
    check(task["status"] == "complete" and not task["stats"]["errors"],
          "测试文件未能全部完成检测")
    return tid, task["stats"]


def inspect_fixture(engine, root, expected):
    # The generator's manifest is independent of the detector. Also verify bytes directly.
    expected_groups = {frozenset(g["files"]) for g in expected["groups"]}
    for group in expected_groups:
        check(len({(root / name).read_bytes() for name in group}) == 1,
              "素材预期清单与内容不符")
    modes = {}
    for strategy in ("full", "prefilter"):
        tid, stats = scan(engine, root, strategy)
        groups = engine.groups(tid)
        actual = {frozenset(str(Path(f["path"]).relative_to(root)) for f in g["files"])
                  for g in groups}
        check(actual == expected_groups and len(groups) == len(actual),
              "重复分组成员与预期不一致")
        for metric, field in (("found", "file_count"), ("groups", "exact_groups"),
                              ("redundant", "redundant_copies"),
                              ("removable", "logical_removable_bytes")):
            check(stats[metric] == expected[field], "统计不一致 " + metric)
        modes[strategy] = {k: stats[k] for k in ("hashed", "read_bytes", "errors")}
    similar = engine.similar(tid, RADIUS)
    check(not similar["truncated"], "图片对被截断")
    check(all(not p["a"]["grp"] or p["a"]["grp"] != p["b"]["grp"]
              for p in similar["pairs"]), "完全重复的文件对混入相似图片")
    summary = dict(files=stats["found"], groups=len(groups), redundancy=stats["redundant"],
                   bytes=stats["removable"], matched_manifest=True, modes=modes,
                   images=similar["images"], pairs=len(similar["pairs"]))
    return tid, summary


def make_image_cases(pictures, dest):
    """Keep the original fixture unchanged. Return only prespecified comparisons."""
    dest.mkdir()
    tests = []
    originals = []
    for n in (1, 2, 3):
        name = f"场景{n}"
        src = pictures / f"{name}_原图.png"
        originals.append(src.name)
        shutil.copyfile(src, dest / src.name)
        combo = f"{name}_缩放压缩.jpg"
        shutil.copyfile(pictures / combo, dest / combo)
        resized = f"{name}_半尺寸.png"
        bmp = f"{name}_无损转码.bmp"
        high = f"{name}_质量95.jpg"
        low = f"{name}_质量25.jpg"
        cropped = f"{name}_裁边.png"
        with Image.open(src) as im:
            w, h = im.size
            im.resize((w // 2, h // 2), Image.Resampling.LANCZOS).save(dest / resized)
            im.save(dest / bmp)
            im.save(dest / high, quality=95)
            im.crop((12, 12, w - 12, h - 12)).save(dest / cropped)
        with Image.open(dest / high) as jpg:
            jpg.save(dest / low, quality=25)
        tests.extend([
            ("缩放", src.name, resized),
            ("压缩", high, low),
            ("转码", src.name, bmp),
            ("缩放并压缩", src.name, combo),
            ("裁边", src.name, cropped),
        ])
    for i, a in enumerate(originals):
        tests.extend(("不同场景", a, b) for b in originals[i + 1:])
    copy = "场景1_完全副本.png"
    shutil.copyfile(pictures / copy, dest / copy)
    tests.append(("完全副本", originals[0], copy))
    return tests


def inspect_images(engine, dest, tests):
    tid, stats = scan(engine, dest)
    files = {f["name"]: f for f in engine.rows("SELECT * FROM files WHERE task=?", (tid,))}
    sim = engine.similar(tid, RADIUS)
    pairs = {frozenset((p["a"]["name"], p["b"]["name"])): p for p in sim["pairs"]}
    check(not sim["truncated"] and sim["images"] == len(files) == stats["found"],
          "图片对或文件数不完整")
    # Independently enumerate every pair and check coverage of the BK-tree search.
    def distance(a, b):
        return (int(a["phash"], 16) ^ int(b["phash"], 16)).bit_count()

    def identical(a, b):
        return bool(a["grp"] and a["grp"] == b["grp"])

    brute = {}
    values = list(files.values())
    for i, a in enumerate(values):
        for b in values[i + 1:]:
            d = distance(a, b)
            if not identical(a, b) and d <= RADIUS:
                brute[frozenset((a["name"], b["name"]))] = d
    check(brute == {k: p["distance"] for k, p in pairs.items()}
          and len(brute) == len(sim["pairs"]), "半径检索与穷举不符")
    rows = []
    for name, left, right in tests:
        a, b = files[left], files[right]
        exact = identical(a, b)
        check(exact == ((dest / left).read_bytes() == (dest / right).read_bytes()),
              "图片精确分组与字节比较不符")
        rows.append(dict(name=name, left=left, right=right, left_hash=a["phash"],
                         right_hash=b["phash"], distance=distance(a, b),
                         threshold=RADIUS, match=frozenset((left, right)) in pairs,
                         exact=exact))
    first = rows[0]
    check(first["match"] and not first["exact"], "缩放样本应为相似候选")
    a, b = files[first["left"]], files[first["right"]]
    try:
        engine.plan(tid, [dict(keeper=a["id"], targets=[b["id"]])])
    except ValueError:
        pass
    else:
        raise RuntimeError("视觉相似图片不应允许建立清理计划")
    summary = dict(files=len(files), all_pairs=len(files) * (len(files) - 1) // 2,
                   selected_pairs=len(rows), found=len(pairs),
                   matches_exhaustive=True, similarity_cleanup_blocked=True)
    engine.review(tid, a["id"], b["id"], "similar")
    fresh = Engine(engine.data_dir)
    match = next(p for p in fresh.similar(tid, RADIUS)["pairs"]
                 if {p["a"]["id"], p["b"]["id"]} == {a["id"], b["id"]})
    check(match["decision"] == "similar", "重启后相似标注丢失")
    summary["review_survived_restart"] = True
    return rows, summary


def inspect_restore(engine, tid):
    files = {f["name"]: f for g in engine.groups(tid) for f in g["files"]}
    keep = files["第01份原件.txt"]
    move = files["改名后的资料_01.txt"]
    keeper, target = Path(keep["path"]), Path(move["path"])
    original = keeper.read_bytes()
    plan = engine.plan(tid, [dict(keeper=keep["id"], targets=[move["id"]])])
    check(plan["count"] == 1 and plan["bytes"] == len(original), "计划预览数量或容量有误")
    outcome = engine.run_plan(plan["id"])
    q = engine.one("SELECT * FROM quarantine WHERE id=?", (move["id"],))
    isolated = Path(q["path"])
    check(outcome[0]["ok"] and not target.exists() and isolated.read_bytes() == original
          and q["state"] == "isolated" and isolated.stat().st_dev == target.parent.stat().st_dev,
          "同卷隔离校验失败")
    new_content = "这是用于验证同名冲突的新文件。".encode("utf-8")
    with target.open("xb") as output:
        output.write(new_content)
    try:
        engine.restore_or_purge(move["id"], "restore")
    except FileExistsError:
        check(target.read_bytes() == new_content and isolated.read_bytes() == original,
              "冲突处理改变了文件")
    else:
        raise RuntimeError("同名恢复应遭拒绝")
    rename = "恢复后的资料_01.txt"
    engine.restore_or_purge(move["id"], "restore", rename)
    restored = target.with_name(rename)
    check(keeper.read_bytes() == restored.read_bytes() == original
          and target.read_bytes() == new_content and not isolated.exists(),
          "改名恢复后内容不一致")
    reopened = Engine(engine.data_dir)
    entries = reopened.rows("SELECT kind,state FROM operations WHERE file_id=? ORDER BY rowid",
                            (move["id"],))
    check([(e["kind"], e["state"]) for e in entries] ==
          [("isolate", "complete"), ("restore", "failed"), ("restore", "complete")],
          "隔离、冲突和恢复操作流水不齐全")
    available = next(f["availability"] for g in reopened.groups(tid) for f in g["files"]
                     if f["id"] == move["id"])
    check(available == "renamed", "改名后的原路径错误标记为可用")
    return dict(keeper=keeper.name, original=target.name, renamed=rename,
                same_volume=True, conflict_blocked=True, no_overwrite=True,
                restored_bytes_equal=True, keeper_unchanged=True, bytes=len(original),
                operations=entries, availability=available)


def save_snapshot(engine, work, dest):
    """Use only relative labels in this demonstration database. No live file handles."""
    def redact(value):
        if isinstance(value, list):
            return [redact(x) for x in value]
        if isinstance(value, dict):
            return {k: ("" if k in {"dev", "ino"} else redact(v)) for k, v in value.items()}
        if isinstance(value, str):
            return value.replace(str(work), "实验样本")
        return value

    con = sqlite3.connect(":memory:")
    try:
        with engine.connection() as db:
            db.backup(con)
        with con:
            for tid, raw_cfg, raw_stats in con.execute("SELECT id,config,stats FROM tasks").fetchall():
                cfg = json.loads(raw_cfg)
                cfg["excludes"] = []  # The test set has no user-specified exclusions.
                con.execute("UPDATE tasks SET config=?, stats=? WHERE id=?",
                            (json.dumps(redact(cfg), ensure_ascii=False),
                             json.dumps(redact(json.loads(raw_stats)), ensure_ascii=False), tid))
            for pid, raw in con.execute("SELECT id,items FROM plans").fetchall():
                con.execute("UPDATE plans SET items=? WHERE id=?",
                            (json.dumps(redact(json.loads(raw)), ensure_ascii=False), pid))
            con.execute("UPDATE files SET dev='',ino=''")
            for table, fields in (("files", ["path"]), ("errors", ["path", "message"]),
                                  ("operations", ["source", "target", "error"]),
                                  ("quarantine", ["original", "path", "restored_path"])):
                for col in fields:
                    con.execute(f"UPDATE {table} SET {col}=replace({col}, ?, ?)",
                                (str(work), "实验样本"))
        check(con.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "数据库校验失败")
        for line in con.iterdump():
            check(str(work) not in line and str(Path.home()) not in line, "日志存在本机路径")
        con.execute("VACUUM INTO ?", (str(dest),))
    finally:
        con.close()


def report(data, output):
    rows, summary = data["image_cases"], data["image_summary"]
    sample, restore = data["sample"], data["restore"]
    with (output / "图片对照.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["类型", "文件一", "文件二", "pHash 一", "pHash 二", "汉明距离",
                         "距离上限", "进入相似候选", "完全重复"])
        flag = lambda x: "是" if x else "否"
        for row in rows:
            writer.writerow([row["name"], row["left"], row["right"],
                             "'" + row["left_hash"], "'" + row["right_hash"],
                             row["distance"], RADIUS, flag(row["match"]), flag(row["exact"])])
    labels = {
        "缩放": "PNG 宽高各减半",
        "压缩": "JPEG 质量从 95 调至 25",
        "转码": "PNG 转为 BMP",
        "缩放并压缩": "宽高各减半，另存为 JPEG，质量 68",
        "裁边": "四边各裁去 12 像素",
        "不同场景": "三个场景的原图两两配对",
        "完全副本": "原图与逐字节复制的 PNG",
    }
    lines = []
    for name, label in labels.items():
        group = [r for r in rows if r["name"] == name]
        distances = "、".join(str(r["distance"]) for r in group)
        lines.append(f"| {label} | {distances} | {sum(r['match'] for r in group)} / {len(group)} "
                     f"| {sum(r['exact'] for r in group)} / {len(group)} |")
    table = "\n".join(lines)
    text = f"""# 图片与恢复验证

## 在软件里复现一次

1. 先复制旁边的“演示素材”文件夹。选择副本里的“待检测文件”，开启相似图片检测，距离上限设为 {RADIUS}，最小大小为 0，文件类型留空。
2. 本次实测共 {sample['files']} 个文件、{sample['groups']} 个重复组、{sample['redundancy']} 份多余副本，逻辑容量为 {sample['bytes']:,} 字节。两个空文件同组。同名或同大小但内容不同的两组反例均未被误列。全量计算与大小预筛选得出的每一组成员均与素材清单相同。
3. 打开“相似图片”，{sample['images']} 张图片产生 {sample['pairs']} 对相似候选。场景 1 的 PNG 原图与 PNG 完全副本属于同一个精确重复组，两者各自都可以和压缩图组成相似候选。
4. 选择保留“{restore['keeper']}”，只勾选“{restore['original']}”，预览后隔离。再在“下载副本”中创建同名文本文件并写入一行新内容。尝试恢复，确认系统阻止覆盖，再改名为“{restore['renamed']}”恢复。

脚本实测隔离文件仍在原卷。冲突发生时新文件与隔离内容都保留。改名恢复后，恢复文件与原件逐字节相同，均为 {restore['bytes']:,} 字节，新文件内容未改变。数据库依次记录了隔离成功、恢复失败、改名恢复成功。以上操作只在新建的测试副本中进行。

## 查看相似识别的边界

另用“图片对照样本”中的 {summary['files']} 张合成图独立扫描。三张原图均为 640 × 420 像素。下表限定为 {len(rows)} 对有已知关系的样本，详细文件名见“图片对照.csv”。汉明距离衡量两份 64 位 pHash 不同的位数。距离不超过 {RADIUS} 且未判定完全重复时，才进入相似列表。

| 测试方法 | 汉明距离 | 相似候选 | 完全重复 |
|---|---|---:|---:|
{table}

全部 {summary['all_pairs']} 种配对中，程序共返回 {summary['found']} 对相似候选，逐对穷举复核得到的名单和距离都一致。名单还包括变体之间的配对，所以数量多于表中的指定对照。相似判断保存后，重新加载数据库仍能读出。尝试把缩放图作为原图的精确副本生成清理计划时，系统拒绝了请求。

本组图片图形简单，缩放和转码后哈希距离可以为 0，文件字节仍有差异。裁边会改变构图，部分候选可能超出距离上限。三张合成原图只能用于功能验证，不能据此估计真实相册中的准确率。

## 复核记录

“验证结果.json”记录运行环境、逐项结果和两种扫描策略的读取量。“示例记录.sqlite3”是本次验证的脱敏快照，只用于查看表结构与记录。路径改为相对标签，设备及文件标识已移除，不要覆盖软件的实际数据库。

在源码 software 文件夹中执行 `.venv\\Scripts\\python.exe tools\\check_samples.py 新验证目录` 可重新生成报告。输出目录必须不存在。验证程序自行生成一次性数据，不会隔离已有素材或个人文件。
"""
    (output / "验证说明.md").write_text(text, encoding="utf-8-sig")


def run(output):
    output = output.resolve()
    if output.exists():
        raise FileExistsError("输出目录已存在，请使用新目录")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sample-check-", dir=output.parent) as folder:
        work = Path(folder)
        fixture = work / "演示素材"
        expected = create(fixture)
        root = fixture / "待检测文件"
        engine = Engine(work / "数据库")
        tid, sample = inspect_fixture(engine, root, expected)
        bundle = work / "验证结果"
        bundle.mkdir()
        pictures = bundle / "图片对照样本"
        tests = make_image_cases(root / "图片", pictures)
        cases, summary = inspect_images(engine, pictures, tests)
        restore = inspect_restore(engine, tid)
        save_snapshot(engine, work, bundle / "示例记录.sqlite3")
        data = dict(at=datetime.now().astimezone().isoformat(timespec="seconds"),
                    python=sys.version.split()[0], pillow=version("Pillow"),
                    imagehash=version("ImageHash"), sample=sample, image_cases=cases,
                    image_summary=summary, restore=restore)
        (bundle / "验证结果.json").write_text(json.dumps(data, indent=2, ensure_ascii=False),
                                             encoding="utf-8")
        report(data, bundle)
        bundle.rename(output)
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    result = run(parser.parse_args().directory)
    print(json.dumps(result, ensure_ascii=False, indent=2))
