# 作品数据看板

汇总多平台的视频与图文数据，提供总览、作品对比、发布详情和发布清单。支持官方号与员工号分类，以及员工号成员的数据归属和排行。

## 功能

- **总览**：查看发布数量、粉丝数、点赞、收藏、评论和转发；员工号支持成员排行、平台排行及单个成员的平台数据汇总。
- **作品对比**：相同作品跨平台合并展示，列表展示封面，单个平台可展示多张图片。支持平台多选、日期筛选、时间降序和互动指标排序。
- **对比基准**：可选择同平台平均数或上一条发布。有指标缺失、基准为零或缺少发布时间时，页面展示对应状态。
- **互动趋势**：按小时、日、月、年查看采样记录，鼠标悬停可查看对应数据。
- **发布详情**：展示各平台图片、标题、正文或副标题，以及原帖链接。多平台作品可按当前平台范围查看，入口位于作品对比的「发布详情」Tab。
- **发布清单**：支持待发布、已发布、已删除状态；可选择官方号或员工号，员工号需选择发布人。支持最多 9 张图片或 1 个视频，删除需要确认。列表和图形可切换，待发布与已发布图形按年月和日期排列，每条记录展示一张封面，点击后在下方查看完整内容。
- **图片缓存**：采集图片保存到看板目录，并使用同源地址展示。

首发时间未知但有编辑时间的作品，标注「首发未知」和「最后编辑时间」，列表排序与日期筛选使用编辑时间。「上一条发布」基准仍依赖发布时间。

## 快速开始

需要 Python 3、[ego lite](https://lite.ego.app/) 和可用的 `ego-browser` 命令。

```bash
git clone https://github.com/sylvanw98-lab/autoscrape.git
cd autoscrape
python3 -m pip install 'Pillow>=10,<12'
python3 preview.py
```

打开 [本地看板](http://localhost:8765/)。没有真实数据时，预览服务使用仓库中的示例数据。Windows 可将命令中的 `python3` 换成 `py`。

### 采集与导入

在 ego lite 中登录需要采集的创作者平台，然后运行：

```bash
python3 update.py
```

`update.py` 依次运行小红书、抖音、视频号采集器，写入 SQLite，并导出看板数据。部分平台采集失败时，其他结果仍会入库；退出码 `2` 表示存在采集失败的平台。

只导入已有采集结果：

```bash
python3 ingest.py
```

OpsKit 的「作品数据分析」读取本项目目录的导出与图片缓存。采集任务使用 `python3 update.py --local-only --json-status` 更新数据。用 `--platform` 指定一个创作者平台，用 `--import-only` 导入已有结果，用 `--collections-dir` 指定外部采集结果目录。
OpsKit 的官方号总览、作品对比和发布清单使用本看板的页面。手动发布记录和封面分别保存到访问 OpsKit 的浏览器的本地存储与 IndexedDB。

| 平台 | 数据来源 |
|---|---|
| 小红书、抖音 | 已登录的创作者页面及其加载的数据 |
| 视频号 | `fetch_channels.mjs` 使用已登录的视频号助手；公开链接补充结果可通过成员原始数据导入 |
| TikTok、Instagram、X | 同级 `Platform_traffic` 项目的 `outputs/local/collection-*.json` |
| YouTube | 海外结果导入入口，需外部采集服务提供结果 |
| 快手 | 员工账号公开数据通过成员原始数据导入，当前更新脚本没有对应采集器 |
| B站 | 界面入口，当前更新脚本没有对应采集器 |

平台是否有入口与是否取得数据是两种状态。缺失指标显示为「–」，没有数据的图表显示空状态。正文、多图、精确发布时间等字段取决于采集结果是否包含相应内容。

### 账号类型与数据归属

将 `config.example.env` 复制为 `config.env`。默认采集类型为官方号，可以按平台覆盖：

```dotenv
ACCOUNT_TYPE="official"
XHS_ACCOUNT_TYPE="alt"
CHANNELS_ACCOUNT_TYPE="alt"
```

支持 `XHS_ACCOUNT_TYPE`、`DOUYIN_ACCOUNT_TYPE` 和 `CHANNELS_ACCOUNT_TYPE`，值为 `official` 或 `alt`。采集前需要在浏览器中登录目标账号，配置项用于标记数据归属。

原始结果保存在 `data/raw/<账号类型>/`。`data/raw/members/*.json` 用于导入成员发布与粉丝数据，`data/account-ownership.json` 可配置已有来源的账号类型及成员归属。

### 成员配置

将 `dashboard/members.example.json` 复制为 `dashboard/members.json`，填写成员及账号主页：

```json
{
  "weights": { "impressions": 0.5, "likes": 1, "collects": 3, "shares": 3, "comments": 1.5 },
  "members": [
    {
      "id": "member-a",
      "name": "成员 A",
      "accounts": [{ "platform": "xhs", "home": "https://www.xiaohongshu.com/user/profile/ACCOUNT_ID" }]
    }
  ]
}
```

成员 `id` 用于数据绑定，`name` 用于界面显示。修改显示名称时保留 `id`，刷新页面即可更新成员列表和发布人选项。采集数据可通过成员标识、账号主页等信息绑定归属；手动添加的发布记录直接保存所选成员。

综合评分按曝光、点赞、收藏、转发、评论五项归一化后加权，默认满分为 9。曝光缺失时使用浏览或播放量。员工号总览统计国内外平台。

## 发布记录存储

手动添加的发布记录、状态及图片存储在当前浏览器的 `localStorage`，上传的视频存储在 `IndexedDB`。不同浏览器、设备或访问域名各自保存记录。

## 同一局域网访问

```bash
python3 preview.py --lan
```

将终端输出的局域网地址发给同事，访问设备需位于同一局域网，服务需保持运行。可用 `--port` 指定端口：

```bash
python3 preview.py --lan --port 8765
```

外网访问需要另行配置隧道或部署服务。部署时需同时提供 `dashboard/index.html`、`data.js`、`platform-icons/` 和 `media/`；成员功能还需要 `members.json`。

## 文件说明

| 路径 | 用途 |
|---|---|
| `dashboard/index.html` | 看板页面及交互 |
| `dashboard/data.example.js` | 预览用示例数据 |
| `dashboard/members.example.json` | 成员配置示例 |
| `fetch.mjs`、`fetch_douyin.mjs`、`fetch_channels.mjs` | 国内平台采集器 |
| `fetch_followers.mjs` | 粉丝数采集 |
| `update.py` | 采集、导入及可选上传 |
| `ingest.py` | 数据入库、作品合并、指标计算及导出 |
| `media_cache.py` | 图片下载与缓存 |
| `preview.py` | 本地或局域网预览服务 |
| `bump_build.py` | 更新页面版本标识 |
| `data/videos.db` | 本机 SQLite 数据库 |
| `dashboard/data.js`、`dashboard/media/` | 导出的看板数据与图片 |

修改页面后运行 `python3 bump_build.py` 更新版本标识。Python 脚本可通过 `python3 -m py_compile 文件名.py` 检查语法。

`data/`、`config.env`、`.upload_key`、`dashboard/data.js`、`dashboard/media/` 和 `dashboard/members.json` 均按仓库规则忽略，克隆代码后需配置或采集本机数据。

定时采集、备份和部署配置见 [自动化流程](docs/automation.md)。界面设计参考见 [设计说明](docs/design.md)。

## License

MIT
