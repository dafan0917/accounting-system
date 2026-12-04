"""Render a self-contained HTML report."""
from collections import defaultdict
from decimal import Decimal
from html import escape

from .clients import METRICS


def amount(value):
    return "—" if value is None else f"{value:,.2f}"


def missing_spend_sources(values):
    return [label for label, value in zip(("仪表盘", "广告活动", "会计系统"), values, strict=True)
            if value is None]


def sum_present(values):
    values = [v for v in values if v is not None]
    return sum(values, Decimal(0)) if values else None


def amount_cells(metrics, deltas):
    cells = []
    for key in METRICS:
        value = deltas[key]
        ordered = " / ".join(amount(v) for v in metrics[key])
        delta = f"{value:+,.2f}" if value else amount(value)
        css = "number delta" if value else "number"
        cells.append(f'<td class="number">{ordered}</td><td class="{css}">{delta}</td>')
    return "".join(cells)


def native_amounts(shops):
    by_currency = defaultdict(list)
    for shop in shops:
        if any(value is not None for value in shop["native"].values()):
            by_currency[shop["currency"]].append(shop["native"])
    lines = []
    for currency, amounts in sorted(by_currency.items()):
        pairs = {}
        for metric in METRICS:
            pairs[metric] = " / ".join(
                amount(sum_present(values[source, metric] for values in amounts))
                for source in ("dashboard", "campaign")
            )
        lines.append(f'<div class="native-line"><strong>{escape(currency)}</strong> '
                     f'<span>销售额 {pairs["sales"]}</span> <span>花费 {pairs["spends"]}</span></div>')
    return "".join(lines) or "—"


def detail(shops):
    cells = []
    for s in shops:
        values = " / ".join(amount(s["values"][source, metric]) for metric in METRICS for source in ("dashboard", "campaign"))
        if set(s["values"].values()) == {None} and not s["note"]:
            continue
        cells.append(f'<li>{escape(s["label"])} <small>SID {escape(s["sid"])}</small> '
                     f'<span class="number">{values}</span> {escape(s["note"])}</li>')
    return (f'<details><summary>{len(cells)} 条店铺明细</summary><ul>{"".join(cells)}</ul></details>'
            if cells else "—")


def summary_row(label, rows):
    metrics = {k: [sum_present(r["metrics"][k][i] for r in rows) for i in range(3)] for k in METRICS}
    deltas = {k: sum_present(r["deltas"][k] for r in rows) for k in METRICS}
    counts = " / ".join(str(sum(r["deltas"][k] is not None for r in rows)) for k in METRICS)
    return f'<tr><th scope="row">{escape(label)}</th>{amount_cells(metrics, deltas)}<td class="number">{counts}</td></tr>'


def render(path, days, rows, shops, errors, ownership, difference):
    dates = defaultdict(list)
    for row in rows:
        dates[row["date"]].append(row)
    source = "仪表盘" if difference == "dashboard" else "广告活动"
    cols = "".join(f'<th>{label}（¥）<small>仪表盘 / 广告活动 / 会计系统</small></th>'
                   f'<th>{label}差额（¥）<small>{source} − 会计系统</small></th>'
                   for label in ("广告销售额", "广告花费"))
    calendar = "".join(summary_row(d, dates[d]) for d in days)
    owner_rows = []
    for d in days:
        ranked = sorted(dates[d], key=lambda r: max(abs(v or 0) for v in r["deltas"].values()), reverse=True)
        for r in ranked:
            values = list(r["deltas"].values())
            status = ("有差额" if any(values) else "两项一致" if all(v == 0 for v in values)
                      else "仅一项可比" if any(v is not None for v in values) else "缺少可比金额")
            missing = missing_spend_sources(r["metrics"]["spends"])
            note = f"<small>{'、'.join(missing)}未返回花费</small>" if missing else ""
            owner_rows.append(f'<tr data-date="{d}" data-status="{status}"><td>{d}</td>'
                              f'<th scope="row">{escape(r["name"])}<small>ID {escape(r["uid"])}</small></th>'
                              f'{amount_cells(r["metrics"],r["deltas"])}'
                              f'<td class="native">{native_amounts(r["shops"])}</td>'
                              f'<td>{status}{note}</td><td>{detail(r["shops"])}</td></tr>')
    ownership_label = ("按业务日历史归属，转店次日生效。重新分配的空档期归到下一任负责人。"
                       "首次绑定前的广告数据归首任负责人"
                       if ownership == "historical" else "按会计用户接口的当前店铺归属")
    options = "".join(f"<option>{day}</option>" for day in days)
    page = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>领星与经营会计广告对账</title><style>
*{box-sizing:border-box}body{margin:0;background:#f2f6fa;color:#172b44;font:14px system-ui,sans-serif}
main{max-width:1550px;margin:auto;padding:28px 20px}h1{margin:0 0 12px}h2{margin:23px 0 9px}
p{line-height:1.5;margin:6px 0}.scroll{overflow:auto;background:white;border:1px solid #d5e2ee;border-radius:8px}
#detail{max-height:69vh}table{min-width:1050px;width:100%;border-collapse:separate;border-spacing:0}
#detail table{min-width:1350px}
th,td{padding:8px 10px;border-bottom:1px solid #e0e8f1;text-align:left;vertical-align:top}
thead th{color:white;background:#203b60;position:sticky;top:0;white-space:nowrap}
tbody tr:nth-child(even){background:#f5f8fc}tfoot{background:#e5eef7;font-weight:700}
small{display:block;font-size:11px;font-weight:400}.number{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.delta{background:#fff0ba;font-weight:650}.toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:12px;margin:10px 0}
input,select{padding:7px;border:1px solid #9dafc3;border-radius:5px;background:white;color:inherit;font:inherit}
summary{cursor:pointer;color:#225694;white-space:nowrap}details ul{max-width:460px;min-width:270px;padding-left:20px}
details li{margin:8px 0}details .number{display:block;text-align:left}.error{color:#8f2919}
.native-line{font-variant-numeric:tabular-nums;white-space:nowrap}
.native-line span{display:inline-block;margin-left:6px}
</style></head><body><main><h1>领星与经营会计广告对账</h1>"""
    page += f"""
<p>{days[0]} 至 {days[-1]}，已查询 {shops:,} 家匹配站点，{len(rows):,} 条负责人日记录。{ownership_label}。</p>
<p>领星金额按站点原币和业务月份配置汇率换算。广告活动取 SP、SB、SBV、SD、ST 中配置的 8 项。会计金额取正式环境广告监控接口。</p>
<p>差额按同日同负责人且可对照的金额计算。未分配归属和空值的差额留空。原币列按币种分别汇总，顺序为仪表盘 / 广告活动。店铺明细展示折算后的人民币金额。</p>
{f'<p class="error">有 {errors} 家领星店铺取数失败，相关负责人合计可能不完整。原因见店铺明细。</p>' if errors else ''}
<h2>逐日汇总</h2><div class="scroll"><table><thead><tr><th>日期</th>{cols}<th>可比条数<small>销售额 / 花费</small></th></tr></thead>
<tbody>{calendar}</tbody><tfoot>{summary_row('期间合计',rows)}</tfoot></table></div>
<h2>负责人明细</h2><div class="toolbar"><label>日期 <select id="day"><option value="">全部</option>{options}</select></label>
<label>负责人 <input type="search" id="query" placeholder="姓名或 ID"></label><label>结果
<select id="status"><option value="">全部</option><option>有差额</option><option>两项一致</option>
<option>仅一项可比</option><option>缺少可比金额</option></select></label><span id="count" aria-live="polite"></span></div>
<div id="detail" class="scroll"><table><thead><tr><th>日期</th><th>负责人</th>{cols}<th>领星原币<small>仪表盘 / 广告活动</small></th><th>核对结果</th><th>店铺明细</th></tr></thead>
<tbody>{''.join(owner_rows)}</tbody></table></div>"""
    page += """</main><script>
const day = document.querySelector('#day');
const query = document.querySelector('#query');
const status = document.querySelector('#status');
const rows = [...document.querySelectorAll('#detail tr[data-date]')];
function filter() {
  const term = query.value.trim().toLowerCase();
  let count = 0;
  for (const row of rows) {
    row.hidden = (day.value && row.dataset.date !== day.value) ||
      (status.value && row.dataset.status !== status.value) ||
      !row.cells[1].textContent.toLowerCase().includes(term);
    if (!row.hidden) count++;
  }
  document.querySelector('#count').textContent = count + ' 条';
}
for (const field of [day, query, status]) field.addEventListener('input', filter);
filter();
</script></body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
