# 已解决网点反爬案例

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

按网点分别整理已完成案例的反爬、解决思路及代码；另附方法记录与分析类文档（只写判断与思路，不含操作细节）。

## 案例索引

| 网点 | 反爬问题与解决方向 | 分站文档 |
|---|---|---|
| 湖南省税务局 | HTTP 412 / MMB JavaScript 挑战；执行挑战脚本生成 Cookie，并在原会话重放请求 | [案例说明](01-hunan-tax-mmb/README.md) |
| 中国专利网 | 瑞数动态挑战；在浏览器仿真 DOM 会话中初始化挑战并发起检索 | [案例说明](02-cnipa-ruishu/README.md) |
| 海关信用系统（月度数据） | HTTP 412 JavaScript 挑战；处理 Cookie 域、过期时间及 HttpOnly 属性 | [案例说明](03-customs-412/README.md) |
| 工信部电信业务综合管理企业查询 | 图形验证码与会话校验；同一会话取码、识别并提交查询 | [案例说明](04-miit-captcha/README.md) |
| 全国排污许可证管理平台 | 拼图滑块、SHA-1 签名及 AES 加密校验参数 | [案例说明](05-envsc-slider/README.md) |
| 北京首都国际机场航班信息 | AES 加密握手及 WebSocket / MessagePack 数据通道 | [案例说明](06-bdia-flight/README.md) |
| 新浪投诉搜索 | 搜索接口 SHA-256 签名与分页请求 | [案例说明](07-sina-complaint/README.md) |
| POI86 地理数据 | 图形验证码、会话复用及 GeoJSON ZIP 响应解析 | [案例说明](08-poi86-captcha/README.md) |
| ICKEY / 云汉搜索 | 获取动态签名脚本并生成搜索参数 `p` | [案例说明](09-ickey-param-sign/README.md) |
| 易车汽车参数接口 | 生成 `x-sign`，并在网页 challenge 中构造天御 `tws2_*` Cookie | [案例说明](10-yiche-api-sign/README.md) |
| 成都市市场监督管理局 | 瑞数 400/412 挑战与动态 XHR URL 改写；拆分 sdenv 接口调用和旧 VM 补环境诊断 | [案例说明](11-chengdu-samr-ruishu/README.md) |
| 大然航空机票搜索 | 注册/登录 MD5 口令与会话 Cookie `sid`/`tn`；按城市矩阵调用搜索接口，设备指纹上报未阻断业务 | [案例说明](12-bingtrip/README.md) |
| 4Seller 商品分类榜单 | 登录密码客户端加密、`userToken` 会话复用、图片验证码及可选邮箱二次验证；记录分类列表分页协议和表单 Content-Type 排错 | [案例说明](13-4seller/README.md) |

## 分析 / 方法记录

| 主题 | 内容 | 文档 |
|---|---|---|
| Amazon 电商数据 | 多层访问控制叠加下的可行性、覆盖率与数据口径评估；仅黑盒观察，不含绕过细节 | [分析报告](14-Amazon/README.md) |
| 阿里系 acw_sc__v2 动态参数挑战 | 代次判定、脚本可改性判断、未知量求解与闭环验证的研究思路；不含实现 | [方法记录](15-某里acw_sc__v2研究文档/README.md) |
| Imperva / reese84 动态挑战 | 补环境执行器实测记录：家族识别（Incapsula 与 Imperva ABP/Distil）、两种协议变体、令牌携带方式实测、接新站必查清单；两站验证（一站点取得业务数据，另一站点令牌签发成功但业务数据被第二层 DataDome 阻断） | [流程与心得](16-Reese84/reese84流程.md) · [犯错点](16-Reese84/犯错点.md) |
| 设备检查类动态挑战（DataDome） | 研究思路：链路分层、判定依据定位、环境一致性取舍、浏览器参与的混合方案与资源取舍；不含实现细节 | [研究思路](17-datadome/README.md) |
| 上海网上房地产 | 瑞数 v6 动态 Cookie 与 XHR URL 后缀；纯算 Cookie + sdenv 窗口批量预签，一手房业务接口与字段记录 | [案例说明](18-上海房地产rsv6/README.md) |

## 目录结构

```text
README.md
├── LICENSE
├── 01-hunan-tax-mmb/
│   ├── README.md
│   └── code/
│       ├── pass_412.py
│       └── solve_mmb_cookie.js
├── 02-cnipa-ruishu/
│   ├── README.md
│   └── code/
│       ├── cnipa_client.js
│       └── package.json
├── 03-customs-412/
│   ├── README.md
│   └── code/
│       ├── env_core.js
│       ├── helpers.py
│       ├── protocol_client.py
│       └── run.js
├── 04-miit-captcha/
│   ├── README.md
│   └── code/captcha_client.py
├── 05-envsc-slider/
│   ├── README.md
│   └── code/integrated_reference.py
├── 06-bdia-flight/
│   ├── README.md
│   └── code/flight_list.py
├── 07-sina-complaint/
│   ├── README.md
│   └── code/signature.py
├── 08-poi86-captcha/
│   ├── README.md
│   └── code/poi_client.py
├── 09-ickey-param-sign/
│   ├── README.md
│   └── code/
│       ├── ickey_challenge.js
│       └── ickey_signer.py
├── 10-yiche-api-sign/
│   ├── README.md
│   └── code/
│       ├── yiche_sign.py
│       └── tianyu_cookie.py
├── 11-chengdu-samr-ruishu/
│   ├── README.md
│   ├── docs/ruishu-xhr-replay.md
│   └── code/
│       ├── call_list_api.py
│       ├── list_api.py
│       ├── .gitignore
│       ├── env/
│       └── sdenv/
├── 12-bingtrip/
│   ├── README.md
│   ├── docs/interfaces.md
│   └── code/
│       ├── register_email.py
│       ├── login_session.py
│       ├── search_crawler.py
│       ├── proxy_pool.py
│       └── .gitignore
├── 13-4seller/
│   ├── README.md
│   ├── docs/protocol-and-troubleshooting.md
│   └── code/
│       ├── login_session.py
│       ├── category_list_crawler.py
│       └── .gitignore
├── 14-Amazon/
│   └── README.md
├── 15-某里acw_sc__v2研究文档/
│   └── README.md
├── 16-Reese84/
│   ├── reese84流程.md
│   └── 犯错点.md
├── 17-datadome/
│   └── README.md
└── 18-上海房地产rsv6/
    └── README.md
```

分站 README 介绍该网点的解决思路、代码入口、运行依赖及验收边界；分析 / 方法记录类文档只写判断依据与思路，不含实现细节。HTTP 200 不单独等于业务成功；目标策略变化后需重新验证。

## 使用注意

- 仅用于本人有权访问的数据、授权测试及安全研究；使用前确认目标网站服务条款和适用法律，不绕过访问控制开展未授权采集。
- 尊重网站 robots、频率限制及个人信息/数据保护要求；控制请求速率，避免影响目标服务。遇到验证码、封禁或权限提示时应停止并确认授权，不持续规避限制。
- 文档中的站点策略、接口和验证结果来自整理时的记录，不保证当前有效；先小规模验证业务响应，再决定是否继续。
- 不要提交账号密码、Cookie、API Key、代理凭据、个人数据或生产响应样本；通过环境变量或本地安全配置提供敏感参数。
- 各案例依赖和第三方库有各自许可；使用、分发前检查其许可证及目标站点条款。仓库 MIT 许可不替代第三方组件许可，也不授予访问目标站点的授权。

## License

本仓库文档及原创代码按 [MIT License](LICENSE) 发布。第三方依赖、站点资源及明确注明来源的材料不包含在本许可授予范围内。

免责声明：本仓库仅供学习、授权测试与合规研究。使用者须自行确认授权并遵守适用法律、隐私和数据保护要求；维护者不对未授权使用或由此造成的损失承担责任。


