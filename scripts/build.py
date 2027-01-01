#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TVBox 配置每日构建脚本。

职责：
  1. 抓取 sources.json 中列出的多个公开配置源（带镜像回退）；
  2. 合并为一个「单仓配置」，按 key / name 去重，处理各源 spider jar 不一致的问题；
  3. 逐个探测站点接口可达性，产出一个启动更快的「精简版」；
  4. 输出 output/tvbox.json、output/tvbox-lite.json、output/manifest.json。

仅依赖标准库，GitHub Actions 的 ubuntu-latest + setup-python 可直接运行。
"""

import concurrent.futures as cf
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "output")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) TVBoxBuilder/1.0 (+https://github.com)"
PROBE_TIMEOUT = 6
PROBE_WORKERS = 48
URL_RE = re.compile(r"https?://[^\s\"',}\]\)]+")
# 国内加速前缀，2027-01 实测可用（gh-proxy.org 已失效，不要用）
GH_PROXY = "https://gh-proxy.com/"

CST = timezone(timedelta(hours=8))


def log(*args):
    print(*args, flush=True)


def fetch_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8", "ignore"))


def fetch_first(urls, label):
    errors = []
    for u in urls:
        try:
            data = fetch_json(u)
            if isinstance(data, dict) and data.get("sites"):
                log(f"  [ok] {label}: {u}  sites={len(data.get('sites') or [])}")
                return data, u
            errors.append(f"{u}: 结构异常（无 sites）")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{u}: {exc}")
    log(f"  [fail] {label}: " + " | ".join(errors))
    return None, None


def first_url_from(value):
    """从 ext 这类可能是字符串/字典/列表的字段里挖出第一个 http 地址。"""
    if isinstance(value, str):
        match = URL_RE.search(value)
        return match.group(0) if match else None
    if isinstance(value, (dict, list)):
        match = URL_RE.search(json.dumps(value, ensure_ascii=False))
        return match.group(0) if match else None
    return None


def probe_target(site):
    api = site.get("api")
    if isinstance(api, str) and api.startswith("http"):
        return api, "api"
    ext_url = first_url_from(site.get("ext"))
    if ext_url:
        return ext_url, "ext"
    return None, None


def probe(site):
    url, kind = probe_target(site)
    key = site.get("key")
    if not url:
        return key, None, False
    started = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA}, method="GET")
        with urllib.request.urlopen(req, timeout=PROBE_TIMEOUT) as resp:
            snippet = resp.read(2048)
            cost = int((time.time() - started) * 1000)
            ok = resp.status < 400 and len(snippet) > 0
            return key, cost, ok
    except urllib.error.HTTPError as exc:
        cost = int((time.time() - started) * 1000)
        return key, cost, exc.code in (200, 206, 301, 302, 403, 405)
    except Exception:  # noqa: BLE001
        return key, None, False


def merge_sources(loaded, jar_overrides):
    """loaded: [(id, name, json)]；返回合并后的配置字典与统计。"""
    sources = []
    for sid, name, data in loaded:
        sites = []
        jar = jar_overrides.get(sid)
        for site in data.get("sites") or []:
            if not site.get("key"):
                continue
            if jar and site.get("type") == 3 and not site.get("jar"):
                site["jar"] = jar
            site["__src"] = sid
            sites.append(site)
        sources.append(
            {
                "id": sid,
                "name": name,
                "spider": data.get("spider"),
                "wallpaper": data.get("wallpaper"),
                "logo": data.get("logo"),
                "danmaku": data.get("danmaku"),
                "headers": data.get("headers"),
                "proxy": data.get("proxy"),
                "sites": sites,
                "lives": data.get("lives") or [],
                "parses": data.get("parses") or [],
                "rules": data.get("rules") or [],
                "ads": data.get("ads") or [],
                "flags": data.get("flags") or [],
                "doh": data.get("doh") or {},
                "hosts": data.get("hosts") or [],
            }
        )

    primary = max(sources, key=lambda s: len(s["sites"]))

    sites, seen_keys, stats = [], {}, {}
    for src in sources:
        kept = 0
        for site in src["sites"]:
            key = str(site["key"]).strip()
            if key in seen_keys:
                key = f'{src["id"]}_{key}'
                if key in seen_keys:
                    continue
            site["key"] = key
            seen_keys[key] = True
            sites.append(site)
            kept += 1
        stats[src["id"]] = kept

    def dedup(items, keyfn):
        out, seen = [], set()
        for item in items:
            k = keyfn(item)
            if k in seen:
                continue
            seen.add(k)
            out.append(item)
        return out

    lives = dedup(
        [l for s in sources for l in s["lives"]],
        lambda x: f'{x.get("name")}|{x.get("url")}',
    )
    parses = dedup(
        [p for s in sources for p in s["parses"]],
        lambda x: f'{x.get("name")}|{x.get("url")}',
    )
    rules = dedup(
        [r for s in sources for r in s["rules"]],
        lambda x: f'{x.get("name")}|{x.get("hosts")}',
    )
    ads = dedup(
        [a for s in sources for a in s["ads"]],
        lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True),
    )
    flags = dedup([f for s in sources for f in s["flags"]], lambda x: str(x))
    # doh 在不同配置里可能是 {"name": "url"} 字典，也可能是 [{"name","url"}] 数组
    doh_map, doh_list = {}, []
    for s in sources:
        raw_doh = s["doh"]
        if isinstance(raw_doh, dict):
            for k, v in raw_doh.items():
                doh_map.setdefault(k, v)
        elif isinstance(raw_doh, list):
            for item in raw_doh:
                marker = json.dumps(item, ensure_ascii=False, sort_keys=True)
                if marker not in doh_list:
                    doh_list.append(marker)
    if doh_map:
        doh = doh_map
    else:
        doh = [json.loads(marker) for marker in doh_list]

    merged = {
        "spider": primary.get("spider"),
        "wallpaper": primary.get("wallpaper"),
        "logo": primary.get("logo"),
        "warningText": "本配置由 GitHub Actions 每日自动合并生成，仅供学习研究，请于 24 小时内删除。",
        "sites": sites,
        "lives": lives,
        "parses": parses,
        "doh": doh,
        "rules": rules,
        "flags": flags,
    }
    for field in ("danmaku", "headers", "proxy"):
        if primary.get(field):
            merged[field] = primary[field]
    hosts = dedup([h for s in sources for h in s["hosts"]], lambda x: str(x))
    if hosts:
        merged["hosts"] = hosts
    if ads:
        merged["ads"] = ads

    return merged, primary, stats


def build_lite(merged, health, lite_max, source_rank):
    """按探测结果挑选站点：通得过体检的优先，其次按响应耗时、来源优先级排序。"""
    scored = []
    for site in merged["sites"]:
        key = site["key"]
        result = health.get(key)
        ok, cost = (result if result else (False, None))
        probe_url, kind = probe_target(site)
        untestable = probe_url is None
        rank = source_rank.get(site.get("__src"), 9)
        # 无法探测的站点（纯 csp 类、无 http 线索）排最后
        bucket = 0 if ok else (2 if untestable else 1)
        scored.append((bucket, rank, cost if cost is not None else 10 ** 6, key, site))

    scored.sort(key=lambda x: (x[0], x[1], x[2]))

    picked, seen_names, seen_key = [], set(), set()
    for bucket, rank, cost, key, site in scored:
        if len(picked) >= lite_max:
            break
        if bucket == 1:  # 探测失败的直接丢弃
            continue
        name = str(site.get("name") or key)
        if name in seen_names:
            continue
        new_key = str(site.get("key")).strip()
        if new_key in seen_key:  # 兜底：key 归一化后再冲突就加后缀
            new_key = f"lite{len(picked)}_{new_key}"
        seen_names.add(name)
        seen_key.add(new_key)
        site = {k: v for k, v in site.items() if k != "__src"}
        site["key"] = new_key
        picked.append(site)

    lite = dict(merged)
    lite["sites"] = picked
    lite["warningText"] = (
        "本配置为精简版：仅保留体检通过的站点，仅供学习研究，请于 24 小时内删除。"
    )
    return lite


def strip_internal(cfg):
    cfg = dict(cfg)
    cfg["sites"] = [{k: v for k, v in s.items() if k != "__src"} for s in cfg["sites"]]
    return cfg


def domestic(url):
    """给 raw.githubusercontent.com 地址加国内加速前缀（多仓文件会被电视端直接抓取）。"""
    if isinstance(url, str) and url.startswith("https://raw.githubusercontent.com/"):
        return GH_PROXY + url
    return url


def write_multi(path, manifest_sources, repo, branch):
    """生成多仓索引文件：{"urls":[{"name","url"}]}，影视仓 V6 / OK影视 可直接当多仓源用。"""
    base = f"https://raw.githubusercontent.com/{repo}/{branch}/output/"
    urls = [
        {"name": "本站·精简版", "url": domestic(base + "tvbox-lite.json")},
        {"name": "本站·极速版", "url": domestic(base + "tvbox-mini.json")},
        {"name": "本站·全量版", "url": domestic(base + "tvbox.json")},
    ]
    for item in manifest_sources:
        if item.get("url") and item.get("ok"):
            urls.append({"name": item["name"], "url": domestic(item["url"])})
    payload = {"urls": urls}
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    return len(urls)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(ROOT, "sources.json"), "r", encoding="utf-8") as fh:
        conf = json.load(fh)

    lite_max = int(conf.get("lite_max", 180))
    source_rank = {}
    loaded = []
    source_report = []

    log("== 抓取配置源 ==")
    for item in conf["sources"]:
        data, used = fetch_first(item["urls"], item["id"])
        source_report.append(
            {"id": item["id"], "name": item.get("name", item["id"]), "url": used, "ok": data is not None}
        )
        if data:
            source_rank.setdefault(item["id"], len(source_rank))
            loaded.append((item["id"], item.get("name", item["id"]), data))

    if not loaded:
        log("所有配置源均抓取失败，保留上一版输出。")
        return 1

    log("== 合并 ==")
    jar_overrides = {i["id"]: i["jar"] for i in conf["sources"] if i.get("jar")}
    merged, primary, per_source = merge_sources(loaded, jar_overrides)
    log(f"  站点 {len(merged['sites'])}（{per_source}）  直播 {len(merged['lives'])}  "
        f"解析 {len(merged['parses'])}  规则 {len(merged['rules'])}")
    log(f"  全局 spider 取自 {primary['id']}")

    log("== 站点体检 ==")
    health = {}
    with cf.ThreadPoolExecutor(max_workers=PROBE_WORKERS) as pool:
        futures = [pool.submit(probe, s) for s in merged["sites"]]
        for fut in cf.as_completed(futures):
            key, cost, ok = fut.result()
            health[key] = (ok, cost)
    ok_count = sum(1 for ok, _ in health.values() if ok)
    log(f"  体检通过 {ok_count} / {len(health)}")

    lite = build_lite(merged, health, lite_max, source_rank)
    log(f"  精简版保留 {len(lite['sites'])} 个站点")

    mini_max = int(conf.get("mini_max", 100))
    mini = build_lite(merged, health, mini_max, source_rank)
    mini["warningText"] = "本配置为极速版：只保留体检通过且响应最快的站点，仅供学习研究，请于 24 小时内删除。"
    log(f"  极速版保留 {len(mini['sites'])} 个站点")

    full_out = strip_internal(merged)
    stamp = datetime.now(CST).strftime("%Y-%m-%d %H:%M")

    for path, cfg in (
        (os.path.join(OUT_DIR, "tvbox.json"), full_out),
        (os.path.join(OUT_DIR, "tvbox-lite.json"), lite),
        (os.path.join(OUT_DIR, "tvbox-mini.json"), mini),
    ):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(cfg, fh, ensure_ascii=False, separators=(",", ":"))
        log(f"  写入 {os.path.relpath(path, ROOT)}  {os.path.getsize(path)} bytes")

    repo = os.environ.get("GITHUB_REPOSITORY") or "OWNER/REPO"
    branch = os.environ.get("GITHUB_REF_NAME") or "main"
    multi_path = os.path.join(OUT_DIR, "multi.json")
    multi_count = write_multi(multi_path, source_report, repo, branch)
    log(f"  写入 {os.path.relpath(multi_path, ROOT)}  多仓 {multi_count} 项（{repo}@{branch}）")

    manifest = {
        "generated_at_cst": stamp,
        "sources": source_report,
        "per_source_sites": per_source,
        "spider": merged["spider"],
        "full": {
            "sites": len(full_out["sites"]),
            "lives": len(full_out["lives"]),
            "parses": len(full_out["parses"]),
            "rules": len(full_out["rules"]),
        },
        "multi": {"entries": multi_count, "repo": repo, "branch": branch},
        "lite": {
            "sites": len(lite["sites"]),
            "lives": len(lite["lives"]),
            "parses": len(lite["parses"]),
            "rules": len(lite["rules"]),
        },
        "mini": {
            "sites": len(mini["sites"]),
            "lives": len(mini["lives"]),
            "parses": len(mini["parses"]),
            "rules": len(mini["rules"]),
        },
        "health": {"probed": len(health), "passed": ok_count},
    }
    with open(os.path.join(OUT_DIR, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    log("完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
