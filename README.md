# tvbox-daily

TVBox / 影视仓 / OK影视 / FongMi 配置的**每日自动重建**仓库。

每天定时抓取多个公开配置源 → 合并成一个单仓配置 → 逐个探测站点可达性 → 产出**全量版**、**精简版**、**极速版**和**多仓索引**，并把结果自动提交回本仓库，客户端只要记住一个固定地址。

## 产出的三个文件

| 版本 | 文件 | 用途 |
|---|---|---|
| 全量版 | `output/tvbox.json` | 站点最多（近千个），覆盖面广，首启动稍慢 |
| 精简版 | `output/tvbox-lite.json` | 只保留体检通过的站点（默认 ≤180 个），启动快、失效少 |
| 极速版 | `output/tvbox-mini.json` | 只保留体检通过且响应最快的 100 个站点，老盒子 / 低配设备首选 |
| 多仓索引 | `output/multi.json` | `{"urls":[{"name","url"}]}` 结构，影视仓 V6 / OK影视 当「多仓源」用，可在 App 内切换本站极速版、精简版、全量版和三个上游源 |

## 客户端地址（本仓库已实测可用）

```
# 极速版，老盒子 / 低配设备首选
https://gh-proxy.com/https://raw.githubusercontent.com/oqoto/tvbox-daily/main/output/tvbox-mini.json

# 精简版，日常推荐
https://gh-proxy.com/https://raw.githubusercontent.com/oqoto/tvbox-daily/main/output/tvbox-lite.json

# 全量版
https://gh-proxy.com/https://raw.githubusercontent.com/oqoto/tvbox-daily/main/output/tvbox.json

# 多仓索引（影视仓 V6 / OK影视）
https://gh-proxy.com/https://raw.githubusercontent.com/oqoto/tvbox-daily/main/output/multi.json
```

国内直连 `raw.githubusercontent.com` 经常不通，所以默认带 `gh-proxy.com` 前缀。备选写法：

- `https://raw.githubusercontent.com/oqoto/tvbox-daily/main/output/tvbox-lite.json`（直连，能通时最快）
- `https://ghproxy.net/` + 上面的原地址（实测时通时不通，仅作备用）
- `https://cdn.jsdelivr.net/gh/oqoto/tvbox-daily@main/output/tvbox-lite.json`（jsDelivr，视网络而定）

如果你把仓库 fork 或迁移到别的账号，把地址里的 `oqoto` 换成新账号即可。

## 仓库结构

```
tvbox-daily/
├── .github/workflows/build.yml   # 定时任务：每天 05:10 / 17:10（北京时间）构建并提交
├── sources.json                  # 配置源清单、镜像回退顺序、精简版与极速版上限
├── scripts/build.py              # 抓取 + 合并 + 体检 + 输出，仅用标准库
└── output/
    ├── tvbox.json                # 全量版（自动生成，勿手改）
    ├── tvbox-lite.json           # 精简版（自动生成，勿手改）
    ├── tvbox-mini.json           # 极速版（自动生成，勿手改）
    ├── multi.json                # 多仓索引（自动生成，勿手改）
    └── manifest.json             # 本次构建报告：各源状态、数量、体检通过率
```

## 四个文件怎么用

| 壳子类型 | 填哪个 |
|---|---|
| TVBox / 影视仓 / OK影视（单仓） | 老设备用 `tvbox-mini.json`，日常用 `tvbox-lite.json`，要最全用 `tvbox.json` |
| 影视仓 V6 等支持「多仓」的壳子 | `multi.json`，导入后可在 App 内切换不同仓 |

`multi.json` 里的「本站」两项地址由 Actions 在构建时用 `GITHUB_REPOSITORY` / `GITHUB_REF_NAME` 自动拼接，**不用你手动改**；本地手动跑脚本时会写成 `OWNER/REPO` 占位符，属正常现象。

## 合并逻辑（关键点）

1. **站点去重**：按 `key` 去重；同 key 但内容不同的，给后来者加来源前缀保留，避免互相覆盖。
2. **spider 冲突处理**：三个源用的 jar 各不相同（qist 自建 jar、ysc 用伪装成 .png 的 jar、subHub 用它自己那份）。直接合并会有一批站点打不开，所以做法是：全局 `spider` 取站点最多的那一源的 jar，同时给依赖其它 jar 的 csp 站点**逐个补上自带的 `jar` 字段**，让它们不依赖全局 spider。
3. **直播 / 解析 / 规则 / 广告**：按 `name+url`、`name`、`name+hosts`、对象全文分别去重合并。
4. **精简版筛选**：对每个站点取探测地址（`api` 是 http 就用 `api`，否则从 `ext` 里挖第一个 http 地址），6 秒超时并发探测；**探测失败的站点直接丢弃**，通过的按来源优先级 + 响应耗时排序，取前 `lite_max` 个，并再按名称去重。

## 常用调整

- **改站点数量**：编辑 `sources.json` 里的 `lite_max`（精简版，默认 180）和 `mini_max`（极速版，默认 100）。调小说启动更快，调大会多覆盖一些源。
- **换/加配置源**：往 `sources.json` 的 `sources` 数组里加一项，`urls` 是按顺序尝试的镜像列表，第一个成功就用它；`jar` 用于给该源的 csp 站点补 jar。
- **改构建时间**：编辑 `.github/workflows/build.yml` 里的 `cron`。注意 GitHub 用 UTC，`10 21 * * *` 即北京时间 05:10，`10 9 * * *` 即 17:10。
- **手动跑一次**：仓库页面 → Actions → build-tvbox → Run workflow。

## 部署状态

本仓库已部署并跑通（2027-01-01 验证）：

- 公开仓库，`Actions → General → Workflow permissions` 已设为 **Read and write permissions**；
- 定时任务 `build-tvbox` **每天两次**：北京时间 **05:10** 与 **17:10** 自动构建并提交（失效源中午就能补一轮）；
- 稳定运行后产物：**全量 983 站 / 精简 180 站 / 极速版 100 站**（GitHub 美国节点体检通过 243/983）。

## 想搬到自己的账号（可选）

1. 直接 Fork 本仓库即可；也可以新建一个**公开**仓库（私有仓库的 raw 地址客户端取不到）。
2. 上传 `.github/`、`scripts/`、`sources.json`。网页上传不支持隐藏目录，可用 Add file → Create new file，文件名直接填 `.github/workflows/build.yml` 粘贴内容；或本地 `git clone` 后命令行推送。
3. Settings → Actions → General → Workflow permissions 选 **Read and write permissions**，否则定时任务提交不了结果。
4. Actions → build-tvbox → Run workflow 跑一次验证。
5. 把上面客户端地址里的 `oqoto` 换成你的账号。

## 已知限制

- **能测连通 ≠ 能出片**。体检只判断接口地址有没有响应，播放是否成功取决于源本身和你的网络。影视聚合源本身失效快，这是常态，所以才有每日重建。
- **体检结果受运行节点网络影响**。GitHub Actions 在美国的机器上跑，国内被墙而美国可达的源会被判定"通过"，反之亦然。想贴合本地实际情况，可以在自己电脑上跑 `python scripts/build.py` 生成一版再上传。
- **版权与合规**：配置内所有站点均来自第三方公开聚合，未获授权。仅供学习研究，请于 24 小时内删除，不要用于任何商业或公开传播用途。
