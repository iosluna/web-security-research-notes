# 接口与鉴权记录

> 仅用于个人学习与安全研究，请勿用于任何商业用途。

站点 `bingtrip.cn`，前端版本 `v2.02.201`（Vue 单页应用）。以下内容来自本地抓包与接口验证记录，目标策略可能变化，使用前重新核对。

## 1. 会话模型

| 凭证 | 形态 | 来源 | 说明 |
|---|---|---|---|
| `sid` | `BPUS` + 32 位 hex | `/bingtrip/usr/login` 响应 `data.sid` | 业务接口的会话 ID |
| `tn` | 16 字节 base64（含 `+` `/` `=`） | 同上，`data.tn` | 每次登录都会变；与 `sid` 成对使用 |

Cookie 由页面自行写入，服务端不下发 `Set-Cookie`。业务请求需要 `Cookie: sid=...; tn=...`，其余 Cookie（`show_lang`、`currency`）只影响语言和币种。

实测对照（同一条搜索请求）：

| 请求携带 | 结果 |
|---|---|
| Cookie 带 `sid` + `tn` | 200，正常返回报价 |
| Cookie 只带 `sid` | 401 |
| Cookie 不带 `sid`/`tn` | 401 |
| Cookie 正确、查询串 `sid` 留空 | 200（与带 `sid` 结果一致） |

结论：鉴权看 Cookie 里的一对 `sid`/`tn`，查询串 `sid` 不参与校验。

## 2. 注册

```
GET /bingtrip/usr/apply_email
    ?user=<email>&pwd=<md5(password)>&lang=zh-cn&_=<random>
```

| 参数 | 说明 |
|---|---|
| `user` | 邮箱 |
| `pwd` | 明文密码的 32 位小写 MD5，无盐、无拼接 |
| `lang` | `zh-cn` / `zh-hk` / `en`，由页面语言映射 |
| `_` | 前端请求封装附加的随机数，仅用于避免缓存 |

成功：`{"ret":10000,"msg":"获取成功","ver":1,"data":null}`。提交后账号处于待邮箱验证状态，需另走验证码接口完成激活（本案例未实现该步）。

前端校验规则（仅客户端）：邮箱符合常规正则；密码长度 ≥ 6，且同时包含大写、小写和（数字或符号）。

## 3. 登录

```
GET /bingtrip/usr/login
    ?user=<email>&pwd=<md5(password)>&verify_code=&_=<random>
```

成功：

```json
{"ret":10000,"msg":"获取成功","ver":1,
 "data":{"tn":"<base64-token>","sid":"BPUS<32-hex>"}}
```

`verify_code` 正常流程为空；触发风控时后端才要求验证码。同一账号可重复登录，每次下发新的 `sid`/`tn`，旧会话未观察到立即失效。

校验会话是否可用：

```
GET /bingtrip/usr/info?sid=<sid>&_=<random>
Cookie: show_lang=zh; currency=CNY; sid=<sid>; tn=<tn>
```

返回 `data.uid`、`data.email` 等账号信息，可用来确认 `sid`/`tn` 组合是否有效。

## 4. 搜索

```
GET /bingtrip/search
    ?currency=CNY&sid=<sid>&tripType=1
    &depart_city=CAN&arrive_city=SIN&depart_day=2026-11-22&return_day=
    &depart_type=1&arrive_type=1&adultNumber=1&childNumber=0&infantNumber=0
    &classGrade=all&is_nonstop_only=no&languageType=1&_=<random>
```

| 参数 | 取值 | 说明 |
|---|---|---|
| `currency` | `CNY` | 币种 |
| `sid` | 会话 ID 或空 | 不参与校验，见第 1 节 |
| `tripType` | `1` | 单程 |
| `depart_city` / `arrive_city` | 三字城市码 | 必须是城市码，不是机场码 |
| `depart_day` | `YYYY-MM-DD` | 出发日期，可售日期范围由 `/constant/sale_time` 给出（本次记录为 2–366 天） |
| `depart_type` / `arrive_type` | `1` | 城市级搜索 |
| `adultNumber` / `childNumber` / `infantNumber` | `1` / `0` / `0` | 乘客数 |
| `classGrade` | `all` / `ecnomy` | 舱位等级（站点原样拼写） |
| `is_nonstop_only` | `no` / `yes` | 是否仅直飞 |
| `languageType` | `1` | 语言 |

成功响应结构：

```json
{"ret":10000,"msg":"成功","ver":1,
 "data":{"international":0,"routings":[
   {"adultPrice":1737,"adultTax":610,"childPrice":1737,"childTax":610,
    "invoiceType":"E","planCategory":0,"minPassengerCount":1,"maxPassengerCount":5,
    "fromSegments":{"carrier":"FD","depAirport":"CAN","arrAirport":"SIN",
      "depTime":"202611032125","arrTime":"202611040715",
      "transferCount":2,"stopCount":0,"total_duration_time":590,
      "cabinGrade":"Y","arrCrossDay":1,"transit":"直达",
      "segments":[{"carrier":"AK","flightNumber":"AK117","depAirport":"CAN",
                   "arrAirport":"KUL","depTime":"202611032125",
                   "arrTime":"202611040140","cabin":"A","cabinGrade":"Y",
                   "aircraftCode":"JET","duration_time":null}]}}]}}
```

- `fromSegments` 是去程整体，`segments[]` 是逐航段；中转次数按航段数减一计算更可靠，原字段 `transferCount` 与航段数并不总是一致。
- `depTime`/`arrTime` 为 `yyyyMMddHHmm` 本地时间字符串。
- `total_duration_time` 单位是分钟。
- 无票：`{"ret":40001,"msg":"查询无航班","data":null}`，属正常结果，应在采集时单独标记而不是当失败重试。

## 5. 常量表

| 接口 | 内容 | 规模 |
|---|---|---|
| `GET /bingtrip/constant/city_list?sid=constant` | 城市码、中英文名、所属国家 | 约 10,753 条 |
| `GET /bingtrip/constant/airport_list?sid=constant` | 机场码与所属 `cityCode` | 约 11,491 条 |

字段：`city_list` 为 `cityZhname`、`cityEnname`、`cityCode`、`countryZhname` 等；`airport_list` 为 `code`、`cityCode`、`zhname`、`enname`。

## 6. 设备指纹接口

页面启动时上报两类设备特征，均为可选旁路：

- `POST /bingtrip/putInfo`：JSON，含 UA、屏幕尺寸、Canvas/WebGL 哈希、插件列表、字体探测等。
- `POST https://www.bingtrip.cn/bingtrip/putInfoBase`：表单 `baseStr=btoa(json)`，内容为 Akamai 风格 sensor data（canvas、WebGL、权限、字体、语音合成特征等）。

本次记录中两者均返回 500（服务端 Redis 连接异常），注册、登录、搜索不受影响。这说明它们没有被业务接口作为强校验依赖；但结论仅对当次观测成立，不能推广为「该站永不校验指纹」。

## 7. 常见坑

| 现象 | 原因 |
|---|---|
| 搜索返回 `40001` 但城市确实有航班 | 用了机场码而不是城市码（如 `NRT` 应为 `TYO`、`PVG` 应为 `SHA`） |
| 全量矩阵几乎全空 | 站点库存稀疏，国内航线多为空；应先小范围抽样评估命中率 |
| 401 | Cookie 缺 `tn`，或 `sid` 已失效 |
| 港澳台航点被归为「境外」 | 城市表里 `countryZhname` 为「中国香港」「中国台湾」 |
