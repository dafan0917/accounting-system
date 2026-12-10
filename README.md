# 经营会计系统

使用 Python 3.10 或更新版本。沃尔玛浏览器取数需要 Selenium，店小秘 Excel 导出读取需要 openpyxl，两者见 `requirements-walmart.txt`。

## 项目结构

- `accounting_system.py` 是项目的命令入口。
- `advertising/` 保存广告监控模块的取数、对账和报告代码。
- `order_management/walmart/` 对应「订单管理 → 沃尔玛」，下设 `orders/`（订单）和 `owners/`（负责人）。
- `refund_details/walmart/` 对应「退款明细 → 沃尔玛退款」，负责获取退货记录。
- `profit_management/walmart/` 对应「利润管理 → 沃尔玛」，按采购单号获取账单交易。
- `profit_management/advertising/` 对应「利润管理 → 广告」，按日期获取沃尔玛站外广告账单。
- `common/` 保存会计登录、分页查询、配置、汇率及 HTTP 请求等公用代码。
- `reports/advertising/` 保存广告报告。

## 沃尔玛后台取数

三个客户端复用 `common/walmart.py` 的请求和响应校验。紫鸟认证、启动店铺及连接逻辑在 `common/ziniao.py`，沃尔玛浏览器会话在 `common/walmart_session.py`。

| 模块 | Python 类和方法 | 分页或关联字段 |
|---|---|---|
| 沃尔玛订单 | `order_management.walmart.orders.WalmartOrders.order_page()`、`iter_orders()` | 默认每页 200 条，首次游标为 `*`，后续使用 `nextCursor` |
| 沃尔玛退款 | `refund_details.walmart.WalmartRefunds.return_page(from_ms, to_ms)`、`iter_returns(from_ms, to_ms)` | 毫秒时间范围，默认每页 100 条，使用 `offset` 分页 |
| 沃尔玛利润管理 | `profit_management.walmart.WalmartTransactions.transactions(purchase_order_id)` | 将订单的 `purchaseOrderId` 作为 `poNo` |

在本项目的 Python 环境安装依赖，填写本项目 `.env` 中的紫鸟客户端路径、企业和账号。密码可以在运行时输入。

```powershell
python -m pip install -r requirements-walmart.txt
python -m accounting_system walmart-data --shop "紫鸟中的完整店铺名称"
```

`--shop` 也接受店名片段，例如 `--shop "王波卫"`。搜索范围为有设备 IP 的沃尔玛店铺，优先匹配完整店名。若命中多家店铺，命令会列出候选，需用更具体的店名重试。

命令打开该店铺的浏览器，使用其中已有的 Seller Center 登录状态。若沃尔玛要求重新登录，在该店铺窗口完成登录后重跑。结果写入 `reports/walmart/`。退货默认沿用页面日期，可用 `--returns-from` 和 `--returns-to` 指定 UTC 日期。账单默认抽查一个采购单号，可用 `--purchase-order-id` 指定。

### 会计系统沃尔玛取数

在项目 `.env` 设置测试环境的 `WALMART_ACCOUNTING_USERNAME` 和 `WALMART_ACCOUNTING_PASSWORD`，需要租户名时填写 `WALMART_ACCOUNTING_TENANT_NAME`。`WALMART_ACCOUNTING_BASE_URL` 默认使用 `http://47.120.20.36:81/admin-api`。每次执行命令时先调会计登录接口，订单、利润、广告、退款和结算接口共用本次登录取得的 token。

```powershell
python -m accounting_system walmart-accounting --from 2026-12-09
python -m accounting_system walmart-accounting --month 2026-11
```

可用 `--to` 指定业务结束日，也可同时传入日期和结算月份。结果默认保存到 `reports/walmart/accounting/`。订单取原币，自发货、WFS 利润和广告取人民币。退款保留接口返回的原币及人民币金额。月度结算按负责人查询自发货和 WFS。接口返回的 `totalData` 随明细保存。

### 沃尔玛对账字段

`walmart-data` 的 JSON 输出包含 `reconciliation`，并保留原取数结果供追溯。对账字段如下。

| 模块 | 对账字段 | 取值 |
|---|---|---|
| 订单 | `purchaseOrderId`、`orderType`、`country`、`orderDate` | 采购单号、`shipNode.type`、`shippingInfo.postalAddress.country`、下单时间 |
| 订单金额 | `productAmount`、`shippingAmount`、`taxAmount`、`amount`、`currency` | `orderSubTotals` 的 PRODUCT、SHIPPING、TAX 金额，以及 `orderSummary.totalAmount` 的金额和原币。金额为订单级别 |
| 商品明细 | `items[].sequenceId`、`sku`、`productName`、`quantity`、`poLineStatus` | 每条 `poLines` 保留一条商品明细。SKU 和商品名来自 `productDetails` |
| 账单 | `purchaseOrderId`、`productCommission`、`shippingCommission`、`lastMileFee`、`adjustmentFee`、`wfsFee` | 同一采购单下所有商品交易的佣金按原符号加总。尾程、调整、WFS 分别加总 Service Fee、Adjustment、Wfs Fee 的 `netPayable`。未返回的费用项为 `null` |
| 站内广告 | `adSpend`、`advertiserId`、`startDate`、`endDate`、`currency` | `adSpend` 取领星沃尔玛广告报表的汇总行，接口未返回该字段时对账值为 `null` |
| 站外广告 | `startDate`、`endDate`、`totalAmount` | 对账金额取所选日期范围的 `summary.totalAmount`。发票明细保存在 `offsite_ad_billing.invoices` |

### 沃尔玛站外广告账单

```powershell
python -m accounting_system walmart-data --shop "店名关键词" --offsite-ads-from 2026-11-08 --offsite-ads-to 2026-12-08
```

两个日期须一起传入。站外广告账单每页取 100 条，账单汇总和发票明细写入结果 JSON 的 `offsite_ad_billing` 字段。

### 沃尔玛站内广告花费

```powershell
python -m accounting_system walmart-data --shop "店名关键词" --advertiser-id 588485 --onsite-ads-from 2026-12-01 --onsite-ads-to 2026-12-08
```

站内广告按广告主 ID 和日期从领星沃尔玛广告报表读取汇总行的 `adSpend`，写入 `onsite_ad_spend.spend`。汇总行覆盖查询区间，每次取一页即可。可在本地 `.env` 配置 `LINGXING_WALMART_ADS_*` 专用凭据，未设置专用 token 时使用通用 `LINGXING_*` 凭据。

### 领星 WFS 成本计价

```powershell
python -m accounting_system walmart-wfs-cost --from 2026-12-01 --to 2026-12-08
```

沃尔玛订单模块按指定起止日期查询，支持同日起止。使用 `.env` 中现有的 `LINGXING_*` 登录配置，每页取 200 条，结果默认保存到 `reports/walmart/orders/`。可用 `--output` 指定 JSON 文件路径。

### 店小秘订单和采购成本

把订单和出入库 Excel 放到 `data/walmart/dianxiaomi/`。文件名保留 `order`、`churukujilu` 前缀即可。默认从各前缀选最新导出，优先参考文件名里的导出时间。有日期范围不同的文件或同时间多份导出时，可用 `--order-file` 和 `--inventory-file` 指定本轮使用的文件。

```powershell
python -m pip install -r requirements-walmart.txt
python -m accounting_system walmart-dianxiaomi
```

订单按列名读取沃尔玛记录，保留订单状态、发货时间、订单号、包裹号、运单号和店铺账号。采购成本按出库记录计算 `新价格 × abs(变动)`，再按「订单单号」求和。结果写到 `reports/walmart/dianxiaomi/店小秘_沃尔玛取数.json`，两份原始 Excel 和结果文件都在 Git 忽略范围内。

### 云途业务扣费

在环境变量或项目 `.env` 配置 `YUNEXPRESS_USERNAME` 和 `YUNEXPRESS_PASSWORD`。程序先登录，再用同一个会话查业务扣费。云途要求图片验证码时，命令会提示查看图片并手动输入。

```powershell
python -m pip install -r requirements-walmart.txt
python -m accounting_system yunexpress-freight --from 2026-12-03 --to 2026-12-09
```

日期按北京时间且包含起止日。业务扣费接口每页请求 200 条。可用 `--waybill` 限定运单号，重复传入可查多个。明细默认保存到 `reports/walmart/yunexpress/`，保留云途接口原字段。

加 `--dianxiaomi` 自动读取最新的店小秘 `order` 文件，也可用 `--order-file` 指定。以「订单运单单号／运单号」匹配云途 `WaybillNumber`，取 `OtherAmount` 及 `OtherCurrencyCode`，保留沃尔玛订单号供后续与会计系统物流成本对账。起止日期用于筛选云途扣费日期。无匹配时金额留空，同运单有多条扣费时保留明细待确认。

```powershell
python -m accounting_system yunexpress-freight --dianxiaomi --from 2026-12-03 --to 2026-12-09
```

### 鸿展自发货订单利润

在项目 `.env` 中填写 `HONGZHAN_PHONE`（手机号）和 `HONGZHAN_PASSWORD`（密码）。留空的项目会在运行时提示输入。

`profit_management.walmart.HongzhanProfit` 使用鸿展 HTTPS 接口。筛选按仓库发货日期（包括起止两天），默认沿用 `saleOrderCode=waL`，每页 100 条。支持 `order_profit_page()` 和 `iter_order_profits()`。

命令按仓库发货日期查询，可用变量传入起止日期：

```powershell
$startDate = "2026-12-01"
$endDate = "2026-12-08"
python -m accounting_system hongzhan-profit --from $startDate --to $endDate
```

需要登录时，命令先请求鸿展服务器时间，再用当前客户端的毫秒时间生成 `checkKey` 并请求验证码图片。打开终端显示的临时图片，输入图上的数字。程序将数字与本次图片的 `checkKey` 一起提交，登录成功后用内存中的 token 分页查询。如验证码过期，重新执行命令即可生成新图。已设置有效 `HONGZHAN_TOKEN` 时跳过登录。默认认证头为 `X-Access-Token`，可通过 `HONGZHAN_TOKEN_HEADER` 指定。

## 汇率查询

```powershell
python -m accounting_system exchange-rates
python -m accounting_system exchange-rates --month 2026-11
```

先读取会计系统汇率列表，再将列表 `id` 传给详情接口的 `rateId` 分页查询历史。按 `month` 和币种取「我的汇率」`myRate`，同月同币种以当前列表返回的值为准。查询结果以 JSON 打印到终端。

## 广告监控

1. 在项目目录复制 `.env.example` 为 `.env`，填写会计账号及领星请求头信息，也可以直接设置同名环境变量。
2. 对账时从会计系统接口读取业务月份的「我的汇率」。缺少对应月份和币种时，命令会提示具体缺项。
3. 在项目目录运行以下命令。历史归属默认使用本机 DBX 已配置的 `prod-jt` 连接。

```powershell
python -m accounting_system advertising --from 2026-11-04 --to 2026-11-10
```

按当前用户店铺归属核对时，可以直接使用接口。

```powershell
python -m accounting_system advertising --from 2026-12-01 --ownership current
```

## 按负责人和日期查广告花费

在项目目录输入会计系统里的完整负责人姓名。单日用 `--date`，日期区间用 `--from` 和 `--to`，起止日期均包含在内。

```powershell
python -m accounting_system advertising --owner "强智发" --date 2026-11-06
python -m accounting_system advertising --owner "强智发" --from 2026-11-06 --to 2026-11-10
```

同名时按 ID 查询，也可用 `--difference dashboard` 切换报告差额基准。

```powershell
python -m accounting_system advertising --date 2026-11-06 --owner-id 166 --difference dashboard
```

终端按天显示人民币广告花费，顺序为仪表盘 / 广告活动 / 会计系统。接口未返回的金额显示为“—”，并标出缺少金额的来源。按负责人查询日期区间时，领星区间末日只返回零额或空值的站点会用单日接口复核。HTML 报告保留店铺明细，默认文件名带负责人 ID。

会计正式环境为 `https://jiatianacc.com/admin-api`。程序向 `/system/auth/login` 提交 `tenantName`、`username`、`password` 和 `rememberMe`，取返回的访问 token 后分页请求广告监控和用户接口。账号值、密码和 token 保存在运行环境中。

领星仪表盘取 `daily_trend`，广告活动取 `campaign/detail` 的日汇总。广告活动使用 SP、SB PRODUCT_COLLECTION、SBV AUTO_COLLECTION、SB STORE_SPOTLIGHT、SD、SBV VIDEO、SBV BRAND_VIDEO 和 ST。两侧就同一店铺、同一日期范围和站点原币连续请求。按业务月份换算人民币，到负责人层级取两位小数。

历史模式以业务日开始时的有效归属为准，转店次日生效。首次绑定前已有的广告数据归首任负责人。以前已分配、后来解除、之后又重新分配的店铺，空档期归到下一次分配所对应的负责人。历史有效关联重叠时，若最近一条关联和会计用户接口的唯一当前负责人一致，则按该负责人汇总。匹配先查 SID，再查标准化名称。未能确认的归属冲突和重复 Profile 会显示在核对明细里。项目覆盖已匹配的历史站点。

默认报告写入 `reports/advertising/`。人民币金额按仪表盘 / 广告活动 / 会计系统展示，默认销售额和花费差额均为广告活动减会计。负责人明细额外展示原币金额，各币种分别汇总，按仪表盘 / 广告活动排列。每次支持 1 至 31 天。`--output` 可以指定报告路径，`--workers` 可以调整并发。领星个别店铺取数失败时仍生成报告并标明，进程返回状态 2。

原 `lingxing-ad-reconciliation` 目录中的 `python reconcile.py` 命令继续可用，报告沿用其原有路径。
