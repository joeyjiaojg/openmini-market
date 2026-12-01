#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验公开市场 catalog 中的 zip 都已上传到最新 Release，且 sha256 一致。

本地自查（不联网）：
    python tools/check-release-assets.py --offline

CI：
    python tools/check-release-assets.py --repo joeyjiaojg/openmini-market \
        --token "$GITHUB_TOKEN"
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

API_TEMPLATE = "https://api.github.com/repos/{repo}/releases/latest"
UA = "openmini-market-asset-check"


def die(msg):
    print("ERROR: " + msg)
    sys.exit(1)


def http_json(url, token):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": UA,
    })
    if token:
        req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sha256_url(url):
    h = hashlib.sha256()
    size = 0
    # Release 资产是公开的，不把 token 发给跳转后的 CDN。
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=180) as resp:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def sha256_path(path):
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def find_local(name, roots):
    for root in roots:
        p = os.path.join(root, name)
        if os.path.isfile(p):
            return p
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""),
                    help="owner/repo，例如 joeyjiaojg/openmini-market")
    ap.add_argument("--catalog", default="catalog.json")
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""),
                    help="仅在线模式需要；读公开仓库可不传，但 CI 建议传")
    ap.add_argument("--offline", action="store_true",
                    help="用仓库本地文件代替 Release 资产，方便提交前自查")
    ap.add_argument("--assets-dir", default=".", help="离线模式查找 zip 的根目录")
    ap.add_argument("--require-sha", action="store_true",
                    help="强制每个应用都必须在 catalog 里声明 sha256")
    args = ap.parse_args()

    try:
        with open(args.catalog, encoding="utf-8") as fh:
            catalog = json.load(fh)
    except Exception as exc:
        die("读取 catalog 失败: %s" % exc)

    apps = catalog.get("apps") if isinstance(catalog, dict) else catalog
    if not isinstance(apps, list) or not apps:
        die("catalog 里没有 apps 列表")

    refs = {}
    tag = "(本地文件)"
    if args.offline:
        roots = [args.assets_dir, os.path.join(args.assets_dir, "apps")]
        for app in apps:
            name = app.get("file") or app.get("zip")
            if not name:
                continue
            p = find_local(name, roots)
            if p:
                refs[name] = ("path", p)
    else:
        if not args.repo:
            die("在线模式需要 --repo owner/repo")
        try:
            rel = http_json(API_TEMPLATE.format(repo=args.repo), args.token)
        except urllib.error.HTTPError as exc:
            die("读取最新 Release 失败: HTTP %s %s" % (exc.code, exc.reason))
        except Exception as exc:
            die("读取最新 Release 失败: %s" % exc)
        tag = rel.get("tag_name", "(unknown)")
        for asset in rel.get("assets", []):
            name = asset.get("name")
            url = asset.get("browser_download_url")
            if name and url:
                refs[name] = ("url", url)

    failures = []
    warnings = []
    checked = 0
    for app in apps:
        aid = app.get("id", "?")
        name = app.get("file") or app.get("zip")
        if not name:
            failures.append("%s: catalog 未声明 file/zip" % aid)
            continue
        kind_value = refs.get(name)
        if kind_value is None:
            failures.append("%s: 最新 Release %s 缺少资产 %s" % (aid, tag, name))
            continue

        expected = app.get("sha256")
        if not expected:
            if args.require_sha:
                failures.append("%s: catalog 未声明 sha256" % aid)
            else:
                warnings.append("%s: 未声明 sha256，只校验了资产存在" % aid)
            continue

        kind, value = kind_value
        try:
            got, size = sha256_path(value) if kind == "path" else sha256_url(value)
        except Exception as exc:
            failures.append("%s: 下载/读取 %s 失败: %s" % (aid, name, exc))
            continue
        checked += 1
        if got.lower() != str(expected).strip().lower():
            failures.append("%s: %s sha256 不匹配（catalog=%s，资产=%s，%d 字节）"
                            % (aid, name, str(expected)[:12], got[:12], size))

    print("市场资产校验：%d 个应用，最新 Release %s，校验哈希 %d 个" %
          (len(apps), tag, checked))
    for w in warnings:
        print("WARN  " + w)
    if failures:
        for f in failures:
            print("FAIL  " + f)
        print("\n发布前请先执行：gh release upload <tag> <zip...>")
        sys.exit(1)
    print("OK    所有 catalog 中的 zip 都在最新 Release 中，且已声明的 sha256 一致")


if __name__ == "__main__":
    main()
