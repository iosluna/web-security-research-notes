# 4Seller 登录与分类榜单研究

> **免责声明：**本案例仅用于学习与获授权测试。使用前确认账号权限、站点条款及适用法律，并遵守访问频率限制。

本目录整理 4Seller Web 登录会话、TikTok 商品分类榜单接口及 Python 示例。代码不含个人账号、密码、Cookie/Token 值、代理地址或代理凭据。

## 研究结论

- 登录请求提交账号标识；密码由前端按时间戳参与客户端加密。
- 图片验证码、登录与邮箱验证共用同一 HTTP 会话。爬虫直接使用登录会话中的当前 `userToken` Cookie，不硬编码、打印或落盘。
- 登录可能要求邮箱二次验证。发送验证码接口使用 `application/x-www-form-urlencoded`；验证接口使用 JSON。
- 分类榜单使用分页 POST，分类、地区、日期及分页参数放在 JSON 请求体中。需检查业务响应码及记录结构，不能只看 HTTP 状态。
- 邮箱验证码请求曾继承登录阶段的 JSON `Content-Type`，与抓包中的表单格式不符。单次请求覆盖为表单类型后，离线格式检查通过。

## 目录

- `code/login_session.py`：交互式登录，密码和邮箱验证码输入不回显；会话只在进程内传递。
- `code/category_list_crawler.py`：分类分页采集，结果写入本地 `code/output/`。
- [协议与排错记录](docs/protocol-and-troubleshooting.md)

## 环境与运行

Python 3.10+。安装依赖：

```powershell
python -m pip install requests pycryptodome ddddocr
```

在 `code` 目录运行：

```powershell
python category_list_crawler.py --help
python category_list_crawler.py --category Health --category "Beauty & Personal Care" --delay 2
```

按提示输入账号、密码；若要求邮箱验证，再输入邮箱验证码。默认分类仅为研究样本，不保证完整，可重复指定 `--category`。

代理为可选配置。需要代理时，在本机进程环境中设置 `FOURSELLER_PROXY`。代码只读取该值，不打印或保存。不要把代理 URL、代理池地址或凭据写入脚本、命令历史或公开提交。示例不包含个人代理池适配器。

## 公开归档边界

- 不归档 HAR、账号密码池、邮箱验证码、会话 Cookie/Token、原始响应或采集结果。
- 不归档代理池地址、代理账号密码、IP、端口或本机代理配置。
- 输出目录及凭据文件已加入忽略规则；发布前仍检查暂存区和提交历史。
- 接口与站点策略可能变化；本文仅记录研究时观察，不保证当前有效。

文档及代码仅用于学习、授权测试与合规研究。使用者须自行确认授权并遵守站点条款、隐私和数据保护要求。
