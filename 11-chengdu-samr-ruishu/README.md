# 成都市市场监督管理局

瑞数挑战与列表接口 XHR 改写案例。运行代码按职责整理为两条路线；原始材料及本地抓包不纳入公开案例目录。

## 路线

### sdenv：接口调用

当前可用路线。`ProtocolClient` 维护同一 HTTP 会话，处理 400/412 挑战，执行同源页面脚本并捕获页面生成的最终 XHR URL，再由 Python 会话请求接口。

从 `code/` 运行：

```powershell
python call_list_api.py
```

首次运行前，在 `code/sdenv/` 安装 Node 依赖：`npm ci`。Python 需要 `requests`。项目记录显示该路线于 2026-10-26 曾返回 HTTP 200；本次整理未重新请求目标站点。

### env：补环境诊断

旧 Node VM 实验路线，用于按 HAR 样本诊断挑战脚本依赖的浏览器 API，不是接口成功路线。

本地持有获准使用的 HAR 时，将其放在 `code/scjg.chengdu.gov.har`，然后从 `code/` 执行：

```powershell
node env/run.js
```

HAR、运行输出及动态 eval 文件均被忽略，不要提交到公开仓库。无 HAR 时此诊断入口不能运行。

## 目录

- `code/call_list_api.py`、`code/list_api.py`：接口调用入口与实现。
- `code/sdenv/`：当前 sdenv 客户端、Node runner 和依赖清单。
- `code/env/`：旧补环境实验代码。
- `docs/ruishu-xhr-replay.md`：请求链路与验收边界。

## 公开仓库约定

不提交 HAR、Cookie、认证头、代理凭据、个人数据、运行输出或动态 eval 源码。`.gitignore` 已排除本地 HAR 和生成文件。项目根目录 `README.md` 维护案例索引。
