# reese84 破解与复用全流程（技能总结）

本文是 **两站实测** 后的完整方法沉淀：

| 案例 | 站点 | 结果 |
|---|---|---|
| 案例一 | `digital.bangkokair.com` | 令牌 + OAuth + 业务数据（39 行程 / 72 航段）全通 |
| 案例二 | `www.pokemoncenter.com` | 令牌签发成功、首页 200；业务数据被**第二层 DataDome** 拦住 |

结论先行：**不逆算法，补环境让它自己算。** 全程未启动浏览器进程。
跨站复用率约 80%（架构与补丁 100%，站点适配 20%）。

---

## 一、第一步：家族识别（决定后面全部路线）

不要看到 Incapsula 就套 reese84。**同厂不同产品，协议与令牌完全不同。**

### 1.1 判据速查

| 信号 | Incapsula / reese84 | Imperva ABP（原 Distil） |
|---|---|---|
| 响应头 | `X-Iinfo: ... NNNN RT(...) B12(...) U24` | 同左（可能都有） |
| Cookie | `visid_incap_*` / `incap_ses_*` | 同左 |
| 拦截页 | 内联 `<script src="/<随机词>/<随机串>?s=...">` | `<script src="/<随机词>">`（**无 `?s=`**） |
| 页面标记 | —— | `sessionStorage.setItem('distil_referrer', ...)` |
| 协议 | 先 `{"f":"gpc"}` 拿挑战数据，再提交 solution | **没有 GPC**，直接产出 solution |
| 令牌携带 | 头 `x-d-token` | 头 **`x-distil-token`**（或 cookie `_incap_abp`） |

### 1.2 脚本家族指纹（比 HTTP 层更可靠）

打开挑战脚本（通常 800 KB 上下），看内部结构：

```
window.atob("RAA2ADcARQAi...")     大 blob（600–670 K 字符）
var reese84;                        全局名
function a1_0x4828(...)             字符串解密器
function a1_0xdc94()                字符串表
_0x10ed33(0x1233) → reese84         模块 ID
getInterrogator → _0x268f69
interrogate    → _0x2c7172
```

**两站这些名字完全一致** → 同一构建家族，环境层可直接复用。

> `distil_referrer` 只是拦截页的遗留标记，**不能**据此判断 JS 家族。

### 1.3 还要检查有没有第二层

有的站点在上面再叠一家：

| 第三方 | 识别特征 |
|---|---|
| **DataDome** | 403 正文含 `geo.captcha-delivery.com/interstitial`；页面加载 `dd.pokemoncenter.com/tags.js` |
| Cloudflare | `cf-ray` / `__cf_bm` |

案例二就是 Imperva + DataDome 双层：**首页放行，商品页与全部 API 被 DataDome 403**。

> 关系要说清：reese84 通了不等于能拿数据。**先确认目标路径归谁管。**

---

## 二、协议流程（两种变体）

### 2.1 变体 A：带 GPC（案例一）

```
S0  GET 挑战页                          → 200，5,871 B（Imperva 拦截页）
    页面内联脚本拼出 sensor URL
S1  沙箱执行 sensor
    POST <sensor路径>?d=<host>  {"f":"gpc"}        → 200，406 B（挑战数据）
    POST <同一 endpoint>        solution           → 200，1,340–1,348 B（token）
S4  POST OAuth client_credentials                  → 200，970 B，expires_in=1799
S5  GET  业务接口 + Bearer + x-d-token              → 200，~64 KB
```

关键约束：**solution 必须提交到与本次 GPC 完全相同的 endpoint**（同源、同 path、同 query）。

### 2.2 变体 B：无 GPC（案例二）

```
S0  GET /                              → 200，1,051 B 拦截页 / 643 KB 挑战页（视 IP 而定）
S1  沙箱执行 sensor
    GET  <sensor路径>?<随机参数>&n=1   → 200，0 B（信标，非 GPC）
    POST <sensor路径>?d=<host>  solution → 200，692 B  {"token":"3:...:..."}
```

**没有 GPC，传感器照样产出 solution。**

那么"提交到哪"怎么确定？—— **从桥消息里读 solution 自带的 url，与 sensor 脚本路径做 sha256 比对**：

```
sha256("/vice-come-Soldenyson-it-non-Banquoh-Chare-Hart-C")
  = 7980683b1e4b5ea834bc448fbec5dfb468c282aba6e333f1c9992520bc3ff70d
solution 的 pathSha256 也是 7980683b...   → 完全一致
```

**结论**：solution 提交到 **sensor 脚本自身路径** + `?d=<host>`。形式与变体 A 相同，只是没有 GPC 前置。

### 2.3 令牌携带方式（必须实测，不能假设）

案例二实测矩阵（同一 token，同一时刻）：

| 携带方式 | 结果 |
|---|---|
| 裸请求 | 403（858 B） |
| 头 `x-d-token` | 403 blocked |
| **头 `x-distil-token`** | **200（199,775 B 真实页面）** |
| cookie `reese84` | 403 blocked |
| **cookie `_incap_abp`** | **200（同一份数据）** |
| cookie `x-d-token` | 403 |

**教训：头名是产品级的，不是站点级的——必须先跑这个矩阵，不要沿用上一站的。**

### 2.4 令牌形态也可能不同

| 站点 | 位置 | 形态 |
|---|---|---|
| 案例一 | 响应体 `token` → `x-d-token` 头 | 短 |
| 案例二 | 响应体 `token` → `x-distil-token` 头 | `3:<b64>:<b64>:<b64>:<b64>`，约 626–650 字符 |

两者都能被 `$.token` 判据命中，但**下游用法不同**，不能假定一样。

---

## 三、补环境方法论：怎么知道还缺什么

补环境本质是打地鼠——修好一个才暴露下一个。**定位不可靠就会退化成瞎猜。**

### 3.1 第一优先级：让观测可信

我们在这上面栽过两次，都导致完全错误的结论：

| 事故 | 后果 |
|---|---|
| vm 沙箱自带 `console` **不转发**到宿主 | 所有探针静默失效，得出"`proofOfWork` 从未调用"——实际调用 4–5 次、PoW 命中 1672 万次迭代 |
| `try` 塞进逗号表达式 `if(expr, try{...})` | 非法 JS，整个 sensor 解析失败，根本没跑 |
| Node 子进程 **stderr 被丢弃**（`stderr=DEVNULL`） | 执行崩溃无声无息；改为落盘后才看到真实报错 |

### 3.2 三条互相印证的定位线索

**① 失败对象是固定结构 → 当路标用**

```
{t: 25928, sr: <数字>, m: <188 字符 base64>, e: "<序列化异常>"}
```
多次运行形态一致 = 确定性失败，不是噪声。

**② 错误消息能反推唯一对象**

`errors[0].message` 长度 **54** → 恰好是
`"Cannot read properties of undefined (reading 'length')"` → 有对象读 `.length` 时是 undefined。

**③ VM 读取轨迹定点**

在属性读取基元（锚点 `A()[w()]`）插桩，记 `site / phase / seq / receiver / key / 是否抛错`：

```
seq 915994：读 window.history  → undefined
seq 915999：读它的 .length     → TypeError
```

---

## 四、环境补丁四件套（跨站通用，两站都靠它们）

### 1. 身份与原型层

问题：方法只挂在**实例**上，原型链为空。

```js
document.body.__proto__.removeChild   // → undefined
```

sensor 会先取 `__proto__` 上的方法存成别名再调用 → 拿到 undefined 即崩。

修法：建立完整原型链，并把方法**迁移到原型**：

```
HTMLElement → Element → Node → EventTarget

Node.prototype        : appendChild / removeChild / insertBefore / replaceChild / cloneNode / contains
Element.prototype     : getAttribute / querySelector / getBoundingClientRect / attachShadow …
EventTarget.prototype : addEventListener / removeEventListener / dispatchEvent
```

### 2. 状态快照层

```js
function installInitialHistory(window) {
  if ('history' in window) return;
  const history = {};
  Object.defineProperty(history, 'length', { get() { return 1; } });
  Object.defineProperty(window, 'history', { get() { return history; } });
}
```

**`length = 1` 有语义依据**：运行时只有一个全新文档、不支持导航，历史天然一条。
这个补丁消掉了追了几十轮的那个 `undefined['length']`。

### 3. 异步与事件层

iframe 插入后 `load` 不会自己触发（存根的 `appendChild` 只往数组里塞节点），而 sensor 在等它。
→ 插入后主动派发一次 `load`。**这不是伪造，真实浏览器里本来就会发生。**

### 4. 网络层

sensor 的 `fetch`/`XHR` 通过 stdio 转发给 Python，用真实 HTTP 发出：
同一 CookieJar、同一代理出口、同一 UA/Origin/Referer、单次串行、不跟随重定向。

---

## 五、接新站必查清单（★ 本文最有价值的部分）

案例二实测踩了 6 个坑，其中 5 个是**站点适配层**。接新站按顺序查：

| # | 检查项 | 症状 | 通用化修法 |
|---|---|---|---|
| 1 | **sensor URL 提取规则** | `Expected exactly one current sensor URL` | 别用站点特征正则；改为"同源 + 去扩展名的脚本路径" |
| 2 | **挑战页是不是 SPA** | `SyntaxError: Unexpected token ':'` | 执行内联脚本前过滤 `type=application/json / ld+json / template / importmap`，以及带 `src=` 的 |
| 3 | **页面是否取 `getElementsByTagName('script')[0]`** | `TypeError: reading 'parentNode'` | 执行页面前预注册一个 script 节点（设 `parentNode=head`） |
| 4 | **sensor 加载触发条件** | `sensor_not_registered` | 不要用站点专属路径正则；用 `isSensorSrc()`（原特征 + 无扩展名同源路径），并加 `if(!reese84) loadSensor()` 兜底 |
| 5 | **sensor 是否要读自己的 `src`** | `Unable to find a challenge script with src attribute ...` | 从页面 HTML 提取 sensor src → 预建 script 元素塞进 registry；并实现最小选择器引擎支持 `script[src=...]`（含 `*`/`^`/`$`） |
| 6 | **协议是否真是 GPC → 406 → solution** | `solution_target_mismatch` / `gpcRequests: 0` | 无 GPC 时退化为"solution endpoint == sensor 脚本 endpoint"；用 sha256 比对确认 |

### 两个实现细节（容易白改）

- **生成器会整行重写代码**：`blobs2` 这类语句由 `live-sensor.mjs` 的替换串生成，
  改 `run159.js` 无效，必须改生成器里的替换串。
- **模板字符串会吃掉反斜杠**：往模板里注入正则要写 `\\/`、`\\.`，否则生成出来的 JS 语法错误，
  而报错位置会指向文件末尾（`Unexpected token '^'`），极易误判。

### 环境层 vs 协议层的边界

| 层 | 复用性 | 说明 |
|---|---|---|
| 架构（vm 沙箱 + 存根 + 网络桥） | 100% | 两站一行结构没改 |
| 四件套补丁 | 100% | 案例二**没有**暴露新环境缺口 |
| 站点适配（上表 6 条） | 需逐站确认 | 前 5 条可通用化，第 6 条必须实测 |

---

## 六、判据纪律（不可混用）

| 级别 | 内容 | 能证明什么 |
|---|---|---|
| 一级（必要不充分） | `p` 非空、Base64 可解码、`bin1` 开头 | 只证明生成了候选载荷 |
| **二级（唯一充分）** | **业务接口 2xx JSON，且内容里能读出真实业务字段** | **真正有效** |

`405 / 401 / 403 / 200 拦截页 / captcha / 只有 token / data 为空` —— 全部不算成功。

补充纪律：

- 判据必须**亲眼看内容**（曾出现 `PIPELINE_OK`、谓词全 true、但正文未落盘）
- **n ≥ 3**，单次结果不可信
- 服务端把拦截页也用 **200** 返回——**状态码会骗人**
- 拿到 token 只说明"这一层过了"，**不代表能拿数据**（案例二就是明证）

---

## 七、两站实测对照

| 项 | 案例一（曼谷航空） | 案例二（pokemoncenter） |
|---|---|---|
| 家族 | Incapsula / reese84 | Imperva ABP（Distil 系）+ **DataDome** |
| 挑战页 | 5,871 B | 1,051 B 或 643 KB（视 IP） |
| sensor | 832–840 KB，每次变 | 813–820 KB |
| 协议 | GPC → 406 → solution | 无 GPC → solution |
| 令牌 | `x-d-token` | `x-distil-token` |
| 令牌长度 | 1,262–1,266 | 626–646 |
| 第二层 | 无 | **DataDome**（首页放行，API/商品页 403） |
| 业务数据 | ✅ 39 行程 / 72 航段 | ⛔ 被 DataDome 拦；仅首页可提取商品码与名称 |
| 会话护栏 | 120–180 s（自设） | 同 |
| 令牌是否绑出口 IP | **不绑**（实测：换 IP 与直连均 200） | 未测 |

---

## 八、最短复现路径

1. **先判家族**：看 `distil_referrer` / `?s=` / 有无 GPC，再看脚本指纹
2. **再查有没有第二层**：对目标业务路径发一次请求，看 403 正文是谁家的
3. **让观测可信**：确认沙箱日志能出来、Node stderr 落盘、插桩后 sensor 仍在跑
4. **别追版本**：每次抓当前线上样本直接执行
5. **找失败标记的结构**：失败对象是不变量，比随机异常好用
6. **用错误消息反推对象**：`reading 'length'` 就是有对象是 undefined
7. **一错一修，串行推进**：修好一个才会暴露下一个
8. **实测令牌携带方式**：头名/cookie 名跑矩阵，别沿用上一站
9. **最后一步才算数**：只有业务数据能宣告成功

> 这个任务的成本不在"补多少环境"，而在"能不能可靠地知道还缺什么"。

---

## 九、与其它 skill 的关系

| 场景 | 该用哪个 |
|---|---|
| 通用补环境、把浏览器 JS 搬到 Node 跑 | `env-patch` |
| 纯 AST 解混淆、字符串还原 | `ast-deobfuscate` |
| 定位加密参数入口 | `find-crypto-entry` |
| **reese84 / Imperva 专项、接新站适配** | **本文（及据此形成的 skill）** |

本文的定位是**专项**：它假设你已经决定用"补环境跑原脚本"的路线，
提供的是这条路线上**reese84 特有的**判断链、协议两种变体、以及接新站必查清单。

更多历史弯路见 [`犯错点.md`](犯错点.md)；运维排错见 [`运维手册.md`](运维手册.md)。
