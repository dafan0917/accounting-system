# 经营会计系统

使用 Python 3.10 或更新版本。项目仅依赖 Python 标准库。

## 项目结构

- `accounting_system/advertising/` 保存广告监控模块的取数、对账和报告代码。
- `accounting_system/accounting.py` 提供会计正式环境登录和通用分页查询，供各业务模块复用。
- `config/exchange-rates/` 保存从会计系统同步的月度汇率，`reports/advertising/` 保存广告报告。

后续沃尔玛业务可新增同级的 `accounting_system/walmart/` 模块，在统一入口注册相应命令。

## 汇率同步

```powershell
python -m accounting_system exchange-rates
python -m accounting_system exchange-rates --month 2026-11
```

先读取会计系统汇率列表，再将列表 `id` 传给详情接口的 `rateId` 分页查询历史。按 `month` 和币种保存「我的汇率」`myRate`，同月同币种以当前列表返回的值为准。同步结果按月写入 `config/exchange-rates/YYYY-MM.local.json`。

## 广告监控

1. 在项目目录复制 `.env.example` 为 `.env`，填写会计账号及领星请求头信息，也可以直接设置同名环境变量。新目录没有 `.env` 时会读取旁边原广告项目已有的 `.env`。
2. 对账优先使用已同步的同月汇率。没有同步到的币种按同月份的 `config/advertising/rates.example.json` 补全。使用 `--rates` 可指定本次查询使用的完整汇率文件。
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
